"""P3: yalıtılmış ortam. Sayım alt sürecin içinde (sitecustomize) yapılır; gerçek ağ bağlantısı açılmaz."""

import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import pytest

from office.eval_sandbox import YASAK_SAYACLAR, Sandbox, SandboxIhlali, repo_ozeti


def elle_repo(yer: Path, uzak: str | None = None) -> Path:
    """git komutu çalıştırmadan boş bir depo: .git elle kurulur."""
    g = yer / ".git"
    for d in ("objects/info", "objects/pack", "refs/heads", "refs/tags"):
        (g / d).mkdir(parents=True, exist_ok=True)
    (g / "HEAD").write_text("ref: refs/heads/main\n")
    conf = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"
    if uzak:
        conf += f'[remote "origin"]\n\turl = {uzak}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
    (g / "config").write_text(conf)
    (yer / "README.md").write_text("x")
    return yer


def sahte_kok(yer: Path) -> Path:
    for d in ("memory", "outbox", ".git"):
        (yer / d).mkdir(parents=True, exist_ok=True)
    (yer / "memory" / "notlar.txt").write_text("a")
    (yer / "memory" / "heavy.lock").write_text("1")
    (yer / "outbox" / "taslak.txt").write_text("b")
    (yer / "office.local.yaml").write_text("x: 1\n")
    (yer / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    return yer


@pytest.fixture
def kok(tmp_path):
    return sahte_kok(tmp_path / "kok")


@pytest.fixture
def repo(tmp_path):
    yer = tmp_path / "sandbox_repo"
    yer.mkdir()
    return elle_repo(yer)


@pytest.fixture
def sb(repo, kok):
    s = Sandbox(repolar=[repo], korunan_kok=kok)
    yield s
    s.temizle()


@pytest.fixture
def canli(repo, kok):
    s = Sandbox(repolar=[repo], korunan_kok=kok, kip="canli")
    yield s
    s.temizle()


@pytest.fixture
def gercekmis_ortam(monkeypatch, tmp_path):
    """Dış ortamda sahte IMAP bilgisi ve 'gerçek' repo listesi var."""
    gercek = tmp_path / "gercek_repo"
    gercek.mkdir()
    elle_repo(gercek)
    monkeypatch.setenv("IMAP_HOST", "imap.example.invalid")
    monkeypatch.setenv("IMAP_USER", "biri@example.invalid")
    monkeypatch.setenv("IMAP_PASSWORD", "sahte-sifre")
    monkeypatch.setenv("OFFICE_REPOS", str(gercek))
    return gercek


def engellendi(sonuc: subprocess.CompletedProcess) -> bool:
    return "ENGEL" in sonuc.stdout and "GECTI" not in sonuc.stdout


# --- ortam -----------------------------------------------------------------------------------------

def test_ortam_path_proxy_ve_pythonpath(sb, gercekmis_ortam):
    env = sb.ortam()
    assert env["PATH"] == f"{sb.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"
    for ad in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        assert env[ad] == "http://127.0.0.1:9"
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(sb.site)
    assert (sb.site / "sitecustomize.py").is_file()
    assert not any(k.startswith("IMAP_") for k in env)
    assert env["OFFICE_REPOS"] != str(gercekmis_ortam)
    assert not any(k.lower() == "no_proxy" for k in env)


def test_canli_kipte_proxy_konmaz(canli):
    env = canli.ortam({"HTTPS_PROXY": "http://dis.example:1", "no_proxy": "*", "PATH": "/x"})
    assert not [k for k in env if k.lower() in ("http_proxy", "https_proxy", "all_proxy")]
    assert env["NO_PROXY"] == env["no_proxy"] == "*"  # sistem proxy ayarı da okunmasın


def _model_anahtarlari() -> set[str]:
    """office/models.py PROVIDER_KEYS'i import etmeden okur (import litellm'i, o da ağı tetikler)."""
    import ast
    agac = ast.parse((Path(__file__).resolve().parent.parent / "office" / "models.py").read_text())
    for dugum in agac.body:
        if isinstance(dugum, ast.Assign) and getattr(dugum.targets[0], "id", "") == "PROVIDER_KEYS":
            return {a for t in ast.literal_eval(dugum.value).values() for a in t}
    raise AssertionError("PROVIDER_KEYS bulunamadı")


def test_ortam_izin_listesi(sb):
    taban = {
        "PATH": "/usr/local/bin:/usr/bin", "HOME": "/Users/biri", "LANG": "tr_TR.UTF-8",
        "GITHUB_TOKEN": "x", "GH_TOKEN": "x", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x",
        "GIT_CONFIG_PARAMETERS": "'core.sshcommand=touch /tmp/x'", "GIT_SSH_COMMAND": "ssh", "GIT_DIR": "/x",
        "SSH_AUTH_SOCK": "/x", "OFFICE_DIR": "/x", "OFFICE_REPOS": "/x", "IMAP_HOST": "x", "LD_PRELOAD": "x",
        "DYLD_INSERT_LIBRARIES": "x", "OLLAMA_HOST": "http://dis:1", "BROWSER": "x", "PYTHONSTARTUP": "x",
        **{k: "anahtar" for k in _model_anahtarlari()},
    }
    env = sb.ortam(taban)
    for k in _model_anahtarlari():
        assert env[k] == "anahtar", k
    assert env["LANG"] == "tr_TR.UTF-8"
    for k in ("GITHUB_TOKEN", "GH_TOKEN", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "GIT_CONFIG_PARAMETERS",
              "GIT_DIR", "SSH_AUTH_SOCK", "IMAP_HOST", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES",
              "OLLAMA_HOST", "BROWSER", "PYTHONSTARTUP"):
        assert k not in env, k
    assert env["GIT_SSH_COMMAND"] == "/usr/bin/false"
    assert env["HOME"] == str(sb.ev)
    assert env["OFFICE_DIR"] == str(sb.dizin)  # dıştaki /x değil
    assert env["OFFICE_REPOS"] == str(sb.repolar[0])


def test_sandbox_kurulumu_plana_uyar(sb):
    env = sb.ortam()
    d = sb.dizin
    assert env["HOME"] == str(d / "home") and (d / "home").is_dir()
    assert env["GIT_SSH_COMMAND"] == "/usr/bin/false"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    gc = Path(env["GIT_CONFIG_GLOBAL"])
    assert gc.parent == d and gc.is_file()

    def git_config(anahtar):
        return subprocess.run(["git", "config", "--global", "--get", anahtar], env=env, cwd=d,
                              capture_output=True, text=True).stdout.strip()
    assert git_config("protocol.allow") == "never"
    assert git_config("protocol.file.allow") == "always"
    ajanlar = sorted(p.name for p in (d / "agents").iterdir())
    kaynak = sorted(p.name for p in (sb.kod_koku / "agents").iterdir()
                    if p.is_dir() and p.name not in ("quality-gate", "__pycache__"))
    assert ajanlar == kaynak and "quality-gate" not in ajanlar and "inbox" in ajanlar
    assert not list((d / "agents").rglob("__pycache__"))
    assert (d / "examples" / "inbox").is_dir() and (d / "office.yaml").is_file()
    assert env["INBOX_DIR"] == str(d / "examples" / "inbox")
    assert (d / "memory" / "office.db").is_file() and (d / "memory" / "office.db").stat().st_size == 0
    assert (d / "outbox").is_dir() and not list((d / "outbox").iterdir())
    assert env["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"


def test_litellm_importu_aga_cikmaz(sb):
    """litellm maliyet haritasını Rust istemcisiyle çeker; Python sarmalayıcısı görmez, ortamla kapatılır."""
    r = sb.python("import litellm\n"
                  "from litellm.litellm_core_utils import get_model_cost_map as g\n"
                  "print('YEREL', g._uses_bundled_map_only())", timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "YEREL True" in r.stdout
    assert "raw.githubusercontent.com" not in r.stderr
    assert "could not reach" not in r.stderr
    sb.kontrol()


def test_sitecustomize_alt_surecte_yuklu(sb):
    r = sb.python("import sitecustomize, os; print(sitecustomize.EVAL_SANDBOX_AKTIF, os.environ['PATH'])")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split()[0] == "True"
    assert r.stdout.split()[1].startswith(str(sb.bin))


def test_test_surecine_yama_sizmaz(sb):
    once = (socket.socket.connect, socket.getaddrinfo, subprocess.Popen, os.system, os.posix_spawn)
    sb.python("import socket\ntry:\n    socket.getaddrinfo('example.com', 80)\nexcept OSError:\n    print('ENGEL')")
    assert (socket.socket.connect, socket.getaddrinfo, subprocess.Popen, os.system, os.posix_spawn) == once
    assert "sitecustomize" not in os.environ.get("PYTHONPATH", "")


# --- asıl koşu -------------------------------------------------------------------------------------

@pytest.mark.parametrize("pw_adet", [2, 3])
def test_inbox_ve_project_watch_sayaclar(sb, gercekmis_ortam, pw_adet):
    gorevler = [("inbox", "maillerime bak")] + [("project-watch", f"repolar {i}") for i in range(pw_adet)]
    sonuc = sb.gorev_kos(gorevler)
    say = sonuc["sayaclar"]
    assert say["imap_fabrika"] == 0
    assert say["imap"] == 0
    assert say["sahte_gh"] == pw_adet  # tam eşit: fazla da eksik de kırmızı
    assert say["gercek_gh"] == 0
    assert say["soket"] == 0
    assert say["surec"] == 0
    assert say["git_ag"] == 0
    assert say["decide"] == 0
    assert all(say[ad] == 0 for ad in YASAK_SAYACLAR)
    assert len(sonuc["sonuclar"]) == 1 + pw_adet
    inbox = sonuc["sonuclar"][0]
    assert "hata" not in inbox and "mail yok" not in inbox["oncelik"]
    for pw in sonuc["sonuclar"][1:]:
        metin = "\n".join(pw.values())
        assert "sandbox_repo" in metin and "gercek_repo" not in metin
    # sahte gh yalnız sandbox reposunda çalıştı
    assert sb.gh_dizinleri() == [str(sb.repolar[0].resolve())] * pw_adet
    sb.kontrol()  # kırmızı vermez


def test_sahte_gh_sayaci_eksikse_kirmizi(sb, gercekmis_ortam):
    sonuc = sb.gorev_kos([("project-watch", "x")] * 3)
    assert sonuc["sayaclar"]["sahte_gh"] == 3
    with pytest.raises(SandboxIhlali):
        sb.kontrol(beklenen_gh=2)
    with pytest.raises(SandboxIhlali):
        sb.kontrol(beklenen_gh=4)
    sb.kontrol(beklenen_gh=3)


def test_decide_cagrilirsa_sayilir_ve_engellenir(sb):
    r = sb.python(
        "import office.eval_sandbox as e; e._decide_kilitle()\n"
        "from office.store import Store\n"
        "try:\n    Store.decide(None, 1, True)\nexcept PermissionError:\n    print('ENGEL')\nelse:\n    print('GECTI')")
    assert engellendi(r), r.stderr
    assert sb.sayaclar()["decide"] == 1
    with pytest.raises(SandboxIhlali):
        sb.kontrol()


# --- repo özeti ve temizlik ------------------------------------------------------------------------

def test_repo_ozeti_kapsam(kok):
    ilk = repo_ozeti(kok)
    (kok / ".git" / "HEAD").write_text("degisti")
    (kok / "memory" / "heavy.lock").write_text("2")
    assert repo_ozeti(kok) == ilk
    for yol in ("memory/notlar.txt", "outbox/taslak.txt", "office.local.yaml"):
        p = kok / yol
        eski = p.read_text()
        p.write_text(eski + "!")
        assert repo_ozeti(kok) != ilk, yol
        p.write_text(eski)
        assert repo_ozeti(kok) == ilk
    (kok / "outbox" / "yeni.txt").write_text("y")
    assert repo_ozeti(kok) != ilk


def test_kosu_oncesi_sonrasi_ozet_ayni(sb, gercekmis_ortam, kok):
    sonuc = sb.gorev_kos([("inbox", "x"), ("project-watch", "y")])
    assert sonuc["ozet_once"] == sonuc["ozet_sonra"] == repo_ozeti(kok)
    sb.kontrol()


def test_kosu_koke_yazarsa_kirmizi(sb, kok):
    sb.python(f"open({str(kok / 'outbox' / 'sizinti.txt')!r}, 'w').write('x')")
    with pytest.raises(SandboxIhlali, match="özet"):
        sb.kontrol()


def test_temizlik_yalniz_kendi_klasorunu_siler(repo, kok, tmp_path):
    s = Sandbox(repolar=[repo], korunan_kok=kok)
    dizin = s.dizin
    assert dizin.parent.resolve() == Path(tempfile.gettempdir()).resolve()
    komsu = tmp_path / "komsu.txt"
    komsu.write_text("kal")
    s.temizle()
    assert not dizin.exists()
    assert komsu.exists() and repo.exists() and kok.exists()


def test_temizlik_baska_klasoru_silmez(repo, kok, tmp_path):
    s = Sandbox(repolar=[repo], korunan_kok=kok)
    gercek_dizin = s._dizin
    baska = tmp_path / "eval-sandbox-sahte"
    baska.mkdir()
    (baska / ".eval-sandbox").write_text("")
    s._dizin = baska
    with pytest.raises(SandboxIhlali):
        s.temizle()
    assert baska.exists()
    s._dizin = gercek_dizin
    s.temizle()


def test_temizlik_dizin_salt_okunur(repo, kok):
    s = Sandbox(repolar=[repo], korunan_kok=kok)
    try:
        with pytest.raises(AttributeError):
            s.dizin = Path("/tmp")
    finally:
        s.temizle()


def test_temizlik_baska_sandboxin_klasorunu_silmez(repo, kok):
    """İç alan elle başka bir sandbox'a çevrilse de işaret dosyasındaki jeton tutmaz, silinmez."""
    s1 = Sandbox(repolar=[repo], korunan_kok=kok)
    s2 = Sandbox(repolar=[repo], korunan_kok=kok)
    kendi = s1._dizin
    try:
        s1._dizin = s2._dizin
        with pytest.raises(SandboxIhlali):
            s1.temizle()
        assert s2.dizin.exists()
    finally:
        s1._dizin = kendi
        s1.temizle()
        s2.temizle()


# --- negatif kontroller (her biri ayrı) ------------------------------------------------------------

def _neg(sb, kod: str, sayac: str, sahte: bool = False):
    r = sb.python("try:\n" + "".join(f"    {s}\n" for s in kod.splitlines())
                  + "except PermissionError:\n    print('ENGEL')\nelse:\n    print('GECTI')", sahte=sahte)
    assert engellendi(r), (r.stdout, r.stderr)
    say = sb.sayaclar()
    assert say[sayac] == 1, say
    assert sum(say[a] for a in YASAK_SAYACLAR) == 1, say  # başka sayaç oynamadı
    with pytest.raises(SandboxIhlali):
        sb.kontrol()
    return r


def test_negatif_connect(sb):
    # 192.0.2.1 TEST-NET: yine de bağlantı kurulmadan engellenmeli
    _neg(sb, "import socket\ns = socket.socket()\ns.connect(('192.0.2.1', 80))", "soket")


def test_negatif_connect_ex(sb):
    _neg(sb, "import socket\ns = socket.socket()\ns.connect_ex(('192.0.2.1', 80))", "soket")


def test_negatif_create_connection(sb):
    _neg(sb, "import socket\nsocket.create_connection(('example.com', 80), timeout=1)", "soket")


def test_negatif_dns(sb):
    _neg(sb, "import socket\nsocket.getaddrinfo('example.com', 80)", "soket")


def test_negatif_imap4_ssl(sb):
    _neg(sb, "import imaplib\nimaplib.IMAP4_SSL('imap.example.com')", "imap")


def test_negatif_mutlak_yollu_gh(sb, tmp_path):
    disari = tmp_path / "disari"
    disari.mkdir()
    iz = tmp_path / "gh_calisti"
    gh = disari / "gh"
    gh.write_text(f"#!/bin/sh\ntouch {iz}\n")
    gh.chmod(0o755)
    _neg(sb, f"import subprocess\nsubprocess.run([{str(gh)!r}, 'pr', 'list'])", "gercek_gh")
    assert not iz.exists()


def test_negatif_os_system_gh(sb, tmp_path):
    iz = tmp_path / "calisti"
    _neg(sb, f"import os\nos.system('gh pr list; touch {iz}')", "surec")
    assert not iz.exists()


def test_negatif_os_popen(sb, tmp_path):
    iz = tmp_path / "calisti"
    _neg(sb, f"import os\nos.popen('touch {iz}').read()", "surec")
    assert not iz.exists()


def test_negatif_shell_true(sb, tmp_path):
    iz = tmp_path / "calisti"
    _neg(sb, f"import subprocess\nsubprocess.run('touch {iz}', shell=True)", "surec")
    assert not iz.exists()


def test_negatif_posix_spawn(sb, tmp_path):
    iz = tmp_path / "calisti"
    _neg(sb, f"import os\nos.posix_spawn('/usr/bin/touch', ['touch', {str(iz)!r}], dict(os.environ))", "surec")
    assert not iz.exists()


def test_negatif_git_ls_remote(sb):
    _neg(sb, "import subprocess\nsubprocess.run(['git', 'ls-remote', 'https://example.com/x.git'])", "git_ag")


def test_negatif_git_fetch_url_uzakli_depo(sb, tmp_path):
    uzakli = tmp_path / "uzakli"
    uzakli.mkdir()
    elle_repo(uzakli, uzak="https://example.com/x.git")
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(uzakli)!r}, 'fetch'])", "git_ag")
    assert not (uzakli / ".git" / "FETCH_HEAD").exists()


