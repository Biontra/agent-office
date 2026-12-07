from pathlib import Path

import pytest

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent


def gate(draft, src):
    t = load_tools(load_agents(ROOT / "agents")["quality-gate"])
    return t.check_draft(draft, {"s": src} if src is not None else {}, [])


# 1. dates
@pytest.mark.parametrize("draft,src", [
    ("15 Aralık", "15.12.2026"),
    ("22 Aralık", "22.12.2026"),
    ("10 Aralık", "10.12.2026"),
    ("15 Aralık", "15.12"),
    ("15 Aralık", "15.12.2026 09:00"),
    ("Toplantı 15.12.2026 günü", "15 Aralık 2026"),
])
def test_date_day_matches_dotted_date(draft, src):
    assert gate(draft, src) == []


# 2. time
def test_time_colon_matches_dot():
    assert gate("Saat 11:30", "Saat 11.30") == []


# 3. leading zero
def test_leading_zero_not_skipped_as_single_digit():
    assert gate("007 nolu kod", "") == ["uydurma olabilir: 007"]


# 4. scale word must match
def test_billion_vs_million_flagged():
    assert gate("165 milyar TL", "Gelir 165 milyon TL") != []
    assert gate("165 milyon TL", "Gelir 165 milyon TL") == []


# 5. loose rounding
def test_loose_rounding_flagged():
    assert gate("1 milyon", "Ciro 500.000 TL") != []
    assert gate("0 milyon", "Yıl 2026") != []


# b) must stay clean
@pytest.mark.parametrize("draft,src", [
    ("15.12", "Sal 15.12 09:00-11:00"),
    ("9 Aralık", "09.12.2026"),
    ("11:00", "11:00-13:00"),
    ("09:00", "9:00"),
    ("8 gün sonra", "8 gün sonra"),
    ("165 milyon", "164.870.153"),
    ("9,99", "9.99"),
    ("189,90", "189,90"),
    ("285.476", "285.476"),
])
def test_clean_pairs(draft, src):
    assert gate(draft, src) == []


# c) alarms must stay
@pytest.mark.parametrize("draft,src", [
    ("170 milyon", "164.870.153"),
    ("47,50 TL", ""),
    ("%90", ""),
])
def test_alarms_stay(draft, src):
    assert gate(draft, src) != []


# R1. single digits next to a month name or in a time are checked
@pytest.mark.parametrize("draft,src,bad", [
    ("5 Aralık", "15.12.2026", "5 Aralık"),
    ("1 Ocak", "31.12.2026", "1 Ocak"),
    ("Saat 9:30", "Saat 10:30", "9:30"),
    ("Saat 9 toplantı", "Saat 10 toplantı", "Saat 9"),
])
def test_single_digit_in_date_or_time_checked(draft, src, bad):
    assert gate(draft, src) == [f"uydurma olabilir: {bad}"]


# R1. context-free single digits are still skipped
@pytest.mark.parametrize("draft", ["1. madde", "Listede 3 gün var", "2 kişi gelir"])
def test_context_free_single_digit_skipped(draft):
    assert gate(draft, "") == []


# R2. leading zero matches only the same spelling
def test_leading_zero_needs_same_spelling():
    assert gate("007 nolu", "kod 7") == ["uydurma olabilir: 007"]
    assert gate("007 nolu", "kod 007") == []


# R3. day and month compared as a pair
@pytest.mark.parametrize("draft,src", [
    ("12 Mart", "03.12.2026"),
    ("3 Aralık", "12.03.2026"),
])
def test_day_month_swapped_flagged(draft, src):
    assert gate(draft, src) == [f"uydurma olabilir: {draft}"]


# R5. clean pairs that used to raise false alarms
def test_time_matches_saat_hour():
    assert gate("9:00", "saat 9") == []


def test_iso_date_matches_day_month_only_year_flagged():
    assert gate("2026-12-15", "15 Aralık") == ["uydurma olabilir: 2026"]
    assert gate("2026-12-15", "15 Aralık 2026") == []


# pairs that passed the previous review must stay clean
@pytest.mark.parametrize("draft,src", [
    ("165 milyon", "164.986.092"),
    ("Saat 11.30", "11:30"),
    ("15 Aralık", "15.12.2026"),
])
def test_previous_review_pairs_clean(draft, src):
    assert gate(draft, src) == []


def test_time_followed_by_comma_in_source():
    t = load_tools(load_agents(ROOT / "agents")["quality-gate"])
    assert t.check_draft("Ders 10:50", {"k": "Ders 10:50, A-201"}, []) == []


def test_time_followed_by_comma_in_draft():
    assert gate("Ders 10:50, A-201", "Ders 10:50 A-201") == []


def test_decimal_with_comma_still_not_a_time():
    assert gate("Saat 12:30", "Oran 12,30 oldu") == ["uydurma olabilir: 12:30"]
