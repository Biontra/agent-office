"""Short-lived per-tab context. Never record hidden replies; one tab's context never reaches another tab."""
from collections import OrderedDict, deque
from threading import Lock
from time import monotonic

MAX_TURNS = 3
MAX_TABS = 128
TTL = 30 * 60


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

    def add(self, key, sentence, reply, *, hidden=False):
        if not key:
            return
        text = "[Hassas yanıt; sohbet bağlamına alınmadı.]" if hidden else reply.text[:430]
        with self._lock:
            previous = self._tabs.pop(key, None)
            turns = previous[1] if previous and monotonic() - previous[0] < TTL else deque(maxlen=MAX_TURNS)
            turns.append((sentence[:380], text))
            self._tabs[key] = (monotonic(), turns)
            while len(self._tabs) > MAX_TABS:
                self._tabs.popitem(last=False)
