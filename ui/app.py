"""Local panel: give the secretary a task, decide approvals, read the per-call trace."""

import json
import os
import logging
import re
import subprocess
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from urllib.parse import urlsplit

from office.agent_runner import run_agent
from office.config import load_agents, load_office
from office.calendar_chat import CalendarChat
from office.chat_continuity import ChatContinuity, small_talk_answer
from office.chat_media import ChatMedia, ChatNotes, SCENE_POLICY, VIDEO_RESULT, artifact, needs_video, _run as run_chat_media
from office.daily_chat import DailyChat, chat_key, _fold
from office.executors import approval_allowed, execute
from office.google_readonly import GoogleReadOnly
from office.local_subscriptions import LocalSubscriptions, SubscriptionDraft
from office.scheduler import is_system_notice, parse_trigger, start as start_scheduler
from office.secretary import OfficeReply, handle
from office.sorular import azami_of, duz_soru_uyar, son_kapi
from office.store import Store

INDEX = Path(__file__).resolve().parent / "index.html"


_AGENT_NAMES = {
    "course-librarian": "Ders notu arama", "inbox": "Gelen kutusu",
    "physics-partner": "Fizik düşünme partneri", "planner": "Takvim ve plan",
    "project-watch": "Proje takibi", "quality-gate": "Kalite kontrolü", "quota-watch": "Kota takibi",
    "recording-notes": "Kayıttan ders notu", "subscriptions": "Abonelikler", "threejs-explainer": "3B sahne",
    "video-editor": "Video kurgu", "week-tracker": "Haftalık teslim takibi", "secretary": "Sekreter",
}
_INVENTORY = re.compile(
    r"(?:(?:sende|elinde|ofiste) )?(?:(?:hangi|kac) (?:ajan|uzman)(?:lar|in|larin)?(?: var)?"
    r"|(?:ajan|uzman)(?:lar)?(?:in|i|ini)? (?:ne(?:ler)?(?: var)?|hangileri|listele|say(?:ar misin|sana)?|goster(?:ir misin|sene)?))"
)
_NAMED_AUDIO = re.compile(r"(?<![\w/\\])([\w.-]{1,100}\.(?:wav|mp3|m4a|aac|flac|ogg))\b", re.I)
_WHY = re.compile(r"(?:peki )?(?:neden|niye)(?: (?:ya|boyle|olmadi|calismadi))?")


def _quick_reply(text):
    return {"task_id": uuid.uuid4().hex[:12], "text": text, "sorular": [], "outputs": [],
            "pending_approvals": [], "artifacts": []}


def _failure_explanation(reply, store):
    agents = {out.agent for out in reply.outputs if out.errors}
    if reply.kind == "error":
        agents.add("secretary")
    if not agents:
        return None
    traces = store.traces(reply.task_id)
    failed = [_AGENT_NAMES[a] for a in sorted(agents & _AGENT_NAMES.keys())
              if any(t["agent"] == a and t["status"] == "error" for t in traces)
              and not any(t["agent"] == a and t["status"] == "ok" for t in traces)]
    if failed:
        return ", ".join(failed) + " adımının denediği modeller yanıt veremedi; o adım tamamlanmadı."
    return "Önceki adım tamamlanmadı; nedeni kesin olarak doğrulayamadım."


def _output_json(out) -> dict:
    """Ajan başına çıktı; sorular burada yer almaz (tek liste yanıtın üst düzeyindeki "sorular")."""
    data = asdict(out)
    data.pop("blocked_payloads", None)
    data.pop("sources", None)  # raw sources stay inside the office
    for receipt in ("saved_note", "saved_scene"):
        if data.get(receipt) is None:
            data.pop(receipt, None)
    data.pop("sorular", None)  # ham SORU satırları: kullanıcıya yalnız son kapıdan geçenler gider
    return data


