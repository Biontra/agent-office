"""One lock for heavy local work: the local model and Whisper never run at the same time."""

import threading

HEAVY_LOCK = threading.Lock()
