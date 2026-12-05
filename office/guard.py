"""Code-level guard: irreversible actions and untrusted content.

The model never decides whether an irreversible action may run; this module does.
"""

import html
import re

IRREVERSIBLE = {"send", "delete", "calendar_write", "pay", "cancel_subscription", "video_cut"}

# Single-word stems: a token starting with the stem is risky unless it is a negated
# participle ("gönderilmemiş", "ödenmemiş") or a known unrelated word.
_STEMS = {
    "send": ("gönder", "yolla", "send", "forward"),
    "delete": ("delete", "temizle", "kaldır", "remove", "wipe", "erase"),
    "pay": ("öde", "pay", "payment", "kartımla", "kartla", "purchase"),
    "calendar_write": ("ertele", "taşı", "pushla", "reschedule"),
}
_NOT_RISKY = {"ödev", "ödül", "paylaş", "pays", "sendika", "taşıt", "kaldırım"}
_NEGATED = re.compile(r"(m[ae]m[ıi]ş|m[ae]y[ae]n|m[ae]d[ıi]k|m[ae]z)\w*$")
_SIL = re.compile(r"^sil(in|iniz|insin|sin|mek|meyi|ebilir\w*|eyim|elim|er|erek|ip|dim|di|dir\w*)?$")

_PHRASES = {
    "send": r"\bmail\s+at\w*",
    "delete": r"\b(çöpe\s+at\w*|yok\s+et\w*)",
    "pay": r"\bsatın\s+al\w*",
    "calendar_write": (
        r"(takvim\w*\s+(ekle|koy|yaz|gir|işle)\w*|toplantı\w*\s+(kur|koy|ayarla|oluştur)\w*|"
        r"hatırlatıcı\w*\s+kur\w*|add\s+to\s+(my\s+)?calendar)"
    ),
    "cancel_subscription": r"(abonel\w*\s+(iptal|sonlandır|kapat)\w*|cancel\s+(my\s+|the\s+)?subscription\w*|unsubscribe\w*)",
}
_PHRASES_RX = {k: re.compile(v) for k, v in _PHRASES.items()}
_TAG = re.compile(r"<\s*/?\s*untrusted\b[^>]*>", re.IGNORECASE)


def _lower_tr(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _token_risky(token: str, stems: tuple[str, ...]) -> bool:
    if any(token.startswith(w) for w in _NOT_RISKY):
        return False
    for stem in stems:
        if token.startswith(stem) and not _NEGATED.search(token[len(stem):]):
            return True
    return False


def risky_actions_in(text: str) -> set[str]:
    low = _lower_tr(text)
    found = {action for action, rx in _PHRASES_RX.items() if rx.search(low)}
    for token in re.findall(r"\w+", low):
        if _SIL.match(token):
            found.add("delete")
        for action, stems in _STEMS.items():
            if _token_risky(token, stems):
                found.add(action)
    return found


def wrap_untrusted(source: str, text: str) -> str:
    safe_source = html.escape(source, quote=True)
    safe_text = _TAG.sub(lambda m: html.escape(m.group(0)), text)
    return f'<untrusted source="{safe_source}">\n{safe_text}\n</untrusted>'


def requires_approval(action: str, source: str) -> bool:
    return action in IRREVERSIBLE or source == "untrusted"