def _has_sensitive(reply, office_dir: Path) -> bool:
    from office.mcp_server import _has_sensitive as check  # tek kaynak: MCP ile aynı (belirsizse hassas sayılır)
    return check(reply, office_dir)


def _spec_sensitive(spec) -> bool:
    """Tek kural (onay ve tetikleyici yolları): ajan bilinmiyorsa ya da sensitive açıkça false değilse hassas."""
    return spec is None or spec.sensitive is not False


def _clip(text, n: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n] + "…"


def approval_summary(row: dict) -> str:
    """One line for the panel: what happens and to whom, read from the payload (never from the model's prose)."""
    action, p = row.get("action"), row.get("payload") or {}
    if "istek" in p:  # keyword marker made from the user's own sentence
        return _clip(p["istek"])
    if action == "send":
        return f"Kime: {_clip(p.get('to'), 80)} | Konu: {_clip(p.get('subject'), 80)} | {_clip(p.get('body'))}"
    if action == "calendar_write":
        return f"{_clip(p.get('summary'), 80)} | {p.get('start', '?')} - {p.get('end', '?')}"
    if action == "video_cut":
        cuts = p.get("cuts")
        if p.get("chat_upload") and isinstance(cuts, list):
            ranges = ", ".join(f"{a:.2f}–{b:.2f} sn" for a, b in cuts[:8])
            return f"{_clip(p.get('display_name'), 80)} | Çıkarılacak: {ranges}. Orijinal korunur."
        return f"{_clip(p.get('input'), 100)} | {len(cuts) if isinstance(cuts, list) else '?'} kesim"
    return _clip(json.dumps(p, ensure_ascii=False))


LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _host_name(hostport: str) -> str:
    """Host başlığından adı çıkarır; biçim bozuksa "" döner (hiçbir listede yok)."""
    hostport = hostport.strip().lower()
    if hostport.startswith("["):
        name, sep, rest = hostport.partition("]")
        if not sep:
            return ""
        name, port = name + "]", rest
        if port and not (port.startswith(":") and port[1:].isdigit() and port[1:].isascii()):
            return ""
        return name
    name, sep, port = hostport.partition(":")
    if sep and not (port.isdigit() and port.isascii()):
        return ""
    return name


def allowed_hosts_from_env(env=os.environ) -> frozenset:
    extra = {h.strip().lower() for h in env.get("OFFICE_ALLOWED_HOSTS", "").split(",") if h.strip()}
    return LOCAL_HOSTS | extra


def origin_problem(method: str, headers, allowed: frozenset, *, binary=False) -> str | None:
    """Değiştiren istek başka kökenden geliyorsa nedenini döner; temizse None."""
    host = headers.get("host", "")
    if _host_name(host) not in allowed:  # her istekte: DNS rebinding ile okumayı da kapatır
        return "Host"
    if method.upper() not in MUTATING:
        return None
    if headers.get("sec-fetch-site", "").lower() == "cross-site":
        return "Sec-Fetch-Site"
    source = headers.get("origin")
    label = "Origin"
    if source is None and headers.get("referer"):
        source, label = headers["referer"], "Referer"
    if source is not None:
        parts = urlsplit(source.strip())
        # köken, panelin kendi adresiyle (şema + host + port) birebir aynı olmalı
        if parts.scheme != "http" or parts.netloc.lower() != host.strip().lower():
            return label
    length = (headers.get("content-length") or "0").strip()
    if not (length.isascii() and length.isdigit()):
        return "Content-Length"  # sayı değil: 500 yerine 403, handler çalışmaz
    has_body = int(length) > 0 or "transfer-encoding" in headers
    ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if binary and (_host_name(host) not in LOCAL_HOSTS or source is None or ctype != "application/octet-stream"):
        return "yerel video yüklemesi"
    if has_body and ctype != ("application/octet-stream" if binary else "application/json"):
        return "Content-Type"
    return None


