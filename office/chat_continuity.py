"""Short-lived per-tab context. Never record hidden replies; one tab's context never reaches another tab."""
from collections import OrderedDict, deque
import re
from threading import Lock
from time import monotonic

MAX_TURNS = 3
MAX_TABS = 128
TTL = 30 * 60

_TR = str.maketrans("çğıöşü", "cgiosu")
_ADDRESS = r"(?:kral|kanka|knk|hocam|dostum|emekci)"
_SMALL_TALK = re.compile(
    rf"(?:{_ADDRESS} )?(?P<greeting>selam(?:lar)?|merhaba|hey|gunaydin|iyi (?:aksamlar|geceler)"
    r"|nab(?:er|ersin)|nasilsin|ne haber|ne var ne yok|ne yapi(?:yor)?sun|nap(?:i?yo(?:r)?sun|tin))"
    rf"(?: ya)?(?: {_ADDRESS})?(?: ya)?"
)


def small_talk_answer(sentence: str) -> str | None:
    """Only standalone social turns. A status question about a named task is not small talk."""
    words = " ".join(re.findall(r"[^\W_]+", sentence.casefold().replace("\u0307", "").translate(_TR)))
    match = _SMALL_TALK.fullmatch(words)
    if match is None:
        return None
    greeting = match["greeting"]
    if greeting in {"selam", "selamlar", "merhaba", "hey"}:
        return "Selam, buradayım."
    if greeting in {"gunaydin", "iyi aksamlar", "iyi geceler"}:
        return {"gunaydin": "Günaydın!", "iyi aksamlar": "İyi akşamlar!", "iyi geceler": "İyi geceler!"}[greeting]
    return "Buradayım. Sende ne var ne yok?"


class ChatContinuity:
    def __init__(self):
        self._tabs = OrderedDict()
        self._lock = Lock()

    def get(self, key):
        if not key:
            return ()
        with self._lock:
            previous = self._tabs.get(key)
            if previous is None:
                return ()
            if monotonic() - previous[0] >= TTL:
                del self._tabs[key]
                return ()
            return tuple(previous[1])

    def explanation(self, key):
        if not key:
            return None
        with self._lock:
            previous = self._tabs.get(key)
            if previous and monotonic() - previous[0] < TTL:
                return previous[2]
            return None

    def clear(self, key):
        if key:
            with self._lock:
                self._tabs.pop(key, None)

    def add(self, key, sentence, reply, *, hidden=False, explanation=None):
        # A standalone greeting should neither re-open a prior task nor erase the referent of “peki onu…”.
        if not key or small_talk_answer(sentence) is not None:
            return
        text = "[Hassas yanıt; sohbet bağlamına alınmadı.]" if hidden else reply.text[:430]
        with self._lock:
            previous = self._tabs.pop(key, None)
            turns = previous[1] if previous and monotonic() - previous[0] < TTL else deque(maxlen=MAX_TURNS)
            turns.append((sentence[:380], text))
            self._tabs[key] = (monotonic(), turns, None if hidden else explanation)
            while len(self._tabs) > MAX_TABS:
                self._tabs.popitem(last=False)
