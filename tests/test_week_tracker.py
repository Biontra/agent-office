import os
import subprocess
from pathlib import Path

import pytest

from office.agent_runner import load_tools
from office.config import load_agents

ROOT = Path(__file__).resolve().parent.parent


def tools():
    return load_tools(load_agents(ROOT / "agents")["week-tracker"])


def test_extract_deadlines():
    got = tools().extract_deadlines("TESLİM CUMA 11.12 · 18.00", year=2026)
    assert got == [{"label": "TESLİM", "date": "2026-12-11", "time": "18:00"}]


def test_extract_deadlines_two_on_one_line():
    got = tools().extract_deadlines("ARA TESLİM PZT 07.12 · ÇAR 09.12\nSUNUM PAZAR 13.12 · 19.00", year=2026)
    assert [(d["label"], d["date"], d["time"]) for d in got] == [
        ("ARA TESLİM", "2026-12-07", None),
        ("ARA TESLİM", "2026-12-09", None),
        ("SUNUM", "2026-12-13", "19:00"),
    ]


def _commit(repo, when, i):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    (repo / f"f{i}.txt").write_text(str(i))
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", f"c{i}"], check=True, env=env)


def _repo(tmp_path, dates):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True)
    for i, when in enumerate(dates):
        _commit(repo, when, i)
    return repo


def test_commit_rule_counts_days(tmp_path):
    dates = ["2026-12-06T10:00:00", "2026-12-06T15:00:00", "2026-12-07T10:00:00",
             "2026-12-07T20:00:00", "2026-12-09T09:00:00", "2026-12-09T12:00:00"]
    r = tools().commit_rule_check(_repo(tmp_path, dates), since="2026-12-06")
    assert r == {"commits": 6, "days": 3, "night_commits": 0, "ok": True}


def test_night_commit_flagged(tmp_path):
    dates = ["2026-12-06T10:00:00", "2026-12-06T15:00:00", "2026-12-07T10:00:00",
             "2026-12-07T20:00:00", "2026-12-09T09:00:00", "2026-12-10T03:00:00"]
    r = tools().commit_rule_check(_repo(tmp_path, dates), since="2026-12-06")
    assert r["night_commits"] == 1 and r["ok"] is False


def test_find_task_files_newest_first(tmp_path):
    a = tmp_path / "NEXA_Week_5_Tasks.pdf"
    b = tmp_path / "Week_6_Tasks.txt"
    (tmp_path / "notes.txt").write_text("x")
    a.write_text("a")
    b.write_text("b")
    os.utime(a, (1, 1))
    assert tools().find_task_files(tmp_path) == [b, a]


def test_broken_pdf_reported(tmp_path):
    (tmp_path / "Week_9_Tasks.pdf").write_bytes(b"%PDF-1.4 bozuk \x00\x01")
    out = tools().gather("ne kaldı", {"week_dir": str(tmp_path), "year": 2026})
    assert any("okunamadı" in v for v in out.values())


def test_example_week_file_gives_deadlines():
    out = tools().gather("ne kaldı", {"week_dir": str(ROOT / "examples" / "week"), "year": 2026})
    assert "2026-12-18" in out["tarihler"]


def _pin_now(monkeypatch):
    # git "şimdi"yi 06 Ara 15:00 yerel saate sabitler; tarih-only --since bu saati kullanır
    from datetime import datetime
    ts = int(datetime(2026, 12, 6, 15, 0, 0).timestamp())
    monkeypatch.setenv("GIT_TEST_DATE_NOW", str(ts))


def test_since_date_only_boundary_is_midnight(tmp_path, monkeypatch):
    _pin_now(monkeypatch)
    dates = ["2026-12-05T23:59:59", "2026-12-06T00:00:00"]
    r = tools().commit_rule_check(_repo(tmp_path, dates), since="2026-12-06")
    assert r["commits"] == 1


def test_since_with_surrounding_whitespace(tmp_path, monkeypatch):
    _pin_now(monkeypatch)
    dates = ["2026-12-05T23:59:59", "2026-12-06T00:00:00"]
    repo = _repo(tmp_path, dates)
    for s in (" 2026-12-06 ", " 2026-12-06", "2026-12-06 "):
        assert tools().commit_rule_check(repo, since=s)["commits"] == 1, s


