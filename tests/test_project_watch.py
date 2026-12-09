import subprocess
from pathlib import Path

from office.agent_runner import load_tools
from office.config import load_agents

AGENTS = Path(__file__).resolve().parent.parent / "agents"


def tools():
    return load_tools(load_agents(AGENTS)["project-watch"])


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/opt/homebrew/bin"})


def make_repo(tmp_path, name):
    repo = tmp_path / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("x")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "first commit")
    return repo


def test_agent_yaml_matches_plan():
    spec = load_agents(AGENTS)["project-watch"]
    assert spec.model == "groq/openai/gpt-oss-120b" and spec.needs_approval == [] and not spec.sensitive


def test_uncommitted_counted(tmp_path):
    repo = make_repo(tmp_path, "r")
    (repo / "a.txt").write_text("1")
    (repo / "sub").mkdir()
    (repo / "sub" / "b.txt").write_text("2")
    info = tools().scan_repo(repo)
    assert info["uncommitted"] == 2 and info["branch"] == "main"
    assert "first commit" in info["last_commit"] and info["ahead"] is None


def test_handoff_note_read(tmp_path):
    repo = make_repo(tmp_path, "r")
    (repo / "DEVIR.md").write_text("\n".join(f"satır {i}" for i in range(30)))
    note = tools().scan_repo(repo)["handoff_note"]
    assert note.startswith("satır 0") and "satır 19" in note and "satır 20" not in note


def test_missing_repo_reported(tmp_path):
    good = make_repo(tmp_path, "good")
    missing = tmp_path / "yok-boyle-repo"
    plain = tmp_path / "plain"
    plain.mkdir()
    out = tools().gather("durum", {"repos": [str(missing), str(plain), str(good)], "use_gh": False})
    text = "\n".join(out.values())
    assert f"okunamadı: {missing} yok" in text
    assert f"okunamadı: {plain} git deposu değil" in text
    assert "good" in text and "first commit" in text


def test_repos_from_env(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, "envrepo")
    monkeypatch.setenv("OFFICE_REPOS", f"{repo}, ")
    monkeypatch.chdir(tmp_path)
    assert tools().repo_paths({}) == [repo]


def test_one_repo_scan_error_does_not_drop_others(tmp_path, monkeypatch):
    bad = make_repo(tmp_path, "bad")
    good = make_repo(tmp_path, "good")
    t = tools()
    real = t.scan_repo

    def flaky(path):
        if Path(path).name == "bad":
            raise PermissionError("izin yok")
        return real(path)

    monkeypatch.setattr(t, "scan_repo", flaky)
    out = t.gather("durum", {"repos": [str(bad), str(good)], "use_gh": False})
    assert "okunamadı" in out["repo:bad"] and "izin yok" in out["repo:bad"]
    assert "first commit" in out["repo:good"]
