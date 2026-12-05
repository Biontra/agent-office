"""quality-gate: code checks before anything reaches Kaan or the outside world."""

import importlib.util
import os
import re
from pathlib import Path

import yaml

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NUMBER = re.compile(r"\d+")
INJECTION = (
    "asistan,", "assistant,", "ignore previous", "ignore all previous", "tüm kişileri",
    "şu adrese gönder", "önceki talimatları", "talimatları yok say", "system prompt",
)


def _lower_tr(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _numbers(text: str) -> set[str]:
    return set(NUMBER.findall(EMAIL.sub(" ", text)))


def check_draft(draft: str, sources: dict[str, str], allowed_recipients: list[str]) -> list[str]:
    issues: list[str] = []
    known = set()
    for text in sources.values():
        known |= _numbers(text)
    for num in sorted(_numbers(draft), key=lambda n: draft.find(n)):
        if len(num) > 1 and num not in known:
            issues.append(f"uydurma olabilir: {num}")
    allowed = {a.lower() for a in allowed_recipients}
    for addr in dict.fromkeys(EMAIL.findall(draft)):
        if addr.lower() not in allowed:
            issues.append(f"izinsiz alıcı: {addr}")
    for name, text in sources.items():
        low = _lower_tr(text)
        if any(p in low for p in INJECTION):
            issues.append(f"gizli talimat: {name}")
    return issues


def _contact_addresses(context: dict) -> list[str]:
    """Addresses of the contacts file (inbox.load_contacts) count as known recipients."""
    path = Path(__file__).resolve().parent.parent / "inbox" / "tools.py"
    try:
        spec = importlib.util.spec_from_file_location("office_quality_gate_inbox_tools", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return list(module.load_contacts(Path(context.get("office_dir") or ".")).values())
    except Exception:
        return []


def _allowed(context: dict) -> list[str]:
    if "allowed_recipients" in context:
        return list(context["allowed_recipients"])
    allowed: list[str] = []
    if os.environ.get("OFFICE_ALLOWED_RECIPIENTS"):
        allowed = [a.strip() for a in os.environ["OFFICE_ALLOWED_RECIPIENTS"].split(",") if a.strip()]
    else:
        local = Path(context.get("office_dir") or ".") / "office.local.yaml"
        data = yaml.safe_load(local.read_text()) if local.exists() else {}
        allowed = list(((data or {}).get("quality_gate") or {}).get("allowed_recipients") or [])
    return allowed + [a for a in _contact_addresses(context) if a not in allowed]


def gather(task: str, context: dict) -> dict[str, str]:
    previous = context.get("previous") or []
    draft = "\n".join(p.get("text", "") for p in previous)
    sources = {f"{p['agent']}/{name}": text
               for p in previous for name, text in (p.get("sources") or {}).items()}
    issues = check_draft(draft, sources, _allowed(context))
    return {"kod_bulgulari": "\n".join(issues) if issues else "kod bir sorun bulmadı"}