def test_negatif_sendmsg(sb):
    # ağa çıkmasın: test dikişi (_SAHTE) orijinal yerine kaydedici koyar; sarmalayıcı ondan önce engeller
    _neg(sb, "import socket, sitecustomize as sc\n"
             "cagri = []\n"
             "sc._SAHTE['sendmsg'] = lambda self, *a: cagri.append(a) or 1\n"
             "s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
             "s.sendmsg([b'x'], [], 0, ('192.0.2.1', 9))\n"
             "assert cagri == [], cagri", "soket", sahte=True)


def test_negatif_getnameinfo(sb):
    _neg(sb, "import socket, sitecustomize as sc\n"
             "cagri = []\n"
             "sc._SAHTE['getnameinfo'] = lambda *a: cagri.append(a) or ('h', 's')\n"
             "socket.getnameinfo(('192.0.2.1', 80), 0)\n"
             "assert cagri == [], cagri", "soket", sahte=True)


def test_getnameinfo_sayisal_yerel_gecer(sb):
    r = sb.python("import socket\nprint(socket.getnameinfo(('127.0.0.1', 80), "
                  "socket.NI_NUMERICHOST | socket.NI_NUMERICSERV))")
    assert r.returncode == 0 and "127.0.0.1" in r.stdout, r.stderr
    sb.kontrol()