def test_find_task_files_picks_highest_week_subfolder(tmp_path):
    # mtime'lar TERS: Hafta-1 en yeni. Hafta numarası atılırsa test kırılır.
    for n in range(1, 11):
        d = tmp_path / f"Hafta-{n}"
        d.mkdir()
        f = d / "week tasks.txt"
        f.write_text("x")
        t = 3_000_000 - n * 1000
        os.utime(f, (t, t))
    got = tools().find_task_files(tmp_path)
    assert got[0].parent.name == "Hafta-10"
    assert got[-1].parent.name == "Hafta-1"


@pytest.mark.parametrize("yol,beklenen", [
    ("Arsiv-2025/week tasks.txt", -1),
    ("Hafta-1_11.12/week tasks.txt", 1),
    ("eski/Week_Tasks_2025.pdf", -1),
    ("Hafta-10/x.txt", 10), ("Hafta 10/x.txt", 10), ("hafta_10/x.txt", 10),
    ("Week-10/x.txt", 10), ("Week10/x.txt", 10), ("HAFTA-7/x.txt", 7),
    ("x/week_3.txt", 3),
    ("Hafta-10/week tasks.txt", 10), ("Hafta - 10/week tasks.txt", 10),
    ("archive/week_20251209_tasks.txt", -1), ("Arsiv/Week_2025_tasks.pdf", -1),
    ("Hafta-11.12/week tasks.txt", -1),
    ("Week-12-09_tasks.txt", -1), ("archive/week_09-12-2025_tasks.pdf", -1),
    ("Hafta-2/Week-10_tasks.txt", 10), ("Hafta-12/Week-2_tasks.txt", 12),
])
def test_week_number_yalniz_gercek_hafta_bicimi(yol, beklenen):
    assert tools()._week_number(Path(yol)) == beklenen


def test_find_task_files_subfolder_without_number_uses_mtime(tmp_path):
    for name, t in (("eski", 1_000_000), ("yeni", 2_000_000)):
        d = tmp_path / name
        d.mkdir()
        f = d / "week tasks.txt"
        f.write_text("x")
        os.utime(f, (t, t))
    assert tools().find_task_files(tmp_path)[0].parent.name == "yeni"


def test_find_task_files_root_and_subfolders_merged_by_week_number(tmp_path):
    (tmp_path / "Week-2_tasks.txt").write_text("x")
    d = tmp_path / "Hafta-10"
    d.mkdir()
    (d / "week tasks.txt").write_text("x")
    got = tools().find_task_files(tmp_path)
    assert got[0].parent.name == "Hafta-10"
    assert len(got) == 2


def test_find_task_files_root_unnumbered_and_subfolder_mtime(tmp_path):
    r = tmp_path / "week tasks.txt"
    r.write_text("x")
    os.utime(r, (1_000_000, 1_000_000))
    d = tmp_path / "yeni"
    d.mkdir()
    f = d / "week tasks.txt"
    f.write_text("x")
    os.utime(f, (2_000_000, 2_000_000))
    assert tools().find_task_files(tmp_path) == [f, r]


def test_find_task_files_does_not_go_deeper(tmp_path):
    d = tmp_path / "Hafta-1" / "alt"
    d.mkdir(parents=True)
    (d / "week tasks.txt").write_text("x")
    assert tools().find_task_files(tmp_path) == []


def test_find_task_files_root_matches_sorted_by_week_number(tmp_path):
    for name, t in (("Week-1_tasks.txt", 3_000_000), ("Week-10_tasks.txt", 1_000_000)):
        f = tmp_path / name
        f.write_text("x")
        os.utime(f, (t, t))
    assert tools().find_task_files(tmp_path)[0].name == "Week-10_tasks.txt"


def test_find_task_files_root_without_number_uses_mtime(tmp_path):
    for name, t in (("a_week_tasks.txt", 1_000_000), ("b_week_tasks.txt", 2_000_000)):
        f = tmp_path / name
        f.write_text("x")
        os.utime(f, (t, t))
    assert tools().find_task_files(tmp_path)[0].name == "b_week_tasks.txt"