def create_app(office_dir: Path = Path("."), handler=handle, load_env: bool = True,
               allowed_hosts=None, *, google_read=None) -> FastAPI:
    office_dir = Path(office_dir)
    if load_env:
        load_dotenv(office_dir / ".env")
    office = load_office(office_dir / "office.yaml")
    store = Store(office_dir / office.get("db_path", "memory/office.db"))
    agents_dir = office_dir / office.get("agents_dir", "agents")
    daily = DailyChat(office_dir, agents_dir)
    google = None
    if google_read is None and (account := os.environ.get('OFFICE_GOOGLE_READ_ACCOUNT')):
        google = GoogleReadOnly(account)
        google_read = google.respond
    continuity = ChatContinuity()
    subscriptions = LocalSubscriptions(store.db_path.parent)
    calendar_chat = CalendarChat(store)
    media = ChatMedia(office_dir, agents_dir, store)
    notes = ChatNotes(office_dir)

    @asynccontextmanager
    async def lifespan(_app):
        thread = None
        if os.environ.get("OFFICE_SCHEDULER") != "0":
            thread = start_scheduler(office_dir)
        yield
        if hasattr(thread, "stop"):
            thread.stop()

    app = FastAPI(title="agent-office", lifespan=lifespan)
    allowed = (frozenset(h.lower() for h in allowed_hosts) if allowed_hosts is not None
               else allowed_hosts_from_env())

    @app.middleware("http")
    async def origin_guard(request, call_next):
        problem = origin_problem(request.method, request.headers, allowed, binary=request.url.path == "/chat/upload")
        if problem:
            return JSONResponse({"detail": f"İzin yok: istek panelin kendi adresinden gelmiyor ({problem})."},
                                status_code=403)
        return await call_next(request)

    @app.get("/", response_class=HTMLResponse)
    @app.get("/sohbet", response_class=HTMLResponse)
    def chat():
        return INDEX.with_name("dot-chat.html").read_text(encoding="utf-8")

    @app.get("/panel", response_class=HTMLResponse)
    def index():
        return INDEX.read_text(encoding="utf-8")

    @app.post("/chat/upload")
    async def upload_clip(request: Request, chat_id: str, name: str):
        return await media.upload(request, chat_key(chat_id), name)

    @app.get("/chat/output/{section}/{name}")
    def open_output(request: Request, section: str, name: str):
        if _host_name(request.headers.get("host", "")) not in LOCAL_HOSTS:
            raise HTTPException(404, "Çıktı bulunamadı.")
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer"}
        if section == "notes":
            note = notes.get(name)
            if note is None:
                raise HTTPException(404, "Ders notu bulunamadı.")
            return FileResponse(note, media_type="text/plain", headers=headers)
        if not artifact(office_dir, section, name):
            raise HTTPException(404, "Çıktı bulunamadı.")
        if section == "scenes":
            headers["Content-Security-Policy"] = SCENE_POLICY
        return FileResponse(office_dir / "outbox" / section / name,
                            media_type="video/mp4" if section == "video" else "text/html", headers=headers)

    @app.post("/task")
    def task(request: Request, body: dict = Body(...)):
        sentence = str(body.get("sentence") or "").strip()
        if not sentence:
            raise HTTPException(400, "Boş görev")
        key = chat_key(body.get("chat_id"))
        if google_read is not None:
            # This profile has live personal data. Reject reverse proxies/tunnels and non-loopback peers.
            headers = request.headers
            forwarded = any(k.lower().startswith(("x-forwarded-", "cf-")) or k.lower() in ("forwarded", "via")
                            for k in headers)
            if (forwarded or _host_name(headers.get("host", "")) not in LOCAL_HOSTS
                    or request.client is None or request.client.host not in ("127.0.0.1", "::1")):
                raise HTTPException(403, "Google bağlantısı yalnızca bu bilgisayarda açılabilir.")
            direct = subscriptions.respond(key, sentence, expected_draft=body.get("subscription_draft"))
            if direct is None:
                direct = google.respond_chat(key, sentence) if google else google_read(sentence)
            elif google:
                google.clear_chat(key)
            if direct is not None:
                # No model, conversation log, pending action, or continuity cache receives this.
                continuity.clear(key)
                draft = direct if isinstance(direct, SubscriptionDraft) else None
                result = {**_quick_reply(draft.text if draft else direct), "sensitive": True}
                if draft:
                    result["subscription_draft"] = draft.token
                return JSONResponse(result, headers={"Cache-Control": "no-store"})
        query = _fold(sentence)
        if re.fullmatch(r"(?:sen )?(?:hangi (?:yapay zeka|ai|model)(?:i|sin)?(?: sin| kullaniyorsun| ile calisiyorsun)?|modelin ne)", query):
            primary = (office.get("secretary") or {}).get("model")
            text = f"Agent Office sekreteriyim. Ana sohbet modelim: {primary}." if primary else (
                "Agent Office sekreteriyim. Bu sürümde ana sohbet modeli belirtilmemiş.")
            result = _quick_reply(text)
            continuity.add(key, sentence, OfficeReply(result["task_id"], text))
            return result
        if _WHY.fullmatch(query) and (reason := continuity.explanation(key)):
            return _quick_reply(reason)
        if _INVENTORY.fullmatch(query):
            active = load_agents(agents_dir, skipped=[])
            text = f"{len(active)} ajan tanımlı:\n" + "\n".join(
                f"• {_AGENT_NAMES.get(name, name)}" for name in sorted(active))
            text += "\nBu liste, bağlı kaynakların çalıştığını doğrulamaz."
            result = _quick_reply(text)
            continuity.add(key, sentence, OfficeReply(result["task_id"], text),
                           explanation="Liste sadece yapılandırılmış ajanları gösteriyor. "
                                       "Bir ajanın gerçek veriyle çalıştığını görmek için ona bir iş vermek gerekiyor.")
            return result
        if (not os.environ.get("RECORDINGS_DIR") and
                (named_audio := _NAMED_AUDIO.search(sentence)) and
                re.search(r"\b(?:cevir\w*|ozetle\w*|desifre\w*|not cikar\w*)\b", query)):
            continuity.clear(key)
            return _quick_reply(f"{named_audio[1]} dosyasını bağlı kayıtlarda bulamadım. Başka kayıt kullanmadım.")
        if (not os.environ.get("RECORDINGS_DIR")
                and re.search(r"\b(?:ses|ders) kayd\w*\b", query)
                and re.search(r"\b(?:nereye|nasil yukle\w*|yukleme yeri|yukleme alani)\b", query)):
            continuity.clear(key)
            return _quick_reply("Bu sohbette ses dosyası yükleme alanı yok ve ses klasörü bağlı değil. "
                                "Dökümü metin olarak paylaşırsan özetleyebilirim. Ses kaydı kullanılmadı.")
        if not body.get("attachment") and needs_video(sentence):
            continuity.clear(key)
            return _quick_reply("Önce Video ekle ile dosyayı seç. Video yüklenmeden kesim yapmadım.")
        started = time.monotonic()
        reply = media.plan(key, body["attachment"], sentence) if body.get("attachment") else None
        if reply is None:
            reply = calendar_chat.respond(key, sentence)
        if reply is None and key:
            reply = daily.respond(key, sentence)
        if reply is None:
            history = continuity.get(key)
            context = {"chat_context": history} if history else {}
            reply = handler(sentence, office_dir=office_dir, from_user=True, **context)
            if small_talk_answer(sentence) is None:
                daily.remember(key, reply)
        sensitive = _has_sensitive(reply, office_dir)
        hidden = sensitive or bool(reply.pending_approvals)
        explanation = None
        if not hidden and key:
            try:
                explanation = _failure_explanation(reply, store)
            except Exception:
                logging.getLogger(__name__).exception("Önceki adımın açıklaması hazırlanamadı")
        continuity.add(key, sentence, reply, hidden=hidden, explanation=explanation)
        try:  # kayıt hatası kullanıcı cevabını asla bozmaz
            store.add_conversation(sentence, getattr(reply, "kind", None), reply.text,
                                   round((time.monotonic() - started) * 1000))
        except Exception:
            logging.getLogger(__name__).exception("konuşma kaydı yazılamadı")
        result = {
            "task_id": reply.task_id,
            "text": reply.text,
            "sorular": [q["soru"] for q in getattr(reply, "questions", None) or []],
            "outputs": [_output_json(o) for o in reply.outputs],
            "pending_approvals": reply.pending_approvals,
        }
        links = []
        for output in reply.outputs:
            if output.agent == "recording-notes" and output.saved_note:
                note_link = notes.issue(output.saved_note, output.sources.get("ders", ""))
                if note_link:
                    links.append(note_link)
            receipt = output.saved_scene
            if receipt and receipt.startswith("outbox/scenes/"):
                link = artifact(office_dir, "scenes", receipt.removeprefix("outbox/scenes/"))
                if link:
                    links.append(link)
        if links:
            result["artifacts"] = links
        if sensitive:  # yalnız hassassa eklenir: panel sonucu örter, kullanıcı basınca açar
            result["sensitive"] = True
        return result

    @app.get("/approvals")
    def approvals(status: str = "pending"):
        return [{**a, "summary": approval_summary(a)} for a in store.approvals(status)
                if status != "pending" or approval_allowed(a["action"], a["payload"])]

    @app.post("/approvals/{approval_id}")
    def decide(approval_id: int, body: dict = Body(...)):
        choice = body.get("approved")
        if not isinstance(choice, bool):
            raise HTTPException(422, "Onay kararı doğru veya yanlış olmalı.")
        try:
            row = store.decide(approval_id, choice, validator=approval_allowed)
        except KeyError:
            raise HTTPException(404, "Böyle bir onay yok")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        if row["status"] == "approved":
            if row.get("action") == "video_cut" and row.get("payload", {}).get("chat_upload"):
                source = Path(row["payload"].get("input", ""))
                try:
                    if source.parent != media.folder or source.resolve() != source or not source.is_file():
                        row["result"] = "uygulanmadı: yüklenen video artık bulunamıyor"
                    else:
                        row["result"] = execute(row, office_dir, run=run_chat_media)
                except (OSError, subprocess.SubprocessError):
                    row["result"] = "uygulanmadı: video oluşturulamadı veya süre sınırına ulaştı"
            else:
                row["result"] = execute(row, office_dir)
            if match := VIDEO_RESULT.fullmatch(row["result"] or ""):
                if link := artifact(office_dir, "video", match[1]):
                    row["artifact"] = link
            try:
                spec = load_agents(agents_dir).get(row.get("agent"))
            except Exception:
                spec = None
            if _spec_sensitive(spec):  # bilinmeyen ajan / okunamayan liste hassas sayılır (MCP ile aynı)
                row["sensitive"] = True
        return row

    @app.get("/trace")
    def trace(task_id: str | None = None):
        return store.traces(task_id)

    @app.get("/preferences")
    def preferences():
        return store.all_preferences()

    @app.delete("/preferences/{pref_id}")
    def delete_preference(pref_id: int):
        try:
            store.delete_preference(pref_id)
        except KeyError:
            raise HTTPException(404, "Böyle bir tercih yok")
        return {"deleted": pref_id}

    @app.get("/notifications")
    def notifications(unread_only: bool = False):
        rows = store.notifications(unread_only)
        try:
            specs = load_agents(agents_dir)
        except Exception:
            logging.getLogger(__name__).exception("ajan listesi okunamadı; bildirimler hassas sayılıyor")
            specs = None
        for row in rows:
            detail = row.pop("detail", None)
            # fail-closed: ajan listesi yüklenemediyse, ajan bilinmiyorsa ya da sonuç metni saklandıysa hassas.
            # Tek istisna: detail'siz, aynı adda gerçek ajan olmayan, kalıba uyan zamanlayıcı uyarısı açık kalır.
            system = (detail is None and specs is not None and row.get("agent") not in specs
                      and is_system_notice(row.get("agent"), row.get("text")))
            if not system and (detail is not None or specs is None or _spec_sensitive(specs.get(row.get("agent")))):
                row["sensitive"] = True
                if detail is not None:
                    row["text"] = detail
        return rows

    @app.get("/agents")
    def agents():
        def trig(raw):
            t = parse_trigger(raw, os.environ)
            return {"raw": raw, "enabled": t.enabled, "reason": t.reason}

        skipped: list[str] = []  # a broken folder is listed apart, it does not take the whole list down
        specs = load_agents(agents_dir, skipped=skipped)
        return {"agents": [{"name": s.name, "role": s.role, "model": s.model,
                            "triggers": [trig(r) for r in s.triggers]} for s in specs.values()],
                "skipped": [{"folder": getattr(k, "folder", str(k)), "reason": getattr(k, "reason", "yüklenemedi")}
                            for k in skipped]}

    def _azami() -> int:
        """questions.max her çağrıda o anki office.yaml'dan; dosya okunamıyorsa açılıştaki ayar (loglanır)."""
        try:
            return azami_of(load_office(office_dir / "office.yaml"))
        except Exception:
            logging.getLogger(__name__).exception("office.yaml okunamadı; açılıştaki questions.max kullanılıyor")
            return azami_of(office)

    @app.post("/triggers/{agent}/run")
    def run_trigger(agent: str):
        skipped: list[str] = []
        specs = load_agents(agents_dir, skipped=skipped)
        if agent not in specs:
            left = next((k for k in skipped if getattr(k, "folder", None) == agent), None)
            if left is not None:
                raise HTTPException(409, f"Bu ajan klasörü atlandı: {getattr(left, 'reason', 'yüklenemedi')}")
            raise HTTPException(404, "Böyle bir ajan yok")
        task_id = uuid.uuid4().hex[:12]
        context = {"previous": [], "year": date.today().year, "trigger": True,
                   "quota": office.get("quota") or {}, "budget": office.get("budget_usd_month")}
        spec = specs[agent]
        out = run_agent(spec, "Proaktif kontrol: kullanıcıya bugün bilmesi gerekeni söyle.", context,
                        store=store, task_id=task_id, env=os.environ)
        # son kapı: metin uzmanın kendisi, yalnız SORU satırları "Sorular:" bölümüne girer; tavan o anki
        # office.yaml'dan okunur (panel açıkken değişebilir), model çağrılmaz
        if spec.handoff_only:  # devir ajanı (physics-partner) kapı dışı: tek sorusu olduğu gibi gider
            res = {"task_id": task_id, **_output_json(out), "sorular": []}
            if _spec_sensitive(spec):
                res["sensitive"] = True
            return res
        duz_soru_uyar(spec.name, out.text)
        toplam = son_kapi(out.text, [(spec.name, out.sorular)], _azami(),
                          metin_kaynagi=spec.name)
        out.text = toplam.metin
        result = {"task_id": task_id, **_output_json(out), "sorular": [q["soru"] for q in toplam.sorular]}
        if _spec_sensitive(spec):
            result["sensitive"] = True
        return result

    return app


def __getattr__(name: str):
    """`uvicorn ui.app:app` için tembel uygulama: import anında DB açılmaz (testler gerçek DB'ye dokunmaz)."""
    if name == "app":
        global _app
        if "_app" not in globals():
            _app = create_app(Path(os.environ.get("OFFICE_DIR", ".")))
        return _app
    raise AttributeError(name)