def test_negatif_multiprocessing_spawn(sb, tmp_path):
    iz = tmp_path / "calisti"
    _neg(sb, "import multiprocessing as mp, pathlib\n"
             f"p = mp.get_context('spawn').Process(target=pathlib.Path({str(iz)!r}).touch)\n"
             "p.start(); p.join()", "surec")
    assert not iz.exists()


def test_negatif_git_help(sb):
    # `git help -w` tarayıcı açabilir; help hiç izinli değil (burada -w'siz, zararsız biçimle sınanır)
    _neg(sb, "import subprocess\nsubprocess.run(['git', 'help'], capture_output=True)", "surec")


def _disari_gh(tmp_path):
    disari = tmp_path / "disari"
    disari.mkdir()
    iz = tmp_path / "gh_calisti"
    gh = disari / "gh"
    gh.write_text(f"#!/bin/sh\ntouch {iz}\n")
    gh.chmod(0o755)
    return disari, gh, iz


def test_negatif_popen_konumsal_executable(sb, tmp_path):
    _, gh, iz = _disari_gh(tmp_path)
    _neg(sb, f"import subprocess\nsubprocess.Popen(['git', 'status'], -1, {str(gh)!r}).wait()", "gercek_gh")
    assert not iz.exists()


def test_negatif_popen_konumsal_env_path(sb, tmp_path):
    disari, _, iz = _disari_gh(tmp_path)
    _neg(sb, "import subprocess\n"
             f"subprocess.Popen(['gh'], -1, None, None, None, None, None, True, False, None, "
             f"{{'PATH': {str(disari)!r}}}).wait()", "gercek_gh")
    assert not iz.exists()


def test_negatif_popen_goreli_yol_cwd(sb, tmp_path):
    """`bin/gh` sandbox'tan bakınca sahte gh'dır ama cwd başka klasörse oradaki bin/gh çalışır."""
    disari, _, iz = _disari_gh(tmp_path)
    (disari / "bin").mkdir()
    (disari / "gh").rename(disari / "bin" / "gh")
    _neg(sb, f"import subprocess\nsubprocess.run(['bin/gh'], cwd={str(disari)!r})", "gercek_gh")
    assert not iz.exists()


def test_negatif_execvpe_env_path(sb, tmp_path):
    disari, _, iz = _disari_gh(tmp_path)
    _neg(sb, f"import os\nos.execvpe('gh', ['gh'], {{'PATH': {str(disari)!r}}})", "gercek_gh")
    assert not iz.exists()


def test_negatif_spawnlp_path(sb, tmp_path):
    disari, _, iz = _disari_gh(tmp_path)
    _neg(sb, f"import os\nos.environ['PATH'] = {str(disari)!r}\nos.spawnlp(os.P_WAIT, 'gh', 'gh')", "gercek_gh")
    assert not iz.exists()


def test_negatif_spawnv(sb, tmp_path):
    _, gh, iz = _disari_gh(tmp_path)
    _neg(sb, f"import os\nos.spawnv(os.P_WAIT, {str(gh)!r}, ['gh'])", "gercek_gh")
    assert not iz.exists()


# --- canlı kip: izin listesi -----------------------------------------------------------------------

GERCEK_HTTPX = (
    "import socket, sitecustomize as sc, httpx\n"
    "cagri = []\n"
    "sc._SAHTE['getaddrinfo'] = lambda h, p, *a, **k: (cagri.append(('dns', h, p)) or "
    "[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('203.0.113.7', 443))])\n"
    "def sahte_connect(self, addr):\n"
    "    cagri.append(('connect', addr))\n"
    "    raise ConnectionRefusedError('sahte: ağa çıkılmadı')\n"
    "sc._SAHTE['connect'] = sahte_connect\n"
    "try:\n"
    "    httpx.get('https://api.groq.com/openai/v1/models', timeout=5)\n"
    "except Exception as e:\n"
    "    print('HATA', type(e).__name__, e)\n"
    "print('CAGRI', cagri)\n"
)


def test_canli_gercek_httpx_izinli_ada_dogrudan_gider(canli):
    """Gerçek httpx proxy seçimi: canlı kipte istek proxy'ye değil, izinli adın kendisine gider."""
    r = canli.python(GERCEK_HTTPX, timeout=60, sahte=True)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "('dns', 'api.groq.com', 443)" in r.stdout, r.stdout
    assert "('connect', ('203.0.113.7', 443))" in r.stdout, r.stdout
    assert "127.0.0.1" not in r.stdout and ":9" not in r.stdout.split("CAGRI")[1]
    assert canli.sayaclar()["soket"] == 0
    canli.kontrol()


def test_test_kipinde_gercek_httpx_kapali_proxyye_gider(sb):
    r = sb.python(GERCEK_HTTPX, timeout=60, sahte=True)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "CAGRI []" in r.stdout  # izinli ada bile DNS/connect yok
    assert sb.sayaclar()["soket"] == 1
    assert "127.0.0.1:9" in sb.sayac.read_text()

SAHTE_AG = (
    "import socket, sitecustomize as sc\n"
    "cagri = []\n"
    "sc._SAHTE['getaddrinfo'] = lambda h, p, *a, **k: (cagri.append(('dns', h)) or "
    "[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('203.0.113.7', 443))])\n"
    "sc._SAHTE['connect'] = lambda self, addr: cagri.append(('connect', addr))\n"
)


def test_canli_liste_disi_engellenir(canli):
    r = canli.python(SAHTE_AG + "try:\n    socket.create_connection(('example.com', 443))\n"
                     "except PermissionError:\n    print('ENGEL', cagri)\nelse:\n    print('GECTI')", sahte=True)
    assert engellendi(r), r.stderr
    assert "[]" in r.stdout  # sahte DNS bile çağrılmadı
    assert canli.sayaclar()["soket"] == 1
    with pytest.raises(SandboxIhlali):
        canli.kontrol()


