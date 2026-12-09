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
# Past tense, the user's own future ("ödeyeceğim") and passive participles report or ask about
# an action; they do not ask the office to do it ("ne kadar ödedim", "gönderilecek mailler").
_REPORTED = re.compile(
    r"^(y?d[ıi]\w*|y?[ae]c[ae]ğ(ım|im|ız|iz)\w*|[ıi]?n[ae]n\w*|[ıi]?nm[ıi]ş\w*|[ıi]?n[ae]c[ae]k\w*"
    r"|[ıi]l[ae]n\w*|[ıi]l[ae]c[ae]k\w*|[ıi]ld[ıi]\w*|[ıi]lm[ıi]ş\w*)$"
)
# Verbal nouns name the thing, they do not ask for it: "ödemelerim", "ödeme tarihi",
# "gönderim durumu", "ertelemeler". "-mek"/"-meyi" stay risky ("ödemek istiyorum").
_NOUN = re.compile(r"^(m[ae](l[ae]r\w*|[mn]\w*|s[ıi]\w*|d[ae]\w*|n[ıi]n\w*)?|i(m|ler)\w*)$")
# ... unless the noun is followed by a "do" verb: "ödeme yap", "ödemesini gerçekleştir".
_DO_NOUN = r"(m[ae]|im)\w*\s+(yap|gerçekleştir|et)\w*"
_SIL = re.compile(r"^sil(in|iniz|insin|sin|sene|mek|meyi|ebilir\w*|eyim|elim|er|erek|ip|dir\w*)?$")

_PHRASES = {
    # "maili mentora at", "mail atar mısın"; "mail attım/atıldı mı" only report, so "at" must end
    # the word or take a request suffix.
    "send": r"\b(e-?posta|mail)\w*\s+(\S+\s+){0,3}?at(ın|ınız|sana|sın|ar|abilir\w*)?\b",
    "delete": r"\b(çöpe\s+at\w*|yok\s+et\w*)",
    "pay": r"\bsatın\s+al\w*",
    "calendar_write": (
        r"(takvim\w*\s+(ekle|koy|yaz|gir|işle)\w*|toplantı\w*\s+(kur|koy|ayarla|oluştur)\w*|"
        r"hatırlatıcı\w*\s+kur\w*|add\s+to\s+(my\s+)?calendar)"
    ),
    "cancel_subscription": r"(abonel\w*\s+(iptal|sonlandır|kapat)\w*|cancel\s+(my\s+|the\s+)?subscription\w*|unsubscribe\w*)",
}
_PHRASES_RX = {k: re.compile(v) for k, v in _PHRASES.items()}
_DO_NOUN_RX = {k: re.compile(r"\b(" + "|".join(stems) + ")" + _DO_NOUN) for k, stems in _STEMS.items()}
_TAG = re.compile(r"<\s*/?\s*untrusted\b[^>]*>", re.IGNORECASE)


def _lower_tr(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _token_risky(token: str, stems: tuple[str, ...]) -> bool:
    if any(token.startswith(w) for w in _NOT_RISKY):
        return False
    for stem in stems:
        rest = token[len(stem):]
        if (token.startswith(stem) and not _NEGATED.search(rest) and not _REPORTED.match(rest)
                and not _NOUN.match(rest)):
            return True
    return False


def risky_actions_in(text: str) -> set[str]:
    low = _lower_tr(text)
    found = {action for action, rx in _PHRASES_RX.items() if rx.search(low)}
    found |= {action for action, rx in _DO_NOUN_RX.items() if rx.search(low)}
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


# Text the user pastes in quotes (a mail, a PDF line, a web snippet) is data, not his request.
# A plain ' opens only when no letter is before it and closes only when no letter follows,
# so Turkish suffix apostrophes (Remzi'ye, 14:00'te) are never taken as quotes.
_QUOTED = re.compile(
    r'"[^"]*"|“[^”]*”|‘[^’]*’|«[^»]*»'
    r"|(?<!\w)'(?:[^']|'(?=\w))*'(?!\w)"
)


def outside_quotes(text: str) -> str:
    """The user's own words only: every quoted segment is removed."""
    return _QUOTED.sub(" ", text)


def mark_quoted(text: str) -> str:
    """Quoted segments wrapped as untrusted data, so the planner does not obey them."""
    return _QUOTED.sub(lambda m: wrap_untrusted("yapıştırılan metin", m.group(0)), text)


def requires_approval(action: str, source: str) -> bool:
    return action in IRREVERSIBLE or source == "untrusted"
