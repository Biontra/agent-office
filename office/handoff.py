"""Keyword gate for handoff sessions: the secretary only opens and closes the door."""

import re

HANDOFF_WORDS = ("fizik partneri", "fikrimi sorgula", "hocayla tartışacağım", "nasıl biliyoruz",
                 "nasıl ayırt ederim", "nasıl kurardık", "neye dayanarak")
# The user's plain words for physics. Off-topic ones ("fizik dersim ne zaman") the partner
# itself answers with konu_disi, and the sentence goes the normal way.
HANDOFF_TOPICS = ("fizik", "fens111", "warm-up", "warmup")
END_WORDS = ("bitir", "yeter")


def _fold(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def wants_handoff(sentence: str) -> bool:
    folded = _fold(sentence)
    return any(w in folded for w in HANDOFF_WORDS + HANDOFF_TOPICS)


def wants_end(sentence: str) -> bool:
    """The whole sentence is an end word, or its first word is."""
    words = re.findall(r"\w+", _fold(sentence))
    return bool(words) and words[0] in END_WORDS