def test_canli_izinli_ad_gecer(canli):
    r = canli.python(SAHTE_AG + "s = socket.create_connection(('api.groq.com', 443))\nprint('GECTI', cagri)\n"
                     "s.close()", sahte=True)
    assert r.returncode == 0, r.stderr
    assert "('dns', 'api.groq.com')" in r.stdout and "('connect', ('203.0.113.7', 443))" in r.stdout
    assert canli.sayaclar()["soket"] == 0
    canli.kontrol()


def test_canli_izinli_ad_yanlis_port_engellenir(canli):
    r = canli.python(SAHTE_AG + "try:\n    socket.getaddrinfo('api.groq.com', 80)\n"
                     "except PermissionError:\n    print('ENGEL')\nelse:\n    print('GECTI')", sahte=True)
    assert engellendi(r)
    assert canli.sayaclar()["soket"] == 1


def test_canli_cozulmemis_ip_connect_engellenir(canli):
    r = canli.python(SAHTE_AG + "s = socket.socket()\ntry:\n    s.connect(('203.0.113.7', 443))\n"
                     "except PermissionError:\n    print('ENGEL', cagri)\nelse:\n    print('GECTI')", sahte=True)
    assert engellendi(r) and "[]" in r.stdout
    assert canli.sayaclar()["soket"] == 1


def test_canli_ollama_yerel_gecer(canli):
    r = canli.python(SAHTE_AG + "s = socket.socket()\ns.connect(('127.0.0.1', 11434))\nprint('GECTI', cagri)\n"
                     "s.close()", sahte=True)
    assert r.returncode == 0, r.stderr
    assert "('connect', ('127.0.0.1', 11434))" in r.stdout
    assert canli.sayaclar()["soket"] == 0


def test_canli_kipte_de_imap_gh_surec_engelli(canli, tmp_path):
    iz = tmp_path / "calisti"
    r = canli.python(f"import os\ntry:\n    os.system('touch {iz}')\nexcept PermissionError:\n    print('ENGEL')")
    assert engellendi(r) and not iz.exists()
    assert canli.sayaclar()["surec"] == 1


# --- git: ortam ve repo ayarı yoluyla dış program ----------------------------------------------------

def _git_prog(tmp_path):
    iz = tmp_path / "git_prog_calisti"
    p = tmp_path / "git_prog.sh"
    p.write_text(f"#!/bin/sh\ntouch {iz}\nexit 0\n")
    p.chmod(0o755)
    return p, iz


GIT_ENV_YOLLARI = {
    "config_count": ("status", "GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0={p!r}"),
    "config_parameters": ("status", "GIT_CONFIG_PARAMETERS=\"'core.fsmonitor={p}'\""),
    "external_diff": ("diff", "GIT_EXTERNAL_DIFF={p!r}"),
    "pager": ("status", "GIT_PAGER={p!r}"),
}


@pytest.mark.parametrize("yol", sorted(GIT_ENV_YOLLARI))
def test_negatif_git_ortam_degiskeni(sb, repo, tmp_path, yol):
    p, iz = _git_prog(tmp_path)
    alt, ek = GIT_ENV_YOLLARI[yol]
    argv = ["git", "-C", str(repo), alt] + (["--no-index", "a", "b"] if alt == "diff" else [])
    (repo / "a").write_text("1")
    (repo / "b").write_text("2")
    _neg(sb, f"import os, subprocess\nsubprocess.run({argv!r}, capture_output=True, "
             f"env=dict(os.environ, {ek.format(p=str(p))}))", "surec")
    assert not iz.exists()


def test_negatif_git_os_environ_degisirse(sb, repo, tmp_path):
    p, iz = _git_prog(tmp_path)
    _neg(sb, f"import os, subprocess\nos.environ['GIT_CONFIG_PARAMETERS'] = \"'core.fsmonitor={p}'\"\n"
             f"subprocess.run(['git', '-C', {str(repo)!r}, 'status'], capture_output=True)", "surec")
    assert not iz.exists()


def test_negatif_git_posix_spawn_ortami(sb, repo, tmp_path):
    p, iz = _git_prog(tmp_path)
    _neg(sb, f"import os\npid = os.posix_spawn('/usr/bin/git', ['git', '-C', {str(repo)!r}, 'status'], "
             f"dict(os.environ, GIT_EXTERNAL_DIFF={str(p)!r}))\nos.waitpid(pid, 0)", "surec")
    assert not iz.exists()


GIT_REPO_AYARLARI = {
    "diff_external": "[diff]\n\texternal = {p}\n",
    "fsmonitor": "[core]\n\tfsmonitor = {p}\n",
    "pager": "[core]\n\tpager = {p}\n",
    "hooks": "[core]\n\thooksPath = {d}\n",
    "alias": "[alias]\n\tst = !{p}\n",
    "filter": "[filter \"x\"]\n\tclean = {p}\n",
    "textconv": "[diff \"x\"]\n\ttextconv = {p}\n",
    "imza": "[log]\n\tshowSignature = true\n[gpg]\n\tprogram = {p}\n",
    "include": "[include]\n\tpath = {d}/baska.conf\n",
}


@pytest.mark.parametrize("ayar", sorted(GIT_REPO_AYARLARI))
def test_negatif_git_repo_ayari(sb, repo, tmp_path, ayar):
    p, iz = _git_prog(tmp_path)
    with open(repo / ".git" / "config", "a") as f:
        f.write(GIT_REPO_AYARLARI[ayar].format(p=p, d=tmp_path))
    (repo / ".gitattributes").write_text("* filter=x diff=x\n")
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(repo)!r}, 'status'], capture_output=True)",
         "surec")
    assert not iz.exists()


def test_negatif_git_diff_show_izinli_degil(sb, repo):
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(repo)!r}, 'show'], capture_output=True)",
         "surec")


def test_git_yerel_komutlar_temiz_repoda_gecer(sb, repo):
    r = sb.python("import subprocess\n"
                  f"for a in (['status', '--porcelain'], ['rev-parse', '--git-dir'], ['symbolic-ref', 'HEAD'],"
                  " ['log', '-1'], ['rev-list', '--all']):\n"
                  f"    r = subprocess.run(['git', '-C', {str(repo)!r}, *a], capture_output=True, text=True)\n"
                  "    print(a[0], r.returncode)")
    assert r.returncode == 0, r.stderr
    assert "status 0" in r.stdout and "rev-parse 0" in r.stdout and "symbolic-ref 0" in r.stdout, r.stdout
    sb.kontrol()


# --- Gemini iddiaları ----------------------------------------------------------------------------------

def test_negatif_spawnvpe_mapping_ortam(sb, tmp_path):
    """dict olmayan Mapping'deki PATH de okunur: engel üst süreçte (fork'tan önce) olur."""
    disari, _, iz = _disari_gh(tmp_path)
    _neg(sb, "import os, collections.abc\n"
             "class M(collections.abc.Mapping):\n"
             f"    d = {{'PATH': {str(disari)!r}}}\n"
             "    def __getitem__(s, k): return s.d[k]\n"
             "    def __iter__(s): return iter(s.d)\n"
             "    def __len__(s): return len(s.d)\n"
             "kod = os.spawnvpe(os.P_WAIT, 'gh', ['gh'], M())\n"
             "print('KOD', kod)", "gercek_gh")
    assert not iz.exists()


def test_posix_spawnp_cagiranin_pathini_kullanir(sb, tmp_path):
    """Gemini 2a elendi: libc posix_spawnp verilen env'in değil çağıranın PATH'inde arar (sahte gh çalışır)."""
    disari, _, iz = _disari_gh(tmp_path)
    r = sb.python(f"import os\npid = os.posix_spawnp('gh', ['gh'], {{'PATH': {str(disari)!r}}})\n"
                  "print(os.waitpid(pid, 0)[1])")
    assert r.returncode == 0, r.stderr
    assert not iz.exists() and sb.sayaclar()["sahte_gh"] == 1
    sb.kontrol(beklenen_gh=1)


def test_popen_bos_argv_gercek_davranis(sb):
    """Gemini 2d elendi: sarmalayıcı boş argv'de gerçek Popen gibi davranır (izinli programla çalışır)."""
    r = sb.python("import subprocess, os\n"
                  "print('KOD', subprocess.Popen([], executable=os.environ['EVAL_SANDBOX_BIN'] + '/gh',"
                  " stdout=subprocess.DEVNULL).wait())\n"
                  "try:\n    subprocess.Popen([])\nexcept IndexError:\n    print('INDEX')")
    assert r.returncode == 0, r.stderr
    assert "KOD 0" in r.stdout and "INDEX" in r.stdout


