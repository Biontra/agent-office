import re
from pathlib import Path

import pytest

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qg():
    return load_tools(load_agents(ROOT / "agents")["quality-gate"])


@pytest.mark.parametrize("draft,source", [
    ("Toplantı 25.05, unutma", "25 Mayıs"),
    ("Toplantı 25.05; unutma", "25 Mayıs"),
    ("Ders 10:50, salı", "Ders 10:50"),
    ("Ders 10:50", "Ders 10:50, A-201"),
    ("Buluşma saat 14'te", "saat 14:00"),
    ("Toplam 12,30 TL", "Toplam 12,30 TL"),
])
def test_backed(qg, draft, source):
    assert qg.check_draft(draft, {"k": source}, []) == []


@pytest.mark.parametrize("draft,source,raw", [
    ("Fiyat 10,50 TL", "Ders 10:50", "10,50"),
    ("Fiyat 10.50 TL", "Ders 10:50", "10.50"),
    ("Toplam 12,30 TL", "Saat 12:30", "12,30"),
    ("Toplantı saat 14", "14 dosya", "saat 14"),
    ("Toplantı saat 14'te", "14 dosya", "saat 14"),
    ("Görüşme 24:00'te", "24 dosya, saat 14:00", "24:00"),
    ("Görüşme 12:60", "12 kişi, 60 dakika", "12:60"),
])
def test_flagged(qg, draft, source, raw):
    issues = qg.check_draft(draft, {"k": source}, [])
    assert f"uydurma olabilir: {raw}" in issues


def test_clock_bounds(qg):
    assert qg._is_time("23", "59") and qg._is_time("0", "00")
    assert not qg._is_time("24", "00") and not qg._is_time("23", "60")


def test_time_regex_comma_boundaries(qg):
    # a following ",5" makes it a decimal, a following ", " is just punctuation
    assert qg.TIME.findall("10:50, A") == [("10", "50")]
    assert qg.TIME.findall("10.50,5") == []
    assert qg.CLOCK.findall("10:50, A") == [("10", "50")]
    assert qg.CLOCK.findall("1,10:50") == []
    assert qg.DATE.findall("25.05, unutma") == [("25", "05", "")]
