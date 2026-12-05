import shutil
from pathlib import Path

import pytest

from office.pdf_index import Hit, PdfIndex, check_citations

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "courses"


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "courses"
    shutil.copytree(EXAMPLES, d)
    return d


@pytest.fixture
def index(tmp_path):
    return PdfIndex(tmp_path / "courses.db")


def test_index_and_search_returns_page(index, folder):
    assert index.index_folder(folder) > 0
    hits = index.search("Newton üçüncü yasa")
    assert hits[0].file == "FENS111_Lecture_3.txt"
    assert hits[0].page == 3
    assert "tepki" in hits[0].snippet


def test_search_diacritics_insensitive(index, folder):
    index.index_folder(folder)
    a = [(h.file, h.page) for h in index.search("ucuncu")]
    b = [(h.file, h.page) for h in index.search("üçüncü")]
    assert a and a == b


def test_unchanged_file_not_reindexed(index, folder):
    assert index.index_folder(folder) > 0
    assert index.index_folder(folder) == 0


def test_changed_file_replaces_pages(index, folder):
    index.index_folder(folder)
    f = folder / "MATH101_Week_5.txt"
    f.write_text("Yeni sayfa integral\fikinci sayfa")
    import os
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 10))
    assert index.index_folder(folder) == 2
    assert index.search("zincir") == []


def test_broken_pdf_reported(index, folder):
    (folder / "bozuk.pdf").write_bytes(b"\x00\x01 not a pdf")
    index.index_folder(folder)
    assert any(e.startswith("okunamadı: bozuk.pdf") for e in index.errors)
    assert index.search("Newton")  # the rest still works


def test_search_handles_query_punctuation(index, folder):
    index.index_folder(folder)
    assert index.search('Newton "üçüncü" AND (yasa)?')
    assert index.search("") == []


def test_check_citations_flags_unknown_page():
    hits = [Hit("FENS111_Lecture_3.txt", 3, "x")]
    ok = "Bkz. FENS111_Lecture_3.txt s.3 ve s.3."
    assert check_citations(ok, hits) == []
    bad = "FENS111_Lecture_3.txt s.3 ve s.9; ayrıca MATH101_Week_5.txt s.3"
    assert check_citations(bad, hits) == ["kaynakta yok: s.9", "kaynakta yok: s.3"]


def test_check_citations_parenthesised_ok():
    hits = [Hit("FENS111_Lecture_3.txt", 3, "x")]
    assert check_citations("Evet (FENS111_Lecture_3.txt s.3).", hits) == []
    assert check_citations("[FENS111_Lecture_3.txt s.3]", hits) == []


def test_check_citations_ignores_s_dot_inside_words():
    hits = [Hit("FENS111_Lecture_3.txt", 3, "x")]
    assert check_citations("ders.9 ve kurs.5 konuları", hits) == []


def test_nothing_changed_does_not_take_heavy_lock(index, folder, monkeypatch):
    index.index_folder(folder)

    class Boom:
        def __enter__(self):
            raise AssertionError("heavy lock taken although nothing changed")

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("office.pdf_index.HEAVY_LOCK", Boom())
    assert index.index_folder(folder) == 0
