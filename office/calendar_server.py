"""The office's own read-only calendar MCP server (stdio).

There is deliberately no write tool: events are only added by the approved executor.
"""

import os
from datetime import date, datetime, timedelta
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from office.calendar_ics import calendar_path, free_slots as _free_slots, read_events

mcp = FastMCP("office-calendar")
OFFICE_DIR = Path(__file__).resolve().parent.parent


def _path() -> Path:
    return calendar_path(OFFICE_DIR, os.environ)


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


@mcp.tool()
def list_events(start: str, end: str) -> list[dict]:
    """List calendar events between two ISO dates/datetimes (end exclusive)."""
    return [
        {
            "summary": e.summary,
            "start": e.start.isoformat(),
            "end": e.end.isoformat(),
            "location": e.location,
            "uid": e.uid,
        }
        for e in read_events(_path(), _dt(start), _dt(end))
    ]


@mcp.tool()
def free_slots(day: str, min_minutes: int = 60) -> list[dict]:
    """Free slots (09:00-22:00) on an ISO day that are at least min_minutes long."""
    d = date.fromisoformat(day)
    events = read_events(_path(), datetime(d.year, d.month, d.day), datetime(d.year, d.month, d.day) + timedelta(days=1))
    return [
        {"start": s.isoformat(), "end": e.isoformat()}
        for s, e in _free_slots(events, d, min_minutes=min_minutes)
    ]


if __name__ == "__main__":
    mcp.run()
