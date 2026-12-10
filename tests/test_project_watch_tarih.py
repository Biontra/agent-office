"""project-watch: son commit Türkçe "N gün önce", prompt kuralları."""
import subprocess
import time
from pathlib import Path

from tests.test_project_watch import AGENTS, tools


def _repo_with_commit_days_ago(tmp_path, days):
    repo = tmp_path / "r"
    repo.mkdir()
    stamp = f"@{int(time.time()) - days * 86400 - 3600} +0000"
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp,
           "PATH": "/usr/bin:/bin:/opt/homebrew/bin"}
    for args in (["init", "-q", "-b", "main"], None, ["add", "."], ["commit", "-q", "-m", "ilk commit"]):
        if args is None:
            (repo / "a.txt").write_text("x")
            continue
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)
    return repo


def test_son_commit_turkce_gun_once(tmp_path):
    info = tools().scan_repo(_repo_with_commit_days_ago(tmp_path, 3))
    assert info["last_commit"].endswith("ilk commit (3 gün önce)"), info["last_commit"]
    assert "ago" not in info["last_commit"]


def test_bugunku_commit(tmp_path):
    info = tools().scan_repo(_repo_with_commit_days_ago(tmp_path, 0))
    assert info["last_commit"].endswith("(bugün, 0 gün önce)"), info["last_commit"]


def test_gun_once_hesabi():
    t = tools()
    now = 1_800_000_000
    assert t.days_ago(now - 3 * 86400 - 5, now) == "3 gün önce"
    assert t.days_ago(now - 10, now) == "bugün, 0 gün önce"


def test_prompt_son_commit_pr_ve_salt_okunur():
    p = (AGENTS / "project-watch" / "prompt.md").read_text()
    assert "son commit: N gün önce" in p
    assert "PR bilgisi yok" in p
    assert "salt okunurum" in p and "değiştirmedim" in p
