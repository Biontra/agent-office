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


def find_task_files(folder: Path) -> list[Path]:
    folder = Path(folder)
    files = [p for p in folder.iterdir()
             if p.is_file() and p.suffix.lower() in (".pdf", ".txt") and TASK_FILE.search(p.stem)]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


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
            before = line[pos:m.start()].strip(" ·-|\t")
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
    year = context.get("year") or date.today().year
    week_dir = Path(os.path.expanduser(str(_setting(context, "week_dir", "WEEK_PDF_DIR")
                                           or REPO_ROOT / "examples" / "week")))
    out["bugun"] = date.today().isoformat()
    if not week_dir.is_dir():
        out["gorev"] = f"okunamadı: {week_dir} yok"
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
            out[f"gorev:{path.name}"] = text[:MAX_CHARS]
            deadlines = extract_deadlines(text, year=year)
        out["tarihler"] = "\n".join(
            f"{d['label']}: {d['date']}" + (f" {d['time']}" if d["time"] else "") for d in deadlines
        ) or "tarih bulunamadı"
    repo = _setting(context, "repo", "WEEK_REPO")
    if repo:
        since = context.get("since") or (date.today() - timedelta(days=7)).isoformat()
        try:
            r = commit_rule_check(Path(os.path.expanduser(str(repo))), since)
            out["commit_kurali"] = (f"{since} sonrası: {r['commits']} commit, {r['days']} farklı gün, "
                                    f"{r['night_commits']} gece commiti; kural {'tamam' if r['ok'] else 'TAMAM DEĞİL'}")
        except Exception as exc:
            out["commit_kurali"] = f"okunamadı: {exc}"
    return out
