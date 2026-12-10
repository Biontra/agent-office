"""project-watch: read-only repo scanner (git + optional gh)."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import yaml

HANDOFF_FILES = ("DEVIR.md", "STATE.md", "HANDOFF.md")
TIMEOUT = 20


def _git(repo: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                             timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def days_ago(epoch: int, now: float | None = None) -> str:
    """Turkish age from the commit time; git's %cr is English ("3 days ago")."""
    days = max(0, int(((time.time() if now is None else now) - epoch) // 86400))
    return "bugün, 0 gün önce" if days == 0 else f"{days} gün önce"


def _last_commit(path: Path) -> str:
    raw = _git(path, "log", "-1", "--format=%h%x00%s%x00%ct")
    if not raw:
        return ""
    sha, subject, stamp = (raw.split("\x00") + ["", ""])[:3]
    return f"{sha} {subject} ({days_ago(int(stamp))})" if stamp.strip().isdigit() else f"{sha} {subject}"


def scan_repo(path: Path) -> dict:
    path = Path(path)
    status = _git(path, "status", "--porcelain", "--untracked-files=all")
    ahead = _git(path, "rev-list", "--count", "@{u}..HEAD")
    note = None
    for name in HANDOFF_FILES:
        f = path / name
        if f.is_file():
            note = "\n".join(f.read_text(errors="replace").splitlines()[:20])
            break
    return {
        "path": str(path),
        "branch": _git(path, "symbolic-ref", "--short", "HEAD") or _git(path, "rev-parse", "--short", "HEAD") or "?",
        "uncommitted": len([ln for ln in status.splitlines() if ln.strip()]) if status is not None else None,
        "ahead": int(ahead) if ahead and ahead.isdigit() else None,
        "last_commit": _last_commit(path),
        "handoff_note": note,
    }


def repo_paths(context: dict) -> list[Path]:
    if context.get("repos"):
        raw = list(context["repos"])
    elif os.environ.get("OFFICE_REPOS"):
        raw = os.environ["OFFICE_REPOS"].split(",")
    else:
        local = Path("office.local.yaml")
        data = yaml.safe_load(local.read_text()) if local.exists() else {}
        raw = ((data or {}).get("project_watch") or {}).get("repos") or []
    return [Path(os.path.expanduser(str(p).strip())) for p in raw if str(p).strip()]


def _open_prs(repo: Path) -> str | None:
    if not shutil.which("gh"):
        return None
    try:
        res = subprocess.run(["gh", "pr", "list", "--json", "number,title,url"], cwd=repo,
                             capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    try:
        prs = json.loads(res.stdout or "[]")
    except json.JSONDecodeError:
        return None
    return "\n".join(f"#{p['number']} {p['title']} {p['url']}" for p in prs) or "açık PR yok"


def _summary(info: dict, prs: str | None) -> str:
    lines = [
        f"repo: {Path(info['path']).name} ({info['path']})",
        f"dal: {info['branch']}",
        f"commit edilmemiş dosya: {info['uncommitted'] if info['uncommitted'] is not None else 'okunamadı'}",
        f"gönderilmemiş commit: {'bilinmiyor (uzak dal yok)' if info['ahead'] is None else info['ahead']}",
        f"son commit: {info['last_commit'] or '(commit yok)'}",
    ]
    if prs is not None:
        lines.append(f"açık PR'lar:\n{prs}")
    if info["handoff_note"]:
        lines.append(f"nerede kaldık notu:\n{info['handoff_note']}")
    return "\n".join(lines)


def gather(task: str, context: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    paths = repo_paths(context)
    if not paths:
        return {"repos": "İzlenecek repo tanımlı değil (OFFICE_REPOS ya da office.local.yaml)."}
    for path in paths:
        key = f"repo:{path.name}"
        if not path.exists():
            out[key] = f"okunamadı: {path} yok"
        elif _git(path, "rev-parse", "--git-dir") is None:
            out[key] = f"okunamadı: {path} git deposu değil"
        else:
            try:
                prs = _open_prs(path) if context.get("use_gh", True) else None
                out[key] = _summary(scan_repo(path), prs)
            except Exception as exc:
                out[key] = f"okunamadı: {path}: {exc}"
    return out
