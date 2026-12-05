"""quality-gate: code checks before anything reaches Kaan or the outside world."""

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


def _allowed(context: dict) -> list[str]:
    if "allowed_recipients" in context:
        return list(context["allowed_recipients"])
    if os.environ.get("OFFICE_ALLOWED_RECIPIENTS"):
        return [a.strip() for a in os.environ["OFFICE_ALLOWED_RECIPIENTS"].split(",") if a.strip()]
    local = Path("office.local.yaml")
    data = yaml.safe_load(local.read_text()) if local.exists() else {}
    return list(((data or {}).get("quality_gate") or {}).get("allowed_recipients") or [])


def gather(task: str, context: dict) -> dict[str, str]:
    previous = context.get("previous") or []
    draft = "\n".join(p.get("text", "") for p in previous)
    sources = {f"{p['agent']}/{name}": text
               for p in previous for name, text in (p.get("sources") or {}).items()}
    issues = check_draft(draft, sources, _allowed(context))
    return {"kod_bulgulari": "\n".join(issues) if issues else "kod bir sorun bulmadı"}
