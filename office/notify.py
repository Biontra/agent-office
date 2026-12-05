"""Desktop notification via osascript. Text goes in as argv, never as AppleScript source."""

import subprocess
import sys

SCRIPT = ["-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
          "-e", "end run"]


def notify(title: str, body: str, run=subprocess.run) -> bool:
    if sys.platform != "darwin":
        return False
    try:
        result = run(["osascript", *SCRIPT, title, body], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return getattr(result, "returncode", 1) == 0