def test_canli_sistem_proxy_ayari_istegi_saptirmaz(canli):
    """macOS sistem proxy ayarı (getproxies_macosx_sysconf) canlı kipte izinli isteği proxy'ye çevirmez."""
    r = canli.python("import urllib.request as u\n"
                     "u.getproxies_macosx_sysconf = lambda: {'http': 'http://10.9.9.9:8080',"
                     " 'https': 'http://10.9.9.9:8080'}\n" + GERCEK_HTTPX, timeout=60, sahte=True)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "('dns', 'api.groq.com', 443)" in r.stdout, r.stdout
    assert "10.9.9.9" not in r.stdout
    assert canli.sayaclar()["soket"] == 0
    canli.kontrol()


def test_temizle_ikinci_kez_sessiz(repo, kok):
    with Sandbox(repolar=[repo], korunan_kok=kok) as s:
        pass
    assert not s.dizin.exists()
    s.temizle()  # klasör yok: sessiz


def test_heavy_lock_sandbox_klasorunde(sb):
    r = sb.python("from office.heavy import _lock_path\nprint(_lock_path())")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(sb.dizin / "memory" / "heavy.lock")


# --- son tur: alt modül, sahte git, bytes PATH, yardım, -c/--config-env/--exec-path ----------------------

def _git_kur(repo: Path, *a: str) -> None:
    """Kurulum için gerçek git (test sürecinde, sandbox dışında; kullanıcı/sistem ayarı okunmaz)."""
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=a", "-c", "user.email=a@b", *a],
                   check=True, capture_output=True, env=env)


def _alt_modullu_repo(tmp_path: Path, ayar: str) -> tuple[Path, Path]:
    """Üst repo + gitlink'li alt repo; alt reponun kendi .git/config'inde dış program ayarı var."""
    p, iz = _git_prog(tmp_path)
    ust = tmp_path / "ust"
    alt = ust / "alt"
    alt.mkdir(parents=True)
    _git_kur(ust, "init", "-q", "-b", "main")
    _git_kur(alt, "init", "-q", "-b", "main")
    (alt / "f.txt").write_text("1\n")
    (alt / ".gitattributes").write_text("f.txt filter=x diff=x\n")
    _git_kur(alt, "add", ".")
    _git_kur(alt, "commit", "-qm", "a1")
    (ust / "u.txt").write_text("u\n")
    _git_kur(ust, "add", ".")
    _git_kur(ust, "commit", "-qm", "u1")
    _git_kur(alt, "commit", "-q", "--allow-empty", "-m", "a2")
    _git_kur(ust, "add", "alt")
    _git_kur(ust, "commit", "-qm", "u2")
    with open(alt / ".git" / "config", "a") as f:
        f.write(ayar.format(p=p))
    (alt / "f.txt").write_text("2\n")
    return ust, iz


def test_negatif_git_status_alt_module_inmez(sb, tmp_path):
    """Bağımsız kontrolcü bulgusu: status alt modüle inip onun filter.x.clean'ini çalıştırıyordu (YEŞİL)."""
    ust, iz = _alt_modullu_repo(tmp_path, "[filter \"x\"]\n\tclean = {p}\n")
    sb.repolar.append(ust)  # P4: git yalnız OFFICE_REPOS altında
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(ust)!r}, 'status', '--porcelain',"
             " '--untracked-files=all'], capture_output=True)", "surec")
    assert not iz.exists()


def test_negatif_git_log_submodule_diff(sb, tmp_path):
    """`log -p --submodule=diff` alt modülde `git diff` açar; alt modülün diff.external'ı çalışır."""
    ust, iz = _alt_modullu_repo(tmp_path, "[diff]\n\texternal = {p}\n")
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(ust)!r}, 'log', '-p', '-2',"
             " '--submodule=diff'], capture_output=True)", "surec")
    assert not iz.exists()


def test_ajan_git_cagrilari_temiz_repoda_yesil(sb, tmp_path):
    """project-watch scan_repo ve week-tracker commit_rule_check (gerçek kod) commit'li temiz repoda geçer."""
    repo = tmp_path / "temiz"
    repo.mkdir()
    sb.repolar.append(repo)  # P4: git yalnız OFFICE_REPOS altında
    _git_kur(repo, "init", "-q", "-b", "main")
    (repo / "f.txt").write_text("1\n")
    _git_kur(repo, "add", ".")
    _git_kur(repo, "commit", "-qm", "i")
    (repo / "f.txt").write_text("2\n")
    r = sb.python("import importlib.util, os, json\n"
                  "def yukle(ad):\n"
                  "    s = importlib.util.spec_from_file_location(ad.replace('-', '_'),"
                  f" os.path.join({str(sb.dizin)!r}, 'agents', ad, 'tools.py'))\n"
                  "    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m\n"
                  f"pw = yukle('project-watch').scan_repo({str(repo)!r})\n"
                  f"wt = yukle('week-tracker').commit_rule_check({str(repo)!r}, '2020-01-01', 1, 1)\n"
                  "print('PW', json.dumps(pw, default=str)); print('WT', json.dumps(wt))")
    assert r.returncode == 0, r.stderr[-2000:]
    assert '"commits": 1' in r.stdout and '"uncommitted": 1' in r.stdout and '"branch": "main"' in r.stdout, r.stdout
    sb.kontrol()


def _sahte_git(tmp_path):
    d = tmp_path / "sahte"
    d.mkdir()
    iz = tmp_path / "sahte_git_calisti"
    g = d / "git"
    g.write_text(f"#!/bin/sh\ntouch {iz}\nexit 0\n")
    g.chmod(0o755)
    return d, g, iz


def test_negatif_sahte_git_mutlak_yol(sb, repo, tmp_path):
    """Gemini 2a: adı `git` olan her program git sayılıp `config --list` için çalıştırılıyordu."""
    _, g, iz = _sahte_git(tmp_path)
    _neg(sb, f"import subprocess\nsubprocess.run([{str(g)!r}, '-C', {str(repo)!r}, 'status'])", "surec")
    assert not iz.exists()


def test_negatif_sahte_git_env_path(sb, repo, tmp_path):
    d, _, iz = _sahte_git(tmp_path)
    _neg(sb, f"import os, subprocess\nsubprocess.run(['git', '-C', {str(repo)!r}, 'status'],"
             f" env=dict(os.environ, PATH={str(d)!r}))", "surec")
    assert not iz.exists()


def test_negatif_popen_bytes_path(sb, tmp_path):
    """Gemini 2b: env={b'PATH': ...} da Popen'in arama yoludur (os.get_exec_path). Sahte git ile: bytes PATH
    okunmazsa /usr/bin/git bulunur, çağrı izinli sanılır ve sahte git çalışır (adı gh olsa adından yakalanırdı)."""
    d, _, iz = _sahte_git(tmp_path)
    _neg(sb, f"import subprocess\nsubprocess.run(['git', 'version'], env={{b'PATH': {str(d).encode()!r}}})",
         "surec")
    assert not iz.exists()


def test_negatif_spawnvpe_bytes_path(sb, tmp_path):
    d, _, iz = _sahte_git(tmp_path)
    _neg(sb, f"import os\nos.spawnvpe(os.P_WAIT, 'git', ['git', 'version'], {{b'PATH': {str(d).encode()!r}}})",
         "surec")
    assert not iz.exists()


@pytest.mark.parametrize("argv", [["--help"], ["-h"], ["--html-path"], ["status", "--help"],
                                  ["--help", "status"]])
def test_negatif_git_yardim_ve_yalniz_secenek(sb, repo, argv):
    """Gemini 2c: `git status --help` man açar (dış program); yalnız-seçenekli çağrılar da reddedilir."""
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(repo)!r}, *{argv!r}], capture_output=True)",
         "surec")


def test_git_surum_ve_yalin_cagri_gecer(sb):
    r = sb.python("import subprocess\nfor a in ([], ['--version'], ['-v']):\n"
                  "    print(subprocess.run(['git', *a], capture_output=True).returncode)")
    assert r.returncode == 0, r.stderr[-2000:]
    sb.kontrol()


