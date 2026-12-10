"""Keyword gate for handoff sessions: the secretary only opens and closes the door."""

import re

HANDOFF_WORDS = ("fizik partneri", "fikrimi sorgula", "hocayla tartışacağım", "nasıl biliyoruz",
                 "nasıl ayırt ederim", "nasıl kurardık", "neye dayanarak")
# A named request is allowed with or without punctuation; unrelated mentions stay in normal chat.
COMMAND = "/fizik"
END_WORDS = ("bitir", "yeter")
SEPARATORS = (":", ",")


def _fold(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def _ascii(text: str) -> str:
    return _fold(text).translate(str.maketrans("çğıöşü", "cgiosu"))


def question_only_requested(text: str) -> bool:
    return bool(re.search(r"\b(?:(?:tek|sadece) (?:bir |bi )?soru\w*|"
                          r"(?:cevab|yanit|cozum)\w* (?:verme|soyleme|anlatma)\w*)\b", _ascii(text)))


def direct_answer_requested(text: str) -> bool:
    return bool(re.search(r"\b(?:cevabi|yaniti|cozumu) (?:simdi )?(?:ver|soyle|anlat)\b", _ascii(text)))


def command_rest(sentence: str) -> str | None:
    """The text after a leading "/fizik" (may be ""), or None when the sentence is not that command."""
    text = sentence.lstrip()
    explicit = re.match(r"fizik (?:d[üu][şs][üu]nme )?partneri\s*[:,]\s*", text, re.I)
    if explicit:
        rest = text[explicit.end():].strip()
        if re.fullmatch(r"(?:selam|merhaba|naber|nasilsin)[!.?]*", _ascii(rest)):
            return None
        return rest
    natural = re.match(r"fizik\s+(?:d[üu][şs][üu]nme\s+)?partneri(?:\s+|$)", text, re.I)
    if natural:
        rest = text[natural.end():].strip()
        folded = _ascii(rest)
        # A named request to question the user's thinking is not a meta question about the agent.
        if (not rest or question_only_requested(rest) or
                re.search(r"\b(?:sorgula\w*|bana soru sor\w*)\b", folded) or wants_end(rest)):
            return rest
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
