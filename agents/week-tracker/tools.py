"""week-tracker: task sheets (pdf/txt), deadlines and commit-rule counting."""

import os
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import yaml

DAY = r"(PAZARTESİ|PAZAR|PZT|SALI|SAL|ÇARŞAMBA|ÇAR|PERŞEMBE|PER|CUMARTESİ|CUMA|CUM|CMT|PAZ)"
DEADLINE = re.compile(DAY + r"\s+(\d{2})\.(\d{2})(?:\s*·\s*(\d{2})\.(\d{2}))?")
TASK_FILE = re.compile(r"week.*tasks", re.IGNORECASE)
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MAX_CHARS = 12000


def _is_task_file(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in (".pdf", ".txt") and bool(TASK_FILE.search(p.stem))


WEEK_NO = re.compile(r"(?<![a-z])(?:hafta|week)\s*[_-]?\s*(\d{1,2})(?!\d|[.-]\d)", re.I)


def _week_number(p: Path) -> int:
    nums = []
    for name in (p.parent.name, p.stem):  # folder and file name; the bigger real week wins
        m = WEEK_NO.search(name)  # only "hafta/week" + number; years and dates do not count
        if m:
            nums.append(int(m.group(1)))
    return max(nums, default=-1)


def find_task_files(folder: Path) -> list[Path]:
    folder = Path(folder)
    files = [p for p in folder.iterdir() if _is_task_file(p)]
    # one level down too (e.g. NEXA/Hafta-1..N); root and subfolders compete on one key
    for sub in folder.iterdir():
        if sub.is_dir():
            files += [p for p in sub.iterdir() if _is_task_file(p)]
    return sorted(files, key=lambda p: (_week_number(p), p.stat().st_mtime), reverse=True)


def read_task_file(path: Path) -> str:
    if path.suffix.lower() == ".txt":
        return path.read_text(errors="replace")
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def extract_deadlines(text: str, year: int | None = None) -> list[dict]:
    year = year or date.today().year
    found: list[dict] = []
    seen = set()
    for line in text.splitlines():
        label, pos = "", 0
        for m in DEADLINE.finditer(line):
            before = line[pos:m.start()].strip(" ·-|:\t")
            if before:
                label = re.sub(r"\s+", " ", before)
            pos = m.end()
            day, month = int(m.group(2)), int(m.group(3))
            try:
                when = date(year, month, day).isoformat()
            except ValueError:
                continue
            time = f"{m.group(4)}:{m.group(5)}" if m.group(4) else None
            item = {"label": label or "tarih", "date": when, "time": time}
            key = tuple(item.values())
            if key not in seen:
                seen.add(key)
                found.append(item)
    return found


RULE_WORDS = re.compile(r"en az|farklı gün|gece|at least|minimum", re.I)
SAMPLE_NOTE = ("ÖRNEK VERİ: WEEK_PDF_DIR ayarlı değil; aşağıdaki görev belgesi sahte örnektir, "
               "kullanıcının gerçek haftası değil.")


def commit_rule_lines(text: str, limit: int = 6) -> list[str]:
    """Lines of the whole sheet that state the commit rule ("En az 6 commit, 3 farklı gün ...")."""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    found = [ln for ln in lines if re.search(r"commit", ln, re.I) and re.search(r"\d", ln)]
    # the rule itself ("en az", "farklı gün", "gece") goes first, so the limit only cuts other commit lines
    return sorted(found, key=lambda ln: not RULE_WORDS.search(ln))[:limit]


def _upper_tr(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def _today(context: dict) -> date:
    today = context.get("today")
    return date.fromisoformat(today) if isinstance(today, str) else today or date.today()


def remaining(when: str, today: date) -> str:
    days = (date.fromisoformat(when) - today).days
    return "bugün" if days == 0 else f"kalan {days} gün" if days > 0 else f"{-days} gün önce geçti"


def deadline_line(d: dict, today: date) -> str:
    stamp = d["date"] + (f" {d['time']}" if d["time"] else "")
    return f"{d['label']}: {stamp} ({remaining(d['date'], today)})"


def commit_rule_check(repo: Path, since: str, min_commits: int = 6, min_days: int = 3) -> dict:
    since = since.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
        since += " 00:00:00"  # git tarih-only girişte günün şimdiki saatini kullanır
    res = subprocess.run(
        ["git", "-C", str(repo), "log", f"--since={since}", "--date=format-local:%Y-%m-%d %H",
         "--format=%cd"], capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise RuntimeError(f"{repo} git deposu değil")
    stamps = [ln.split() for ln in res.stdout.splitlines() if ln.strip()]
    commits = len(stamps)
    days = len({d for d, _ in stamps})
    night = sum(1 for _, h in stamps if int(h) < 6)
    return {"commits": commits, "days": days, "night_commits": night,
            "ok": commits >= min_commits and days >= min_days and night == 0}


def _local_config() -> dict:
    local = Path("office.local.yaml")
    data = yaml.safe_load(local.read_text()) if local.exists() else {}
    return (data or {}).get("week_tracker") or {}


def _setting(context: dict, key: str, env_key: str):
    return context.get(key) or os.environ.get(env_key) or _local_config().get(key)


def gather(task: str, context: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    today = _today(context)
    year = context.get("year") or today.year
    setting = _setting(context, "week_dir", "WEEK_PDF_DIR")
    week_dir = Path(os.path.expanduser(str(setting or REPO_ROOT / "examples" / "week")))
    out["bugun"] = today.isoformat()
    if not setting:  # the sample sheet may be shown, but never as the user's own week
        out["veri_kaynagi"] = SAMPLE_NOTE
    if not week_dir.is_dir():
        out["gorev"] = f"okunamadı: {week_dir} yok"
        out["_skip_model"] = "1"  # no sheet: the model only guessed dates; the answer is this sentence
    else:
        files = find_task_files(week_dir)
        if not files:
            out["gorev"] = f"okunamadı: {week_dir} içinde görev belgesi yok"
        deadlines: list[dict] = []
        for path in files[:1]:  # newest sheet only
            try:
                text = read_task_file(path)
            except Exception as exc:
                out[f"gorev:{path.name}"] = f"okunamadı: {path.name}: {exc}"
                continue
            out[f"gorev:{path.name}"] = text[:MAX_CHARS] + (
                f"\n[kesildi: {len(text) - MAX_CHARS} karakter; commit kuralı satırları ayrıca `commit_kurali_kaynakta` kaynağında]"
                if len(text) > MAX_CHARS else "")
            rules = commit_rule_lines(text)
            if rules:  # found by code over the whole sheet, so the cut above cannot hide it
                out["commit_kurali_kaynakta"] = "\n".join(rules)
            deadlines = extract_deadlines(text, year=year)
        out["tarihler"] = "\n".join(deadline_line(d, today) for d in deadlines) or "tarih bulunamadı"
        final = [d for d in deadlines if _upper_tr(d["label"]) == "TESLİM"]  # exact name: "ARA TESLİM" is another one
        if final:
            out["asil_teslim"] = "\n".join(deadline_line(d, today) for d in final)
    repo = _setting(context, "repo", "WEEK_REPO")
    if repo:
        since = context.get("since") or (today - timedelta(days=7)).isoformat()
        try:
            r = commit_rule_check(Path(os.path.expanduser(str(repo))), since)
            out["commit_kurali"] = (f"{since} sonrası: {r['commits']} commit, {r['days']} farklı gün, "
                                    f"{r['night_commits']} gece commiti; kural {'tamam' if r['ok'] else 'TAMAM DEĞİL'}")
        except Exception as exc:
            out["commit_kurali"] = f"okunamadı: {exc}"
    else:
        out["commit_kurali"] = "atlandı: WEEK_REPO tanımlı değil, commit sayımı yapılmadı (sayı bilinmiyor)"
    if out.get("_skip_model"):
        lines = [f"{out['gorev']}; görevler ve teslim tarihleri bilinmiyor."]
        if "commit_kurali" in out:
            lines.append(f"Commit kuralı: {out['commit_kurali']}")
        out["_metin"] = "\n".join(lines)
    return out


def after_run(out, sources: dict, context: dict) -> None:
    sample = str(sources.get("veri_kaynagi") or "").strip()
    if sample and not out.text.startswith(sample):
        out.text = f"{sample}\n\n{out.text}"
