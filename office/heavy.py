"""One lock for heavy local work: the local model, Whisper and ffmpeg never run at the same time.

It is a re-entrant in-process lock plus an fcntl file lock under the office dir, so the panel,
the scheduler, `make once` and the MCP server process exclude each other too.
"""

import fcntl
import os
import threading
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent


def _lock_path() -> Path:
    return Path(os.environ.get("OFFICE_DIR") or REPO_DIR) / "memory" / "heavy.lock"


class HeavyLock:
    def __init__(self) -> None:
        self._rlock = threading.RLock()
        self._depth = 0
        self._fd: int | None = None

    def acquire(self, blocking: bool = True) -> bool:
        if not self._rlock.acquire(blocking):
            return False
        if self._depth == 0:
            try:
                got, fd = self._take_file(blocking)
            except BaseException:
                self._rlock.release()
                raise
            if not got:
                self._rlock.release()
                return False
            self._fd = fd
        self._depth += 1
        return True

    @staticmethod
    def _take_file(blocking: bool) -> tuple[bool, int | None]:
        path = _lock_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:  # no writable office dir: the in-process lock alone still holds
            return True, None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except OSError:
            os.close(fd)
            return False, None
        return True, fd

    def release(self) -> None:
        self._depth -= 1
        if self._depth == 0 and self._fd is not None:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = None
        self._rlock.release()

    def __enter__(self) -> "HeavyLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


HEAVY_LOCK = HeavyLock()