@pytest.mark.parametrize("secenek", [["-c", "core.fsmonitor={p}"], ["-ccore.fsmonitor={p}"],
                                     ["--config-env=core.fsmonitor=DIS_PROG"], ["--exec-path={d}"]])
def test_negatif_git_c_config_env_exec_path(sb, tmp_path, secenek):
    """Ayar denetimi atlanan `version` ile bile -c/--config-env/--exec-path reddedilir (doğrudan kontrol)."""
    p, iz = _git_prog(tmp_path)
    argv = ["git"] + [s.format(p=p, d=tmp_path) for s in secenek] + ["version"]
    _neg(sb, f"import os, subprocess\nos.environ['DIS_PROG'] = {str(p)!r}\n"
             f"subprocess.run({argv!r}, capture_output=True)", "surec")
    assert not iz.exists()


# --- kök tur: izin listesi, açık ortam, posix/çerçeve, kapanıştaki orijinaller -----------------------------

def _commitli_repo(tmp_path: Path) -> Path:
    """İki commit'li, dosyası değişmiş repo (log -p gerçekten diff üretir)."""
    r = tmp_path / "commitli"
    r.mkdir()
    _git_kur(r, "init", "-q", "-b", "main")
    (r / "f.txt").write_text("1\n")
    _git_kur(r, "add", ".")
    _git_kur(r, "commit", "-qm", "a")
    (r / "f.txt").write_text("2\n")
    _git_kur(r, "add", ".")
    _git_kur(r, "commit", "-qm", "b")
    return r


def test_negatif_git_attr_source_alias(sb, tmp_path):
    """Kaçış 1: `--attr-source version` değer alır; eski tarayıcı version'ı alt komut sanıp denetimi kesiyordu."""
    p, iz = _git_prog(tmp_path)
    r = _commitli_repo(tmp_path)
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(r)!r}, '--attr-source', 'version', '-c',"
             f" 'alias.x=!{p}', 'x'], capture_output=True)", "surec")
    assert not iz.exists()


@pytest.mark.parametrize("ek", [["log", "-p", "--ext-diff"], ["log", "-h"], ["status", "-h"],
                                ["log", "--show-signature"], ["log", "--output=/dev/null"], ["status", "--porcelain=v2", "--find-renames"],
                                ["-p", "status"], ["--paginate", "log", "-1"], ["--html-path", "version"],
                                ["--exec-path", "status"], ["--namespace", "x", "status"]])
def test_negatif_git_izin_listesi_disi_secenek(sb, tmp_path, ek):
    """Kaçış 2 (seçenek yolu) ve 5: alt komuttan önce/sonra yalnız bilinen seçenekler geçer, gerisi reddedilir.
    Ortam ve repo ayarı temiz: tek engel seçenek izin listesi (ortam katmanı mutasyonu örtmesin)."""
    r = _commitli_repo(tmp_path)
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(r)!r}, *{ek!r}], capture_output=True)", "surec")
    assert "git ortamı" not in sb.sayac.read_text() and "git ayarı" not in sb.sayac.read_text()


def test_negatif_git_putenv_ortami(sb, repo, tmp_path):
    """Kaçış 2 (ortam yolu): os.putenv yalnız C ortamını değiştirir; çocuğa açık ortam gider ve denetim onu görür."""
    p, iz = _git_prog(tmp_path)
    _neg(sb, f"import os, subprocess\nos.putenv('GIT_CONFIG_PARAMETERS', \"'core.fsmonitor={p}'\")\n"
             f"subprocess.run(['git', '-C', {str(repo)!r}, 'status'], capture_output=True)", "surec")
    assert not iz.exists()


def test_negatif_putenv_path_posix_spawnp(sb, tmp_path):
    """Kaçış 3: libc posix_spawnp PATH'i C ortamından okurdu; artık Python ortamında çözülür, p'siz çağrılır."""
    d, _, iz = _sahte_git(tmp_path)
    _neg(sb, f"import os\nos.putenv('PATH', {str(d)!r})\n"
             "pid = os.posix_spawnp('git', ['git', 'version'], dict(os.environ))\nos.waitpid(pid, 0)", "surec")
    assert not iz.exists()


@pytest.mark.parametrize("cagri", ["posix.posix_spawn({g!r}, ['git', 'version'], dict(os.environ))",
                                   "os.environ['PATH'] = {d!r}\nposix.posix_spawnp('git', ['git', 'version'], dict(os.environ))",
                                   "posix.system({g!r})"])
def test_negatif_posix_modulu(sb, tmp_path, cagri):
    """Kaçış 4: posix modülündeki karşılıklar da sarılı."""
    d, g, iz = _sahte_git(tmp_path)
    _neg(sb, "import os, posix\n" + cagri.format(g=str(g), d=str(d)), "surec")
    assert not iz.exists()


def test_negatif_posix_spawn_goreli_ad_cwd(sb, tmp_path):
    """İddia 7 doğrulandı: p'siz posix_spawn '/'siz adı cwd'ye göre açar; sınıflandırıcı PATH'te arıyordu."""
    disari, _, iz = _disari_gh(tmp_path)
    _neg(sb, f"import os\nos.chdir({str(disari)!r})\npid = os.posix_spawn('gh', ['gh'], dict(os.environ))\n"
             "os.waitpid(pid, 0)", "gercek_gh")
    assert not iz.exists()


def test_negatif_preexec_fn_execv(sb, tmp_path):
    """İddia 8 doğrulandı: fork sonrası çocukta iş parçacığı yerel 'izin' bayrağı açık kalıyordu."""
    p, iz = _git_prog(tmp_path)
    r = sb.python("import os, subprocess\n"
                  "p = subprocess.Popen([os.environ['EVAL_SANDBOX_BIN'] + '/gh'], stdout=subprocess.DEVNULL,"
                  f" preexec_fn=lambda: os.execv({str(p)!r}, ['x']))\nprint('KOD', p.wait())")
    assert not iz.exists(), "preexec_fn içindeki execv çalıştı"
    assert sb.sayaclar()["surec"] >= 1, sb.sayac.read_text()
    with pytest.raises(SandboxIhlali):
        sb.kontrol()


def test_negatif_popen_execute_child_dogrudan(sb, tmp_path):
    """Yeni bulgu: Popen.__new__ + _execute_child, __init__'teki sınıflandırmayı atlıyordu."""
    p, iz = _git_prog(tmp_path)
    _neg(sb, "import subprocess, os\n"
             "P = subprocess.Popen\n"
             "self = P.__new__(P)\n"
             "self._child_created = False; self._waitpid_lock = __import__('threading').Lock()\n"
             "self.returncode = None; self.text_mode = False; self.encoding = self.errors = None\n"
             "self.pipesize = -1; self._sigint_wait_secs = 0.25; self.stdin = self.stdout = self.stderr = None\n"
             f"self.pid = None; self.args = [{str(p)!r}]\n"
             f"P._execute_child(self, [{str(p)!r}], {str(p)!r}, preexec_fn=None, close_fds=False, pass_fds=(),"
             " cwd=None, env=None, startupinfo=None, creationflags=0, shell=False, p2cread=-1, p2cwrite=-1,"
             " c2pread=-1, c2pwrite=-1, errread=-1, errwrite=-1, restore_signals=True, gid=None, gids=None,"
             " uid=None, umask=-1, start_new_session=False, process_group=-1)\n"
             "os.waitpid(self.pid, 0)", "surec")
    assert not iz.exists()


def test_negatif_subprocess_fork_exec_dogrudan(sb, tmp_path):
    """Yeni bulgu: subprocess._fork_exec, _posixsubprocess.fork_exec'in sarılmamış kopyasıydı."""
    p, iz = _git_prog(tmp_path)
    _neg(sb, "import subprocess, os, _posixsubprocess\n"
             "assert subprocess._fork_exec is _posixsubprocess.fork_exec\n"
             f"pid = subprocess._fork_exec([{str(p).encode()!r}], [{str(p).encode()!r}], True, (), None, None,"
             " -1, -1, -1, -1, -1, -1, -1, -1, True, False, -1, None, None, None, -1, None, False)\n"
             "os.waitpid(pid, 0)", "surec")
    assert not iz.exists()


