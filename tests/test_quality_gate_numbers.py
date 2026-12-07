from pathlib import Path

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent


def gate(draft, src):
    t = load_tools(load_agents(ROOT / "agents")["quality-gate"])
    return t.check_draft(draft, {"s": src}, [])


def test_decimal_comma_matches_dot_in_source():
    assert gate("Fiyat 9,99 TL.", "Fiyat 9.99 TL") == []


def test_decimal_not_split_into_parts():
    assert gate("Tutar 189,90 TL.", "Tutar 189,90 TL") == []
    assert gate("Tutar 189,90 TL.", "Tutar 189.90 TL") == []


def test_thousands_vs_decimal_distinct():
    assert gate("Toplam 285.476 kişi", "285.476 kişi") == []
    assert gate("Toplam 1.234,56 TL", "1.234,56 TL") == []
    assert gate("Toplam 1.234,56 TL", "1234.56 TL") == []
    assert gate("Fiyat 9.99 TL", "9.99 TL") == []
    assert gate("Fiyat 285.476 TL", "285476") == []


def test_million_rounding_clean():
    assert gate("Yaklaşık 165 milyon kullanıcı.", "Kullanıcı: 164.870.153") == []


def test_million_wrong_rounding_flagged():
    assert gate("Yaklaşık 170 milyon kullanıcı.", "Kullanıcı: 164.870.153") != []


def test_million_without_source_flagged():
    assert gate("Yaklaşık 165 milyon kullanıcı.", "Kullanıcı sayısı yok") != []


def test_billion_rounding_clean():
    assert gate("3 milyar dolar", "Hacim 2.980.000.000") == []


def test_invented_price_and_percent_flagged():
    assert gate("Ücret 47,50 TL", "Ücret 9,99 TL") != []
    assert gate("Oran %90 arttı", "Oran %9 arttı") != []
    assert gate("Fiyat 189,90", "Fiyat 189,50")  != []


def test_trailing_zero_decimal_equal():
    assert gate("Tutar 189,90 TL", "Tutar 189.9 TL") == []


def test_decimal_fraction_alone_does_not_match():
    assert gate("Fiyat 9,99 TL", "Fiyat 19,99 TL") != []


# R4. an amount with a currency is one number, not a time
def test_money_not_split_like_time():
    assert gate("30 TL", "12.30 TL") == ["uydurma olabilir: 30"]
    assert gate("12 TL", "12.30 TL") == ["uydurma olabilir: 12"]
    assert gate("12,30 TL", "12.30 TL") == []


# R6. suffixed scale words ("milyonluk") keep their scale
def test_suffixed_scale_word():
    assert gate("150 milyonluk bütçe", "150 TL harcama") == ["uydurma olabilir: 150 milyon"]
    assert gate("165 milyon TL", "165 milyonluk bütçe") == []


# R7. "bin" is a scale word
def test_thousand_scale_word():
    assert gate("150 bin TL", "150 TL") == ["uydurma olabilir: 150 bin"]
    assert gate("150 bin TL", "150.000 TL") == []
    assert gate("150 bina", "150 bina") == []
