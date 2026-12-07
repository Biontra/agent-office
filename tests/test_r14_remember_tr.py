import pytest

from office.secretary import handle
from office.store import Store
from tests.test_secretary import ENV, FakeModels, make_office, remember


def saved(tmp_path, sentence, model_text):
    office = make_office(tmp_path)
    reply = handle(sentence, office_dir=office, call=FakeModels(remember(model_text)), env=ENV)
    prefs = Store(office / "memory" / "office.db").preferences_for("a")
    return reply, [p["text"] for p in prefs]


@pytest.mark.parametrize("sentence,model,expected", [
    ("Bundan sonra İptal maillerini önemsiz say", "iptal maillerini önemsiz say", "iptal maillerini önemsiz say"),
    ("Bundan sonra iptal maillerini önemsiz say", "İptal maillerini önemsiz say", "İptal maillerini önemsiz say"),
    ("Bundan sonra İstanbul maillerini önemsiz say", "İstanbul maillerini önemsiz say", "İstanbul maillerini önemsiz say"),
    ("Bundan sonra ISPARTA maillerini önemsiz say", "ısparta maillerini önemsiz say", "ısparta maillerini önemsiz say"),
    ("Bundan sonra ısparta maillerini önemsiz say", "ISPARTA maillerini önemsiz say", "ISPARTA maillerini önemsiz say"),
])
def test_model_text_stored_when_it_matches_ignoring_turkish_case(tmp_path, sentence, model, expected):
    reply, prefs = saved(tmp_path, sentence, model)
    assert prefs == [expected]
    assert reply.text == f"Not aldım: {expected}"


def test_invented_text_falls_back_to_whole_sentence(tmp_path):
    sentence = "Bundan sonra İptal maillerini önemsiz say"
    _, prefs = saved(tmp_path, sentence, "uydurma bir şey")
    assert prefs == [sentence]


@pytest.mark.parametrize("sentence,model", [
    ("Bundan sonra mailleri silme", "sil"),
])
def test_partial_word_model_text_falls_back_to_whole_sentence(tmp_path, sentence, model):
    _, prefs = saved(tmp_path, sentence, model)
    assert prefs == [sentence]


def test_whole_word_part_of_sentence_is_accepted(tmp_path):
    _, prefs = saved(tmp_path, "Bundan sonra mailleri silme", "mailleri silme")
    assert prefs == ["mailleri silme"]


@pytest.mark.parametrize("sentence,model", [
    ("Bundan sonra IPTAL maillerini önemsiz say", "iptal maillerini önemsiz say"),
    ("Bundan sonra ISPARTA maillerini önemsiz say", "isparta maillerini önemsiz say"),
    ("Bundan sonra iptal maillerini önemsiz say", "IPTAL maillerini önemsiz say"),
])
def test_ascii_capital_i_matches_english_lowercase(tmp_path, sentence, model):
    _, prefs = saved(tmp_path, sentence, model)
    assert prefs == [model]


@pytest.mark.parametrize("sentence,model", [
    ("Bundan sonra İptal maillerini önemsiz say", "iptal maillerini önemsiz say"),
    ("Bundan sonra iptal maillerini önemsiz say", "İptal maillerini önemsiz say"),
])
def test_nfd_dotted_capital_i_is_normalized(tmp_path, sentence, model):
    _, prefs = saved(tmp_path, sentence, model)
    assert prefs == [model]


def test_blank_model_text_never_counts_as_a_match():
    from office.secretary import _contains_words
    assert not _contains_words("", "Bundan sonra mailleri silme")
    assert not _contains_words("   ", "Bundan sonra mailleri silme")


@pytest.mark.parametrize("sentence,model", [
    ("Bundan sonra mailleri silme.", "."),
    ("Tamam 👍", "👍"),
    ("Bundan sonra mailleri silme!!", "!!"),
    ("Bundan sonra mailleri silme - tamam", " - "),
])
def test_punctuation_or_emoji_only_model_text_falls_back_to_whole_sentence(tmp_path, sentence, model):
    _, prefs = saved(tmp_path, sentence, model)
    assert prefs == [sentence.strip()]


def test_punctuation_or_emoji_only_part_is_not_a_word_match():
    from office.secretary import _contains_words
    assert not _contains_words(".", "Mailleri silme.")
    assert not _contains_words("👍", "Tamam 👍")