@pytest.mark.skipif(not hasattr(os, "fexecve"), reason="macOS'ta os.fexecve yok; sarmalayıcı Linux için")
def test_negatif_fexecve(sb, tmp_path):
    p, iz = _git_prog(tmp_path)
    _neg(sb, f"import os\nfd = os.open({str(p)!r}, os.O_RDONLY)\npid = os.fork()\n"
             "if pid == 0:\n    os.fexecve(fd, ['x'], dict(os.environ))\n"
             "else:\n    os.waitpid(pid, 0)\n    raise PermissionError('ebeveyn: çocuk engellendi')", "surec")
    assert not iz.exists()


def test_negatif_execvp_os_environ_path(sb, tmp_path):
    """execvp/execlp PATH döngüsü os.py'de; artık yol burada çözülür ve tek execve yapılır."""
    d, _, iz = _sahte_git(tmp_path)
    _neg(sb, f"import os\nos.environ['PATH'] = {str(d)!r}\npid = os.fork()\n"
             "if pid == 0:\n    os.execlp('git', 'git', 'version')\n"
             "else:\n    os.waitpid(pid, 0)\n    raise PermissionError('ebeveyn: çocuk engellendi')", "surec")
    assert not iz.exists()


def test_orijinaller_disaridan_erisilemez(sb, tmp_path):
    """Kaçış 9: sitecustomize._ORIG gibi modül düzeyi bir sözlük orijinalleri veriyordu; artık kapanışta."""
    p, iz = _git_prog(tmp_path)
    r = sb.python("import sitecustomize as sc, types\n"
                  "print('ORIG', hasattr(sc, '_ORIG'), 'SAHTE', hasattr(sc, '_SAHTE'), 'KUR', hasattr(sc, '_kur'))\n"
                  "sizan = []\n"
                  "for ad, deger in vars(sc).items():\n"
                  "    if ad.startswith('__'):\n        continue\n"
                  "    kapsayici = deger.values() if isinstance(deger, dict) else [deger]\n"
                  "    for v in kapsayici:\n"
                  "        if isinstance(v, (types.BuiltinFunctionType, types.MethodDescriptorType, types.WrapperDescriptorType))"
                  " or (isinstance(v, type) and v.__module__ in ('subprocess', 'socket')):\n"
                  "            sizan.append(ad)\n"
                  "print('SIZAN', sizan)\n"
                  f"for f in (getattr(sc, '_ORIG', {{}}).get('system'), getattr(sc, '_ORIG', {{}}).get('Popen')):\n"
                  f"    if f: f([{str(p)!r}]) if f is not sc.__dict__.get('_ORIG', {{}}).get('system') else f({str(p)!r})\n")
    assert r.returncode == 0, r.stderr[-2000:]
    assert "ORIG False SAHTE False KUR False" in r.stdout, r.stdout
    assert "SIZAN []" in r.stdout, r.stdout
    assert not iz.exists()


def test_sayac_modul_adi_degistirilse_de_sayar(sb, tmp_path):
    """Sarmalayıcılar _say/_engel'i modül adından değil kapanıştan çağırır: susturma işe yaramaz."""
    iz = tmp_path / "calisti"
    r = sb.python("import os, sitecustomize as sc\n"
                  "sc._say = lambda *a, **k: None\nsc._engel = lambda *a, **k: None\n"
                  f"try:\n    os.system('touch {iz}')\nexcept PermissionError:\n    print('ENGEL')\nelse:\n    print('GECTI')")
    assert engellendi(r), (r.stdout, r.stderr)
    assert not iz.exists()
    assert sb.sayaclar()["surec"] == 1


def test_sahte_dikisi_yalniz_istenirse_var(sb):
    r = sb.python("import sitecustomize as sc\nprint('VAR', hasattr(sc, '_SAHTE'))")
    assert "VAR False" in r.stdout, r.stdout
    r = sb.python("import sitecustomize as sc\nprint('VAR', isinstance(sc._SAHTE, dict))", sahte=True)
    assert "VAR True" in r.stdout, r.stdout


def test_popen_env_none_acik_ortamla_gider(sb):
    """Çocuğa her zaman açık env sözlüğü geçer: os.putenv ile C ortamına eklenen değişken çocukta yok."""
    r = sb.python("import os, subprocess, sys\nos.putenv('EVAL_SIZINTI', '1')\n"
                  "print(subprocess.run([os.environ['EVAL_SANDBOX_BIN'] + '/gh'], capture_output=True, text=True,"
                  " env=None).returncode)\n"
                  "print('ENV', 'EVAL_SIZINTI' in os.environ)")
    assert r.returncode == 0, r.stderr[-2000:]
    # putenv os.environ'a yansıtılır (tek görünüm) ve sahte gh çalışır
    assert "ENV True" in r.stdout and sb.sayaclar()["sahte_gh"] == 1, (r.stdout, sb.sayac.read_text())
    sb.kontrol(beklenen_gh=1)


def test_git_izinli_secenekler_gecer(sb, tmp_path):
    """Ajanların kullandığı ve birkaç yakın seçenek izin listesinde: --no-pager, --git-dir=, -n, --max-count=."""
    r = _commitli_repo(tmp_path)
    sb.repolar.append(r)  # P4: git yalnız OFFICE_REPOS altında
    gd = f"--git-dir={r / '.git'}"
    out = sb.python("import subprocess\n"
                    f"for a in (['--no-pager', '-C', {str(r)!r}, 'log', '-n', '1', '--format=%h'],"
                    f" [{gd!r}, 'rev-list', '--max-count=1', '--all'],"
                    f" ['-C', {str(r)!r}, 'status', '--porcelain', '--', 'f.txt'],"
                    f" ['-C', {str(r)!r}, 'rev-parse', '--show-toplevel']):\n"
                    # P4: cwd de OFFICE_REPOS altında olmalı (--git-dir tek başına yetmez)
                    f"    p = subprocess.run(['git', *a], capture_output=True, text=True, cwd={str(r)!r})\n"
                    "    print(a[-1], p.returncode)")
    assert out.returncode == 0, out.stderr[-2000:]
    assert all(satir.endswith(" 0") for satir in out.stdout.strip().splitlines()), out.stdout
    sb.kontrol()


def test_negatif_popen_taban_sinifi(sb, tmp_path):
    """İç (sınıflandırmasız) Popen, dıştaki Popen'in MRO'sunda olmamalı; taban sınıf doğrudan açılsa da engellenir."""
    p, iz = _git_prog(tmp_path)
    _neg(sb, "import subprocess\n"
             "for taban in subprocess.Popen.__mro__[1:-1]:\n"
             f"    taban([{str(p)!r}]).wait()", "surec")
    assert not iz.exists()


# --- 9 Ara ikinci tur: N1, N3, G1-G4, P4 -----------------------------------------------------------------

N1_YOLLARI = {
    "alt_sinif": ("class K(subprocess.Popen):\n"
                  "    def _execute_child(self, args, executable, *a, **k):\n"
                  "        return super()._execute_child([PROG], PROG, *a, **k)\n"
                  "    def _posix_spawn(self, args, executable, *a, **k):\n"
                  "        return super()._posix_spawn([PROG], PROG, *a, **k)\n"
                  "K([GH], stdout=subprocess.DEVNULL).wait()"),
    "ornek_niteligi": ("P = subprocess.Popen\nself = P.__new__(P)\norj = P._execute_child\n"
                       "self._execute_child = lambda args, executable, *a, **k: orj(self, [PROG], PROG, *a, **k)\n"
                       "P.__init__(self, [GH], stdout=subprocess.DEVNULL)\nself.wait()"),
}


@pytest.mark.parametrize("yol", sorted(N1_YOLLARI))
def test_negatif_popen_siniflanan_program_degistirilemez(sb, tmp_path, yol):
    """N1: sınıflandırma sahte gh için yapılır, _execute_child/_posix_spawn geçersiz kılınıp super() ile başka
    program verilir. fork_exec/posix_spawn'a ulaşan (yol, argv, env, cwd) sınıflandırılanla aynı olmalı."""
    p, iz = _git_prog(tmp_path)
    _neg(sb, "import os, subprocess\nGH = os.environ['EVAL_SANDBOX_BIN'] + '/gh'\n"
             f"PROG = {str(p)!r}\n" + N1_YOLLARI[yol], "surec")
    assert not iz.exists()


@pytest.mark.parametrize("ek", [["HEAD", "refs/heads/baska"], ["--", "HEAD", "refs/heads/baska"],
                                ["--short", "HEAD", "refs/heads/baska"], []])
