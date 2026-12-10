"""Keyword gate for handoff sessions: the secretary only opens and closes the door."""

import re

HANDOFF_WORDS = ("fizik partneri", "fikrimi sorgula", "hocayla tartışacağım", "nasıl biliyoruz",
                 "nasıl ayırt ederim", "nasıl kurardık", "neye dayanarak")
# In chat the partner opens only with the explicit command; plain sentences that mention physics go the normal way.
COMMAND = "/fizik"
END_WORDS = ("bitir", "yeter")
SEPARATORS = (":", ",")


def _fold(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def command_rest(sentence: str) -> str | None:
    """The text after a leading "/fizik" (may be ""), or None when the sentence is not that command."""
    text = sentence.lstrip()
    explicit = re.match(r"fizik (?:d[üu][şs][üu]nme )?partneri\s*[:,]\s*", text, re.I)
    if explicit:
        return text[explicit.end():].strip()
    if _fold(text[:len(COMMAND)]) != COMMAND:
        return None
    rest = text[len(COMMAND):]
    if rest and not (rest[0].isspace() or rest[0] in SEPARATORS):
        return None  # "/fizikçi" is not the command
    rest = rest.lstrip()
    if rest[:1] in SEPARATORS:  # "/fizik: Dünya dönüyor", "/fizik, ..."
        rest = rest[1:]
    return rest.strip()


def wants_handoff(sentence: str) -> bool:
    return command_rest(sentence) is not None


def wants_end(sentence: str) -> bool:
    """The whole sentence is an end word, or its first word is."""
    words = re.findall(r"\w+", _fold(sentence))
    return bool(words) and words[0] in END_WORDS
