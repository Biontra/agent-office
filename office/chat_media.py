"""Local attachment receipts and explicit video-editor operations for the chat."""
import json
import math
import os
import re
import subprocess
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import quote
from uuid import uuid4

from fastapi import HTTPException
from .agent_runner import AgentOutput, load_tools
from .config import load_agents
from .secretary import OfficeReply

MAX_BYTES = 64 * 1024 * 1024
TYPES = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
_TR_FOLD = str.maketrans("çğıöşü", "cgiosu")
_SECONDS = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6,
            "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10, "yarim": 0.5}
_EDGE = re.compile(r"\b(ilk|son)\s+(\d{1,3}(?:[.,]\d{1,2})?|" +
                   "|".join(_SECONDS) + r")\s*(?:saniye\w*|sn)\b")
_EDIT = re.compile(r"\b(?:kes(?:iver(?:sene)?|sene|er|ebilir)?|"
                   r"(?:kirp|at)(?:iver(?:sene)?|sana|ar|abilir)?|"
                   r"cikar(?:iver(?:sene)?|sana|ir|abilir)?|temizle(?:sene|r|yebilir)?)\b")
_RANGE = re.compile(r"\b(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:ile|[-–])\s*"
                    r"(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:(?:sn|saniye)\s+)?(?:arasi|arasini|arasinda)\b")
_KEEP_RANGE = re.compile(r"^\s*(?:kalsin|tut|birak)\b")
_REST = re.compile(r"\b(?:geri kalanini|kalan kisimlari|disini|gerisini)\b")
_NO_EDIT = re.compile(r"\b(?:(?:kes(?:iver)?|kirp|cikar|at)(?:m[ae])\w*|dokunma\w*|"
                      r"sadece\s+(?:olc|analiz|raporla))\b")


def needs_video(sentence):
    q = sentence.casefold().replace("i\u0307", "i").translate(_TR_FOLD)
    return bool(re.search(r"\b(?:video|kli[pb])\w*\b", q) and _EDIT.search(q)
                and re.search(r"\b(?:saniye\w*|sn|basindan|sonundan)\b", q))


VIDEO_RESULT = re.compile(r"^kurgu hazır: outbox/video/([^/\\]+\.mp4)$")
SCENE_POLICY = ("sandbox allow-scripts; default-src 'none'; "
                "script-src 'unsafe-inline' https://cdn.jsdelivr.net/npm/three@0.180.0/ "
                "https://cdn.jsdelivr.net/npm/three@0.170.0/; "  # 0.170: scenes saved before the r180 shell
                "style-src 'unsafe-inline'; img-src data: blob:; media-src blob:; "
                "form-action 'none'; base-uri 'none'")


def _run(argv, **kwargs):
    if "-i" in argv:
        i = argv.index("-i")
        argv = [*argv[:i], "-nostdin", "-protocol_whitelist", "file",
                "-format_whitelist", "mov,matroska,webm", *argv[i:]]
    return subprocess.run(argv, timeout=45, **kwargs)


def _validated(path):
    command = [os.environ.get("FFPROBE_BIN") or "ffprobe", "-v", "error",
               "-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm",
               "-show_entries", "format=duration:stream=codec_type,width,height",
               "-of", "json", str(path)]
    try:
        meta = json.loads(subprocess.check_output(command, stderr=subprocess.DEVNULL, timeout=8))
        duration = float(meta["format"]["duration"])
        video = next(s for s in meta["streams"] if s["codec_type"] == "video")
        if not 0 < duration <= 300 or not 0 < video["width"] * video["height"] <= 4096 * 2160:
            raise ValueError
    except (subprocess.SubprocessError, OSError, KeyError, ValueError, StopIteration, TypeError):
        raise HTTPException(422, "Okunabilir bir video yükle (en fazla 5 dakika ve 4K).") from None
    return duration


def artifact(root, section, name):
    suffix = {"scenes": ".html", "video": ".mp4"}.get(section)
    if not suffix or not name or name.startswith(".") or any(c in name for c in "/\\\x00") or not name.endswith(suffix):
        return None
    folder = root.resolve() / "outbox" / section
    p = folder / name
    if p.resolve() != p or not p.is_file():
        return None
    return {"url": f"/chat/output/{section}/{quote(name)}",
            "label": "Sahneyi aç" if section == "scenes" else "Düzenlenen videoyu aç"}


class ChatNotes:
    """Serve only notes actually produced during this chat server's lifetime."""
    def __init__(self, root):
        self.root = root.resolve() / "memory" / "notes"
        self.links = OrderedDict()
        self.lock = Lock()

    def _file(self, path):
        try:
            return path if path.is_relative_to(self.root) and path.resolve() == path and path.is_file() else None
        except (OSError, RuntimeError, ValueError):
            return None

    def issue(self, receipt, course=""):
        old = Path(receipt)
        if len(old.parts) == 1:
            folder = "diger" if not course or course == "ders bulunamadı" else re.sub(r"[^\w\-]", "_", course)
            path = self.root / folder / old
        elif len(old.parts) == 4 and old.parts[:2] == ("memory", "notes"):
            path = self.root.joinpath(*old.parts[2:])
        else:
            return None
        if path.suffix != ".md" or "\\" in receipt or not self._file(path):
            return None
        ticket = uuid4().hex
        with self.lock:
            self.links[ticket] = (path, monotonic())
            while len(self.links) > 256:
                self.links.popitem(last=False)
        return {"url": f"/chat/output/notes/{ticket}", "label": "Ders notunu aç"}

    def get(self, ticket):
        with self.lock:
            row = self.links.get(ticket)
            if row is None:
                return None
            path, saved = row
            if monotonic() - saved > 3600:
                self.links.pop(ticket, None)
                return None
        return self._file(path)