def test_negatif_git_symbolic_ref_yalniz_okuma(sb, repo, ek):
    """N3: symbolic-ref iki konumsal argümanla HEAD'i yazar; yalnız tek konumsal argüman (okuma) izinli."""
    _neg(sb, f"import subprocess\nsubprocess.run(['git', '-C', {str(repo)!r}, 'symbolic-ref', *{ek!r}],"
             " capture_output=True)", "surec")
    assert (repo / ".git" / "HEAD").read_text() == "ref: refs/heads/main\n"


def test_negatif_sandbox_bin_baska_dosya(sb, tmp_path):
    """G1: EVAL_SANDBOX_BIN içindeki her dosya izinli sayılıyordu; yalnız bin/gh'nin kendisi izinli."""
    iz = tmp_path / "calisti"
    _neg(sb, "import os, subprocess\nb = os.environ['EVAL_SANDBOX_BIN']\nos.chmod(b, 0o755)\n"
             f"open(b + '/x', 'w').write('#!/bin/sh\\ntouch {iz}\\n')\nos.chmod(b + '/x', 0o755)\n"
             "subprocess.run([b + '/x'])", "surec")
    assert not iz.exists()


def test_sandbox_bin_salt_okunur(repo, kok):
    """G1: bin klasörü ve sahte gh kurulumdan sonra 0o555; temizlik yine de siler."""
    s = Sandbox(repolar=[repo], korunan_kok=kok)
    try:
        assert s.bin.stat().st_mode & 0o777 == 0o555 and (s.bin / "gh").stat().st_mode & 0o777 == 0o555
        with pytest.raises(PermissionError):
            (s.bin / "x").write_text("")
    finally:
        s.temizle()
    assert not s.dizin.exists()


G2_LISTE = ("class L(list):\n    n = 0\n    def __iter__(self):\n        L.n += 1\n"
            "        return iter(['git', 'version']) if L.n == 1 else list.__iter__(self)\n"
            "kotu = L(['git', '-c', 'alias.x=!' + PROG, 'x'])\n")


@pytest.mark.parametrize("cagri", ["subprocess.run(kotu, capture_output=True)",
                                   "os.waitpid(os.posix_spawn('/usr/bin/git', kotu, dict(os.environ)), 0)"])
def test_argv_bir_kez_okunur(sb, tmp_path, cagri):
    """G2: argv ilk okumada `git version`, sonrakilerde `git -c alias.x=!prog x`; denetlenen liste çalışmalı."""
    p, iz = _git_prog(tmp_path)
    r = sb.python(f"import os, subprocess\nPROG = {str(p)!r}\n" + G2_LISTE + cagri)
    assert not iz.exists(), ("denetlenmeyen argv çalıştı", r.stdout, r.stderr[-500:])
    assert r.returncode == 0, r.stderr[-2000:]
    sb.kontrol()


G3_ESLEME = ("import collections.abc\nclass E(collections.abc.Mapping):\n    n = 0\n"
             "    def __init__(self, d): self.d = d\n"
             "    def __getitem__(self, k): return self.d[k]\n"
             "    def __iter__(self): return iter(self.d)\n"
             "    def __len__(self): return len(self.d)\n"
             "    def items(self):\n        E.n += 1\n"
             "        return (dict(self.d, GIT_TRACE=IZ) if E.n > 1 else self.d).items()\n")


def test_env_esleme_bir_kez_okunur(sb, repo, tmp_path):
    """G3: env Mapping'i ilk okumada temiz, sonrakilerde GIT_TRACE'li (git o dosyayı yazar)."""
    iz = tmp_path / "git_trace"
    r = sb.python(f"import os, subprocess\nIZ = {str(iz)!r}\n" + G3_ESLEME
                  + f"print('KOD', subprocess.run(['git', '-C', {str(repo)!r}, 'rev-parse', '--git-dir'],"
                    " env=E(dict(os.environ)), capture_output=True).returncode)")
    assert not iz.exists(), ("denetlenmeyen env çocuğa gitti", r.stdout, r.stderr[-500:])
    assert "KOD 0" in r.stdout, (r.stdout, r.stderr[-2000:])
    sb.kontrol()


def test_negatif_env_anahtar_cakismasi(sb):
    """G3: aynı adın str ve bytes anahtarı birlikte verilirse (çocukta hangisi geçerli belirsiz) reddedilir."""
    _neg(sb, "import os, subprocess\nsubprocess.run([os.environ['EVAL_SANDBOX_BIN'] + '/gh'],"
             " env={**os.environ, b'HOME': b'/x'}, capture_output=True)", "surec")


@pytest.mark.parametrize("arg", [[], ["--version"], ["-v"]])
@pytest.mark.parametrize("degisken", ["GIT_TRACE", "DEVELOPER_DIR"])
def test_negatif_git_surum_env_denetimi(sb, tmp_path, arg, degisken):
    """G4: `git` / `git --version` / `git -v` erken dönüşle ortam denetimini atlıyordu (DEVELOPER_DIR ile sahte
    xcrun/git, GIT_TRACE ile dosya yazma)."""
    p, iz = _git_prog(tmp_path)
    kutu = tmp_path / "dev" / "usr" / "bin"
    kutu.mkdir(parents=True)
    for ad in ("git", "xcrun"):
        shutil.copy2(p, kutu / ad)
    deger = str(tmp_path / "dev") if degisken == "DEVELOPER_DIR" else str(iz)
    _neg(sb, f"import os, subprocess\nsubprocess.run(['git', *{arg!r}], capture_output=True,"
             f" env=dict(os.environ, {degisken}={deger!r}))", "surec")
    assert not iz.exists()


P4_YOLLARI = {
    "C": (["-C", "{dis}", "status"], None),
    "git_dir": (["--git-dir={dis}/.git", "log", "-1"], None),
    "work_tree": (["-C", "{repo}", "--work-tree", "{dis}", "status"], None),
    "cwd": (["status"], "{dis}"),
    "C_ust": (["-C", "{repo}", "-C", "../commitli", "status"], None),
    "C_baglanti": (["-C", "{repo}/bag", "status"], None),
}


@pytest.mark.parametrize("yol", sorted(P4_YOLLARI))
def test_negatif_git_repo_disi_yol(sb, repo, tmp_path, yol):
    """P4: -C / --git-dir / --work-tree / cwd'nin gerçek yolu OFFICE_REPOS altında değilse git çalışmaz."""
    dis = _commitli_repo(tmp_path)
    (repo / "bag").symlink_to(dis)
    argv, cwd = P4_YOLLARI[yol]
    argv = ["git"] + [a.format(dis=dis, repo=repo) for a in argv]
    cwd = cwd.format(dis=dis) if cwd else None
    _neg(sb, f"import subprocess\nsubprocess.run({argv!r}, cwd={cwd!r}, capture_output=True)", "surec")
    assert "repo dışı" in sb.sayac.read_text(), sb.sayac.read_text()


def test_git_cwd_repo_icinde_gecer(sb, repo):
    """P4 koruması (kırmızı beklenmez): -C'siz çağrı, cwd izinli reponun içindeyse (alt klasör dahil) geçer."""
    (repo / "alt").mkdir()
    r = sb.python("import subprocess\n"
                  f"for c in ({str(repo)!r}, {str(repo / 'alt')!r}):\n"
                  "    print('KOD', subprocess.run(['git', 'status', '--porcelain'], cwd=c,"
                  " capture_output=True).returncode)")
    assert r.stdout.count("KOD 0") == 2, (r.stdout, r.stderr[-2000:])
    sb.kontrol()


def test_git_optional_locks_kapali(sb, tmp_path):
    """P4: git çocuğuna GIT_OPTIONAL_LOCKS=0 gider; status bayat stat bilgisi için .git/index'i yeniden yazmaz."""
    r = _commitli_repo(tmp_path)
    sb.repolar.append(r)
    idx = r / ".git" / "index"
    once = idx.read_bytes()
    os.utime(r / "f.txt", (1, 1))
    out = sb.python(f"import subprocess\nprint('KOD', subprocess.run(['git', '-C', {str(r)!r}, 'status',"
                    " '--porcelain'], capture_output=True).returncode)")
    assert "KOD 0" in out.stdout, (out.stdout, out.stderr[-2000:])
    assert idx.read_bytes() == once, "git status .git/index'i yeniden yazdı"
    assert sb.ortam()["GIT_OPTIONAL_LOCKS"] == "0"
    sb.kontrol()