class ChatMedia:
    def __init__(self, root, agents_dir, store):
        self.root, self.agents_dir, self.store = root, agents_dir, store
        self.folder = root.resolve() / "memory" / "chat_uploads"
        self.uploads = OrderedDict()
        self.lock = Lock()

    async def upload(self, request, key, name):
        suffix = Path(name).suffix.lower()
        if not key or suffix not in TYPES:
            raise HTTPException(422, "MP4, MOV, M4V, MKV veya WebM video seç.")
        if int(request.headers.get("content-length") or 0) > MAX_BYTES:
            raise HTTPException(413, "Video en fazla 64 MB olabilir.")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.folder.resolve() != self.folder:
            raise HTTPException(503, "Video klasörü geçersiz.")
        with self.lock:
            for ticket, (_, _, _, path, saved) in list(self.uploads.items()):
                if monotonic() - saved > 3600:
                    path.unlink(missing_ok=True)
                    self.uploads.pop(ticket, None)
            if len(self.uploads) >= 16:
                raise HTTPException(429, "Yerel video alanı dolu. Bir süre sonra tekrar dene.")
        # Browser filenames never become filesystem paths.
        ticket = uuid4().hex
        path = self.folder / (ticket + suffix)
        total = 0
        try:
            with path.open("xb") as fh:
                path.chmod(0o600)
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise HTTPException(413, "Video en fazla 64 MB olabilir.")
                    fh.write(chunk)
            from starlette.concurrency import run_in_threadpool
            duration = await run_in_threadpool(_validated, path)
            with self.lock:
                self.uploads[ticket] = (key, Path(name).name[:100], duration, path, monotonic())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return {"id": ticket, "duration": round(duration, 2)}

    def plan(self, key, ticket, sentence):
        with self.lock:
            row = self.uploads.get(ticket) if isinstance(ticket, str) else None
        if not row or not key or row[0] != key or monotonic() - row[4] >= 3600 or not row[3].is_file():
            raise HTTPException(404, "Video eki bulunamadı. Yeniden seç.")
        _, name, duration, source, _ = row
        tid = uuid4().hex[:12]
        def reply(text, approvals=()):
            return OfficeReply(tid, text, [AgentOutput("video-editor", text)], list(approvals), "answer")
        spec = load_agents(self.agents_dir, skipped=[]).get("video-editor")
        words = sentence.casefold().replace("i\u0307", "i").translate(_TR_FOLD)
        edge = _EDGE.search(words)
        ranges = list(_RANGE.finditer(words))
        interval = ranges[0] if len(ranges) == 1 else None
        editing = bool(_EDIT.search(words))
        keep = bool(interval and _KEEP_RANGE.search(words[interval.end():]))
        # This is about what happens to the source file, not whether a copy may be cut.
        safeguards = re.sub(r"\b(?:orijinale|orjinale|kaynak dosyaya) dokunma\b", "", words)
        analysis_only = bool(_NO_EDIT.search(safeguards))
        if analysis_only:
            return reply(f"{name}: {duration:.2f} saniye. Video değiştirilmedi.")
        if len(ranges) > 1 or (edge and interval):
            return reply("Birden fazla kesim tarifi var. Önce tek aralığı netleştirelim; videoyu değiştirmedim.")
        if interval and (editing or keep):
            if keep and editing and not _REST.search(words[interval.end():]):
                return reply("Bu aralık hem kalsın hem kesilsin dedin. Hangisi olsun? Videoyu değiştirmedim.")
            a, b = (float(value.replace(",", ".")) for value in interval.groups())
            if not 0 <= a < b <= duration or (not keep and a == 0 and b == duration):
                return reply(f"Bu klip {duration:.2f} saniye. Klip içinde geçerli bir aralık yaz; videoyu değiştirmedim.")
            cuts = [(start, stop) for start, stop in ((0, a), (b, duration)) if start < stop] if keep else [(a, b)]
            if not cuts:
                return reply("Seçtiğin aralık zaten klibin tamamı. Videoyu değiştirmedim.")
        elif editing and edge:
            n = _SECONDS[edge[2]] if edge[2] in _SECONDS else float(edge[2].replace(",", "."))
            if not math.isfinite(n) or not 0 < n < duration:
                return reply(f"Klip {duration:.2f} saniye. Bundan kısa bir kesme süresi yaz.")
            cuts = [(0, n)] if edge[1] == "ilk" else [(duration - n, duration)]
        elif editing and "sessiz" in words and spec:
            tool = load_tools(spec)
            try:
                spans = tool.silences(source, run=_run, ffmpeg_bin=os.environ.get("FFMPEG_BIN") or "ffmpeg")
                cuts = tool.cut_list(spans, [], duration)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                return reply("Sessizlik ölçülemedi. Videoyu değiştirmedim.")
            if not cuts:
                return reply("Kesilecek kadar uzun sessizlik bulamadım. Videoyu değiştirmedim.")
        else:
            return reply(f"{name} yüklendi ({duration:.2f} saniye). İlk veya son kaç saniyeyi keseyim? İstersen sessizlikleri de kesebilirim.")
        payload = {"input": str(source), "cuts": cuts, "chat_upload": True, "display_name": name}
        aid = self.store.pending_duplicate("video-editor", "video_cut", payload)
        if aid is None:
            aid = self.store.add_approval(tid, "video-editor", "video_cut", payload,
                                          "Yüklenen videodan yeni bir kurgu üret.", "user")
        ranges = ", ".join(f"{a:.2f}–{b:.2f} sn" for a, b in cuts[:8])
        return reply(f"{name} için kesilecek yer: {ranges}. Orijinal değişmez. Yeni videoyu üretmek için onayla.", [aid])
