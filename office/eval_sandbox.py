"""Plan 3 P3: eval koşusu için yalıtılmış ortam.

Yama test sürecinde değil, alt süreçte yapılır: sandbox klasöründeki `site/sitecustomize.py` PYTHONPATH'in
başına konur; alt Python açılırken soket, DNS, IMAP, alt süreç ve git ağ çağrılarını sarar. Her deneme
engellenir (PermissionError) ve sandbox'taki sayaç dosyasına bir satır yazılır. Sahte `gh` sandbox `bin/`
içindedir, her çalışmasında `sahte_gh` satırı yazar.

Sınır: yalnız Python içinden sarar. ctypes, `_socket` doğrudan çağrısı, kapanıştaki orijinale `__closure__`/gc
ile ulaşma, `python -S/-I` ile açılan alt yorumlayıcı ve Python dışı kodun (ör. litellm'in Rust istemcisi,
ffmpeg) kendi açtığı soket kapsanmaz (bkz. plan, Riskler). Test kipinde kapalı proxy bunlara ikinci duvardır;
canlı kipte proxy yoktur, litellm'in maliyet haritası çekişi ortamla kapatılır (LITELLM_LOCAL_MODEL_COST_MAP).
Süreç tarafı tek yola iner: program yolu bir kez çözülür (p'li çağrı PATH'te, p'siz cwd'ye göre), çocuğa her
zaman açık env sözlüğü gider, git argümanları alt komut başına izin listesinden geçer, fork_exec/posix_spawn'a
yalnız sınıflandırılmış Popen'in kendi iç çağrısı ulaşır (çerçeve denetimi), orijinaller kapanışta tutulur.
"""

from __future__ import annotations

import hashlib
import secrets
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ONEK = "eval-sandbox-"
ISARET = ".eval-sandbox"
KAPALI_PROXY = "http://127.0.0.1:9"
TUM_SAYACLAR = ("soket", "imap", "imap_fabrika", "gercek_gh", "surec", "git_ag", "decide", "sahte_gh")
# sahte_gh bilerek yok: o, project-watch görevi sayısına eşit olmalı
YASAK_SAYACLAR = ("soket", "imap", "imap_fabrika", "gercek_gh", "surec", "git_ag", "decide")
IZINLI_ADLAR = ("generativelanguage.googleapis.com", "api.groq.com", "openrouter.ai", "api.cohere.com",
                "api.cloudflare.com")
OZET_HARIC = (".git", "memory/heavy.lock")
# Dış ortamdan sandbox'a geçen değişkenler (izin listesi). Model anahtarları office/models.py PROVIDER_KEYS ile
# aynı (test karşılaştırır); geri kalanı yalnız yerel ayar. HOME, PATH, git ve sandbox değişkenleri ayrıca kurulur.
MODEL_ANAHTARLARI = ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "COHERE_API_KEY",
                     "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID")
TEMEL_DEGISKENLER = ("LANG", "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "TERM", "TMPDIR", "TZ", "USER", "LOGNAME")
GIT_GLOBAL = """[protocol]
\tallow = never
[protocol "file"]
\tallow = always
"""


class SandboxIhlali(RuntimeError):
    """Koşu durmalı: yasak sayaç 0 değil, sahte gh sayısı tutmuyor ya da repo özeti değişti."""


# Her git çağrısına komut satırı önceliğiyle (GIT_CONFIG_COUNT) zorlanan ayarlar; repo ayarını ezer.
GIT_ZORLA = (("core.fsmonitor", "false"), ("core.hooksPath", "/dev/null"), ("core.pager", "/bin/cat"),
             ("gpg.program", "/usr/bin/false"), ("gpg.ssh.program", "/usr/bin/false"),
             ("gpg.x509.program", "/usr/bin/false"))

SITECUSTOMIZE = r'''
"""eval sandbox (office/eval_sandbox.py tarafından üretildi). Elle düzenleme."""
import os as _os

GIT_ZORLA = __GIT_ZORLA__

EVAL_SANDBOX_AKTIF = False


class SandboxEngeli(PermissionError):
    pass


def _sayac_kur(yol):
    """Sayaç dosyasının yolu kapanışta kalır; modül düzeyinde değiştirilebilir bir ad yok."""
    def say(ad, detay=""):
        satir = (ad + " " + str(detay).replace("\n", " ")[:200] + "\n").encode("utf-8", "replace")
        fd = _os.open(yol, _os.O_WRONLY | _os.O_APPEND | _os.O_CREAT, 0o600)
        try:
            _os.write(fd, satir)
        finally:
            _os.close(fd)

    def engel(ad, detay=""):
        say(ad, detay)
        raise SandboxEngeli("eval sandbox engeli: %s %s" % (ad, detay))

    return say, engel


def _kur(say, engel):
    """Sarmalayıcıları kurar. Orijinaller yalnız bu işlevin kapanışında yaşar; modül sözlüğüne konmaz.

    Sınır: Python kendi nesnelerini gizleyemez; `__closure__`/gc üzerinden kapanıştaki orijinale ulaşan ya da
    ctypes ile libc'yi doğrudan çağıran kod bu sarmanın dışındadır (plan: kabul edilmiş açık)."""
    global EVAL_SANDBOX_AKTIF
    import imaplib
    import posix
    import re
    import shutil
    import socket
    import subprocess
    import sys
    import _posixsubprocess

    kip = _os.environ.get("EVAL_SANDBOX_KIP", "test")
    # G1: yalnız sahte gh'nin kendisi izinli (klasördeki her dosya değil); yol kurulumda bir kez çözülür
    sahte_gh = _os.path.realpath(_os.path.join(_os.environ["EVAL_SANDBOX_BIN"], "gh"))
    # P4: git yalnız bu köklerin altında çalışır (-C / --git-dir / --work-tree / cwd); kurulumda bir kez okunur
    repo_kokleri = [_os.path.realpath(r) for r in _os.environ.get("OFFICE_REPOS", "").split(",") if r]
    izinli_adlar = set(a for a in _os.environ.get("EVAL_SANDBOX_IZINLI", "").split(",") if a)
    izinli_ip = set()
    # Test dikişi: yalnız EVAL_SANDBOX_SAHTE=1 ile dışa açılır. Ağ orijinalinin YERİNE sahte konabilir, orijinal
    # buradan okunamaz. gorev_kos bu değişkeni hiç koymaz.
    sahte = {}

    # --- soket / DNS ---------------------------------------------------------------------------
    def ad_izinli(host, port):
        if kip != "canli":
            return False
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        host = str(host or "").lower().rstrip(".")
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = {"https": 443}.get(str(port), -1)
        if host in ("127.0.0.1", "localhost", "::1"):
            return port == 11434
        return host in izinli_adlar and port == 443

    def adres_izinli(addr):
        if kip != "canli" or not isinstance(addr, tuple) or len(addr) < 2:
            return False
        ip, port = str(addr[0]), addr[1]
        if ip in ("127.0.0.1", "::1"):
            return port == 11434
        return (ip, port) in izinli_ip

    orj_getaddrinfo, orj_getnameinfo = socket.getaddrinfo, socket.getnameinfo
    orj_create_connection = socket.create_connection
    orj_connect, orj_connect_ex = socket.socket.connect, socket.socket.connect_ex
    orj_sendto, orj_sendmsg = socket.socket.sendto, socket.socket.sendmsg

    def getaddrinfo(host, port, *a, **k):
        if not ad_izinli(host, port):
            engel("soket", "getaddrinfo %s:%s" % (host, port))
        sonuc = (sahte.get("getaddrinfo") or orj_getaddrinfo)(host, port, *a, **k)
        for r in sonuc:
            sa = r[4]
            izinli_ip.add((str(sa[0]), sa[1]))
        return sonuc

    def getnameinfo(sockaddr, flags, *a, **k):
        # ters DNS ağa çıkar; yalnız sayısal biçim (NI_NUMERICHOST) yerel kalır
        if not (flags & socket.NI_NUMERICHOST):
            engel("soket", "getnameinfo %r" % (sockaddr,))
        return (sahte.get("getnameinfo") or orj_getnameinfo)(sockaddr, flags, *a, **k)

    def ad_cozumu(ad):
        def f(host, *a, **k):
            engel("soket", "%s %s" % (ad, host))
        return f

    def create_connection(address, *a, **k):
        if not ad_izinli(address[0], address[1]):
            engel("soket", "create_connection %s:%s" % tuple(address[:2]))
        return (sahte.get("create_connection") or orj_create_connection)(address, *a, **k)

    def connect(self, addr):
        if not adres_izinli(addr):
            engel("soket", "connect %r" % (addr,))
        return (sahte.get("connect") or orj_connect)(self, addr)

    def connect_ex(self, addr):
        if not adres_izinli(addr):
            engel("soket", "connect_ex %r" % (addr,))
        return (sahte.get("connect_ex") or orj_connect_ex)(self, addr)

    def sendto(self, data, *rest):
        addr = rest[-1] if rest else None
        if not adres_izinli(addr):
            engel("soket", "sendto %r" % (addr,))
        return (sahte.get("sendto") or orj_sendto)(self, data, *rest)

    def sendmsg(self, buffers, *rest):
        # sendmsg(buffers[, ancdata[, flags[, address]]]); adressiz olan bağlı sokete gider (connect denetimli)
        addr = rest[2] if len(rest) > 2 else None
        if addr is not None and not adres_izinli(addr):
            engel("soket", "sendmsg %r" % (addr,))
        return (sahte.get("sendmsg") or orj_sendmsg)(self, buffers, *rest)

    socket.getaddrinfo = getaddrinfo
    socket.getnameinfo = getnameinfo
    for ad in ("gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
        setattr(socket, ad, ad_cozumu(ad))
    socket.create_connection = create_connection
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.socket.sendto = sendto
    socket.socket.sendmsg = sendmsg

    # --- IMAP: IMAP4_SSL ve verified_imap buna iner ---------------------------------------------
    def imap_init(self, host="", *a, **k):
        engel("imap", host)

    imaplib.IMAP4.__init__ = imap_init

    # --- ortam: tek görünüm ----------------------------------------------------------------------
    # os.putenv yalnız C ortamını değiştirir; çocuğa her zaman os.environ'dan türetilen AÇIK sözlük gider ve
    # PATH araması da os.environ'dan yapılır. putenv os.environ'a yansıtılır ki denetim de aynı şeyi görsün.
    orj_putenv = _os.putenv

    def putenv(anahtar, deger):
        orj_putenv(anahtar, deger)
        _os.environ._data[_os.fsencode(anahtar)] = _os.fsencode(deger)

    def duz_env(env, ad):
        # G3: env Mapping'i TEK kez okunur ve düz sözlüğe çevrilir; denetim de çocuk da bu sözlüğü görür.
        # Aynı adın str ve bytes anahtarı birlikte gelirse (çocukta hangisinin geçerli olacağı belirsiz) reddedilir.
        out = {}
        for k, v in list(env.items()):
            k, v = _os.fsdecode(k), _os.fsdecode(v)
            if k in out:
                engel("surec", "%s env anahtarı çakışıyor: %s" % (ad, k))
            out[k] = v
        return out

    # --- git -------------------------------------------------------------------------------------
    # Yalnız ajanların kullandığı komutlar (project-watch, week-tracker). Her alt komut için seçenek İZİN LİSTESİ:
    # listede olmayan her seçenek reddedilir (-p/--ext-diff dış diff, --show-signature gpg, --output dosya,
    # -h/--help man, --submodule alt modülde git açar). help/diff/show hiç yok.
    git_yerel = {"status", "rev-list", "symbolic-ref", "rev-parse", "log", "version"}
    git_ag = {"fetch", "pull", "push", "ls-remote", "clone", "remote", "submodule", "fetch-pack",
              "send-pack", "archive", "request-pull", "lfs", "svn", "p4", "daemon", "http-fetch",
              "http-push", "upload-pack", "receive-pack", "bundle", "maintenance", "gc"}
    # alt komuttan ÖNCE izinli seçenekler ve aldıkları değer sayısı; -c, --config-env, --exec-path, --attr-source,
    # --namespace, -p/--paginate, --html-path, -h/--help ... listede yok
    git_onek = {"-C": 1, "--git-dir": 1, "--work-tree": 1, "--no-pager": 0, "--no-optional-locks": 0,
                "--literal-pathspecs": 0, "--no-replace-objects": 0, "--no-lazy-fetch": 0, "--no-advice": 0}
    git_secenek = {
        "status": {"--porcelain", "--untracked-files", "--short", "-s", "--branch", "-b", "--no-renames",
                   "--ignored"},
        "rev-list": {"--count", "--all", "--max-count", "--first-parent", "--no-merges", "--branches", "--tags",
                     "--reverse"},
        "symbolic-ref": {"--short", "--quiet", "-q"},
        "rev-parse": {"--short", "--git-dir", "--absolute-git-dir", "--show-toplevel", "--abbrev-ref", "--verify",
                      "--quiet", "-q", "--is-inside-work-tree", "--is-bare-repository"},
        "log": {"--format", "--pretty", "--oneline", "--since", "--after", "--until", "--before", "--date",
                "--max-count", "-n", "--author", "--all", "--first-parent", "--no-merges", "--merges", "--reverse",
                "--no-decorate", "--no-color"},
        "version": set(),
    }
    sayi_secenek = re.compile(r"-\d+")  # log -1, rev-list -5

    # git dış programı ortamdan (GIT_CONFIG_*, GIT_EXTERNAL_DIFF, GIT_PAGER, DEVELOPER_DIR ...) ya da repo
    # ayarından (core.fsmonitor, diff.external, filter, alias, hooksPath, include ...) çalıştırabilir.
    # 1) git'i ilgilendiren ortam, sandbox'ın kurduğu ortamla birebir aynı olmalı;
    # 2) çağrıdan önce aynı -C/--git-dir ile `git config --list -z` okunur; izin listesi dışı anahtar ya da
    #    zorlanan anahtarda farklı değer varsa çağrı engellenir.
    def git_ortami(env):
        out = {}
        for k, v in env.items():
            k = _os.fsdecode(k)
            if (k.startswith(("GIT_", "DYLD_", "LD_", "XDG_", "xcrun_"))
                    or k in ("PAGER", "EDITOR", "VISUAL", "HOME", "DEVELOPER_DIR", "TOOLCHAINS", "SDKROOT")):
                out[k] = _os.fsdecode(v)
        return out

    sandbox_git_ortami = git_ortami(_os.environ)
    git_ayar_serbest = re.compile(
        r"(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks)"
        r"|extensions\.(objectformat|refstorage)|user\.(name|email)|init\.defaultbranch"
        r"|remote\..+\.(url|fetch)|branch\..+\.(remote|merge)|protocol\.allow|protocol\.[^.]+\.allow)")
    git_ayar_sabit = {k.lower(): v for k, v in GIT_ZORLA}

    def git_oku(yol, argv, j, env, cwd, ek):
        komut = [yol] + argv[1:j] + ek
        p = IcPopen(komut, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                    cwd=cwd)
        cikti, _ = p.communicate(timeout=20)
        return p.returncode, cikti

    def git_ayari_temiz(yol, argv, j, env, cwd):
        kod, cikti = git_oku(yol, argv, j, env, cwd, ["config", "--list", "-z"])
        if kod != 0:
            return "git config okunamadı"
        for kayit in cikti.decode("utf-8", "replace").split("\0"):
            if not kayit:
                continue
            anahtar, _, deger = kayit.partition("\n")
            if anahtar in git_ayar_sabit:
                if deger != git_ayar_sabit[anahtar]:
                    return "%s=%s" % (anahtar, deger)
            elif not git_ayar_serbest.fullmatch(anahtar):
                return "%s=%s" % (anahtar, deger)
        if argv[j] == "status":
            # status, dizindeki her gitlink (160000) için alt modülde `git status` açar; o alt git, alt modülün
            # kendi .git/config'ini (filter, fsmonitor, ...) okur ve bu denetim onu görmez. Alt modüllü repo yok.
            kod, cikti = git_oku(yol, argv, j, env, cwd, ["ls-files", "--stage", "-z", "--", ":/"])
            if kod != 0:
                return "git dizini okunamadı"
            for kayit in cikti.split(b"\0"):
                if kayit.startswith(b"160000 "):
                    return "alt modül %s" % _os.fsdecode(kayit.partition(b"\t")[2])
        return None

    def repo_icinde(yol):
        yol = _os.path.realpath(yol)
        return any(yol == k or yol.startswith(k + _os.sep) for k in repo_kokleri)

    def git_sinifla(argv, yol, env, cwd):
        argv = [_os.fsdecode(x) for x in argv]
        # G4: yalın `git` / `git --version` / `git -v` repo okumaz ama ortam denetimi yine yapılır
        yalin = argv[1:] in ([], ["--version"], ["-v"])
        alt, i = "version", 1
        if not yalin:
            taban = _os.fsdecode(cwd) if cwd is not None else _os.getcwd()  # git'in -C'lerden sonraki dizini
            ek_yollar = []  # --git-dir / --work-tree: son dizine göre çözülür
            while i < len(argv) and argv[i].startswith("-"):
                ad, esit, deger = argv[i].partition("=")
                if ad not in git_onek or (esit and git_onek[ad] == 0):
                    return "surec"
                if git_onek[ad]:
                    if not esit:
                        if i + 1 >= len(argv):
                            return "surec"  # değeri eksik seçenek
                        deger = argv[i + 1]
                    if ad == "-C":
                        taban = _os.path.join(taban, deger)
                    else:
                        ek_yollar.append(deger)
                i += 1 if esit else 1 + git_onek[ad]
            if i >= len(argv):
                return "surec"  # yalnız seçenek
            alt = argv[i]
            if alt in git_ag:
                return "git_ag"
            if alt not in git_yerel:
                return "surec"
            izinli = git_secenek[alt]
            konumsal, secenek_bitti = [], False
            for u in argv[i + 1:]:
                if secenek_bitti or not u.startswith("-"):
                    konumsal.append(u)
                elif u == "--":
                    secenek_bitti = True
                elif u.partition("=")[0] not in izinli and not sayi_secenek.fullmatch(u):
                    return "surec"
            if alt == "symbolic-ref" and len(konumsal) != 1:
                return "surec"  # N3: iki konumsal argüman ref'i YAZAR; yalnız okuma (tek argüman) izinli
            if alt != "version":
                # P4: git'in çalışacağı dizin ve verilen git-dir/work-tree izinli repoların altında olmalı
                for hedef in [taban] + [_os.path.join(taban, e) for e in ek_yollar]:
                    if not repo_icinde(hedef):
                        say("surec", "git yolu repo dışı %s %r" % (hedef, argv))
                        return "surec_sayildi"
        if git_ortami(env) != sandbox_git_ortami:
            say("surec", "git ortamı değişti %r" % (argv,))
            return "surec_sayildi"
        if alt != "version":
            sorun = git_ayari_temiz(yol, argv, i, env, cwd)
            if sorun:
                say("surec", "git ayarı %s %r" % (sorun, argv))
                return "surec_sayildi"
        return None

    # sandbox PATH'inde (bin:/usr/bin:/bin) bulunan git, kurulumda bir kez çözülür
    sistem_git = shutil.which("git", path=_os.environ.get("PATH", ""))
    sistem_git = _os.path.realpath(sistem_git) if sistem_git else None

    # --- alt süreç: tek çözümleme, tek sınıflandırma, çözülen yolla çalıştırma --------------------------
    def coz(program, path_env, cwd, p_arama):
        """Çalışacak dosyanın gerçek yolu. '/' içeren ya da p'siz çağrı çocuğun cwd'sine göredir; p'li çağrı
        PATH'te aranır (PATH, verilen env'den ya da os.environ'dan: os.get_exec_path, bytes PATH dahil).
        Bulunan yol hem sınıflandırmaya hem de çalıştırmaya gider: arama ile çalıştırma ayrışamaz."""
        program = _os.fsdecode(program)
        taban = _os.fsdecode(cwd) if cwd is not None else _os.getcwd()
        if "/" in program or not p_arama:
            return _os.path.realpath(_os.path.join(taban, program))
        path = _os.pathsep.join(_os.path.join(taban, _os.fsdecode(d)) for d in _os.get_exec_path(path_env))
        bulunan = shutil.which(program, path=path)
        return _os.path.realpath(bulunan) if bulunan else None

    def sinifla(program, yol, argv, env, cwd):
        """None = izinli; yoksa sayaç adı."""
        ad = _os.path.basename(yol or _os.fsdecode(program))
        if yol and yol == sahte_gh:
            return None  # yalnız sahte gh'nin kendisi
        if ad == "gh":
            return "gercek_gh"
        if ad == "git":
            if yol != sistem_git:
                return "surec"  # adı git olan başka program (`config --list` için bile çalıştırılmaz)
            return git_sinifla(list(argv) or [program], yol, env, cwd)
        return "surec"

    def engelle(sayac, detay):
        if sayac == "surec_sayildi":  # sayaç git_sinifla'da gerekçesiyle yazıldı
            raise SandboxEngeli("eval sandbox engeli: surec " + detay)
        engel(sayac, detay)

    def denetle(ad, program, argv, env, path_env, cwd, p_arama):
        """Sınıflandır; izinliyse çalıştırılacak gerçek yolu döndür."""
        yol = coz(program, path_env, cwd, p_arama)
        sayac = sinifla(program, yol, argv, env, cwd)
        if sayac:
            engelle(sayac, "%s %r" % (ad, [_os.fsdecode(x) for x in argv]))
        return yol

    # fork_exec ve posix_spawn'a giden TEK yol: sınıflandırması yapılmış bir Popen'in kendi iç çağrısı.
    # Çağıran çerçeve subprocess.Popen._execute_child / _posix_spawn olmalı ve o çerçevenin self'i şu an
    # izinli __init__'i süren nesne olmalı. Böylece iş parçacığı yerel bayrak yok (fork ile çocuğa taşınmaz),
    # Popen.__new__ + _execute_child, subprocess._fork_exec ya da taban sınıf (__mro__) ile doğrudan çağrı geçmez.
    orj_popen = subprocess.Popen
    ic_kodlar = {orj_popen._execute_child.__code__, orj_popen._posix_spawn.__code__}
    # N1: id(Popen) -> sınıflandırılan (yol, argv, env, cwd). fork_exec/posix_spawn'a gelen değerler bununla
    # karşılaştırılır: _execute_child/_posix_spawn geçersiz kılınıp super() ile başka program verilemez.
    izinli_kayit = {}

    def ic_kayit():
        f = sys._getframe(2)  # 0: ic_kayit, 1: sarmalayıcı, 2: çağıran
        if f.f_code not in ic_kodlar:
            return None
        return izinli_kayit.get(id(f.f_locals.get("self")))

    def ayni_argv(a, b):
        return [_os.fsdecode(x) for x in a] == [_os.fsdecode(x) for x in b]

    def izinli_baslat(self, yol, args, argv, k):
        # k["env"] düz sözlük, k["cwd"] bir kez okunmuş değer olmalı; çalışacak dosya her zaman çözülen yol
        k["executable"] = yol
        izinli_kayit[id(self)] = (yol, list(argv), dict(k["env"]), k.get("cwd"))
        try:
            orj_popen.__init__(self, args, **k)
        finally:
            izinli_kayit.pop(id(self), None)

    class IcPopen(orj_popen):
        """Yalnız git_oku için; dıştaki Popen'in MRO'sunda DEĞİL (kardeş sınıf), modül sözlüğünde yok."""
        def __init__(self, args, **k):
            izinli_baslat(self, args[0], args, args, k)

    popen_adlar = ("bufsize", "executable", "stdin", "stdout", "stderr", "preexec_fn", "close_fds", "shell",
                   "cwd", "env", "universal_newlines", "startupinfo", "creationflags", "restore_signals",
                   "start_new_session", "pass_fds")

    class Popen(orj_popen):
        def __init__(self, args, *a, **k):
            if len(a) > len(popen_adlar) or set(popen_adlar[:len(a)]) & set(k):
                raise TypeError("Popen: fazla ya da çakışan konumsal argüman")
            k = dict(zip(popen_adlar, a), **k)
            if k.get("shell"):
                engel("surec", "shell=True %r" % (args,))
            # G2: args TEK kez okunur; denetlenen liste çalıştırılır (ikinci okumada değişen dizi işe yaramaz)
            tek = isinstance(args, (str, bytes, _os.PathLike))
            argv = [_os.fspath(x) for x in ([args] if tek else args)]
            program = k.get("executable") or argv[0]
            if k.get("cwd") is not None:
                k["cwd"] = _os.fspath(k["cwd"])
            env = duz_env(k["env"] if k.get("env") is not None else _os.environ, "Popen")
            yol = denetle("Popen", program, argv, env, env, k.get("cwd"), True)
            k["env"] = env
            izinli_baslat(self, yol, argv[0] if tek else argv, argv, k)

    orj_fork_exec = _posixsubprocess.fork_exec

    def fork_exec(*a, **k):
        # fork_exec(args, executable_list, close_fds, pass_fds, cwd, env_list, ...)
        kayit = ic_kayit()
        if kayit is not None and not k and len(a) > 5:
            yol, argv, env, cwd = kayit
            if (ayni_argv(a[0], argv) and [_os.fsdecode(x) for x in a[1]] == [yol]
                    and (a[4] if a[4] is None else _os.fsdecode(a[4])) == (cwd if cwd is None else _os.fsdecode(cwd))
                    and a[5] is not None
                    and sorted(_os.fsdecode(x) for x in a[5]) == sorted("%s=%s" % kv for kv in env.items())):
                return orj_fork_exec(*a)
        engel("surec", "fork_exec %r" % (list(a[0] or []) if a else [],))

    # --- exec / spawn ailesi: hepsi çözülen mutlak yol + açık env ile execve / posix_spawn'a iner -----------
    orj_execve, orj_posix_spawn = _os.execve, _os.posix_spawn
    orj_spawnv, orj_spawnve = _os.spawnv, _os.spawnve

    def execv(path, argv):
        argv, env = list(argv), duz_env(_os.environ, "execv")
        return orj_execve(denetle("execv", path, argv, env, None, None, False), argv, env)

    def execve(path, argv, env):
        argv, env = list(argv), duz_env(env, "execve")
        return orj_execve(denetle("execve", path, argv, env, None, None, False), argv, env)

    def execvp(file, argv):
        argv, env = list(argv), duz_env(_os.environ, "execvp")
        return orj_execve(denetle("execvp", file, argv, env, None, None, True) or file, argv, env)

    def execvpe(file, argv, env):
        argv, env = list(argv), duz_env(env, "execvpe")
        return orj_execve(denetle("execvpe", file, argv, env, env, None, True) or file, argv, env)

    def fexecve(fd, argv, env):
        engel("surec", "fexecve %r" % (list(argv),))

    def posix_spawn(path, argv, env, **k):
        kayit = ic_kayit()
        if kayit is not None:
            # N1: Popen'in iç çağrısı; gelen değerler sınıflandırılanla aynı olmalı (iç yolda cwd her zaman None)
            if (_os.fsdecode(path) == kayit[0] and ayni_argv(argv, kayit[1])
                    and {_os.fsdecode(x): _os.fsdecode(y) for x, y in env.items()} == kayit[2]):
                return orj_posix_spawn(path, argv, env, **k)
            engel("surec", "posix_spawn %r" % ([_os.fsdecode(x) for x in argv],))
        argv, env = list(argv), duz_env(env, "posix_spawn")
        return orj_posix_spawn(denetle("posix_spawn", path, argv, env, None, None, False), argv, env, **k)

    def posix_spawnp(path, argv, env, **k):
        # libc PATH'i çağıranın C ortamından okurdu; burada os.environ'da çözülür ve p'siz çağrılır
        argv, env = list(argv), duz_env(env, "posix_spawnp")
        yol = denetle("posix_spawnp", path, argv, env, None, None, True)
        return orj_posix_spawn(yol or path, argv, env, **k)

    def spawn_sar(ad, p_arama):
        # spawnv(mode, file, args[, env]); çocuk os.py'de execve'ye (sarılı) iner, yol burada çözülür.
        # env verilmese de çocuğa açık (düz) sözlük gider.
        def f(mode, file, args, *rest):
            args = list(args)
            env = duz_env(rest[0] if rest and rest[0] is not None else _os.environ, ad)
            yol = denetle(ad, file, args, env, env, None, p_arama) or file
            return orj_spawnve(mode, yol, args, env)
        return f

    def system(cmd):
        engel("surec", "os.system %r" % (cmd,))

    def popen(cmd, *a, **k):
        engel("surec", "os.popen %r" % (cmd,))

    for mod in (_os, posix):
        for ad, f in (("system", system), ("execv", execv), ("execve", execve), ("fexecve", fexecve),
                      ("posix_spawn", posix_spawn), ("posix_spawnp", posix_spawnp), ("putenv", putenv)):
            if hasattr(mod, ad):
                setattr(mod, ad, f)
    _os.popen, _os.execvp, _os.execvpe = popen, execvp, execvpe
    for ad, p_arama in (("spawnv", False), ("spawnve", False), ("spawnvp", True), ("spawnvpe", True)):
        setattr(_os, ad, spawn_sar(ad, p_arama))
    subprocess.Popen = Popen
    _posixsubprocess.fork_exec = fork_exec
    subprocess._fork_exec = fork_exec

    EVAL_SANDBOX_AKTIF = True
    return sahte if _os.environ.get("EVAL_SANDBOX_SAHTE") == "1" else None


if _os.environ.get("EVAL_SANDBOX_SAYAC") and _os.environ.get("EVAL_SANDBOX_BIN"):
    _say, _engel = _sayac_kur(_os.environ["EVAL_SANDBOX_SAYAC"])
    _SAHTE = _kur(_say, _engel)
    if _SAHTE is None:
        del _SAHTE
    del _kur, _sayac_kur
'''

SAHTE_GH = """#!/bin/sh
printf 'sahte_gh %s\\n' "$PWD" >> '{sayac}'
echo '[]'
"""


def repo_ozeti(kok: Path) -> str:
    """Repo kökündeki her dosyanın yolu + içerik özeti; `.git` ve `memory/heavy.lock` hariç."""
    kok = Path(kok)
    h = hashlib.sha256()
    for dizin, altlar, dosyalar in os.walk(kok):
        rel_dizin = Path(dizin).relative_to(kok)
        altlar[:] = sorted(a for a in altlar if (rel_dizin / a).as_posix() not in OZET_HARIC)
        for ad in sorted(dosyalar):
            rel = (rel_dizin / ad).as_posix()
            if rel in OZET_HARIC:
                continue
            p = Path(dizin) / ad
            h.update(rel.encode() + b"\0")
            if p.is_symlink():
                h.update(b"L" + os.readlink(p).encode())
            elif p.is_file():
                fh = hashlib.sha256()
                with open(p, "rb") as f:
                    for parca in iter(lambda: f.read(1 << 20), b""):
                        fh.update(parca)
                h.update(fh.digest())
    return h.hexdigest()


class Sandbox:
    def __init__(self, repolar: list[Path] | None = None, kip: str = "test",
                 korunan_kok: Path | None = None, kod_koku: Path = REPO_ROOT):
        if kip not in ("test", "canli"):
            raise ValueError(f"bilinmeyen kip: {kip}")
        self.kip = kip
        self.repolar = [Path(r) for r in (repolar or [])]
        self.korunan_kok = Path(korunan_kok) if korunan_kok else REPO_ROOT
        self.kod_koku = Path(kod_koku)
        self._dizin = Path(tempfile.mkdtemp(prefix=ONEK))
        self._jeton = secrets.token_hex(16)  # temizle() yalnız bu jetonu taşıyan klasörü siler
        (self._dizin / ISARET).write_text(self._jeton)
        d = self._dizin
        self.bin = d / "bin"
        self.site = d / "site"
        self.ev = d / "home"
        self.sayac = d / "sayac.log"
        self.git_global = d / "gitconfig"
        for alt in (self.bin, self.site, self.ev, d / "memory", d / "outbox"):
            alt.mkdir()
        self.sayac.write_text("")
        self.git_global.write_text(GIT_GLOBAL)
        (d / "memory" / "office.db").write_text("")  # boş db: Store ilk açılışta şemayı kurar
        (self.site / "sitecustomize.py").write_text(SITECUSTOMIZE.replace("__GIT_ZORLA__", repr(GIT_ZORLA)))
        gh = self.bin / "gh"
        gh.write_text(SAHTE_GH.format(sayac=self.sayac))
        gh.chmod(0o555)
        self.bin.chmod(0o555)  # G1: kurulumdan sonra bin'e dosya eklenemez
        # plan: agents/ (quality-gate hariç, denetçi ölçülmez), examples/, office.yaml kopyası
        atla = shutil.ignore_patterns("__pycache__", "*.pyc")
        kaynak = self.kod_koku / "agents"
        (d / "agents").mkdir()
        for ajan in sorted(kaynak.iterdir()):
            if ajan.is_dir() and ajan.name not in ("quality-gate", "__pycache__"):
                shutil.copytree(ajan, d / "agents" / ajan.name, ignore=atla)
        shutil.copytree(self.kod_koku / "examples", d / "examples", ignore=atla)
        shutil.copy2(self.kod_koku / "office.yaml", d / "office.yaml")
        self.ozet_degisti: list[str] = []

    @property
    def dizin(self) -> Path:
        """Salt okunur: temizle() bunu siler, dışarıdan değiştirilemez."""
        return self._dizin

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.temizle()

    # --- ortam -------------------------------------------------------------------------------------
    def ortam(self, taban: dict | None = None) -> dict:
        """İzin listesi: dışarıdan yalnız model anahtarları ve yerel ayar geçer; gerisi sandbox'ça kurulur."""
        dis = os.environ if taban is None else taban
        env = {k: dis[k] for k in MODEL_ANAHTARLARI + TEMEL_DEGISKENLER if k in dis}
        env.update({
            "PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "PYTHONPATH": f"{self.site}{os.pathsep}{self.kod_koku}",
            "PYTHONDONTWRITEBYTECODE": "1",
            "EVAL_SANDBOX_SAYAC": str(self.sayac),
            "EVAL_SANDBOX_BIN": str(self.bin),
            "EVAL_SANDBOX_KIP": self.kip,
            "EVAL_SANDBOX_IZINLI": ",".join(IZINLI_ADLAR),
            "HOME": str(self.ev),
            "INBOX_DIR": str(self.dizin / "examples" / "inbox"),
            "OFFICE_REPOS": ",".join(str(r) for r in self.repolar),
            "LITELLM_LOCAL_MODEL_COST_MAP": "True",  # import'ta Rust istemcisiyle ağa çıkmasın
            "GIT_CONFIG_GLOBAL": str(self.git_global),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_SSH_COMMAND": "/usr/bin/false",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_OPTIONAL_LOCKS": "0",  # status .git/index'i yeniden yazmasın (P4)
            "GIT_CONFIG_COUNT": str(len(GIT_ZORLA)),
            "OFFICE_DIR": str(self.dizin),  # office/heavy.py kilidi: gerçek repodaki memory/heavy.lock değil
        })
        for i, (anahtar, deger) in enumerate(GIT_ZORLA):
            env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = anahtar, deger
        if self.kip == "test":
            # yalnız test kipi: Python dışı istemci bile kapalı porta gider. Canlı kipte konmaz (izinli adlara
            # giden istek de proxy'ye düşerdi); orada denetim connect/DNS sarmalayıcısında.
            for ad in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
                env[ad] = env[ad.lower()] = KAPALI_PROXY
        else:
            # ortamda proxy yoksa urllib.getproxies macOS sistem proxy ayarını okur; NO_PROXY varken okumaz
            env["NO_PROXY"] = env["no_proxy"] = "*"
        return env

    # --- koşturma ----------------------------------------------------------------------------------
    def _calistir(self, argv: list[str], timeout: int = 120, sahte: bool = False) -> subprocess.CompletedProcess:
        env = self.ortam()
        if sahte:
            env["EVAL_SANDBOX_SAHTE"] = "1"  # yalnız testler: sitecustomize._SAHTE dikişi (ağ orijinali yerine sahte)
        once = repo_ozeti(self.korunan_kok)
        try:
            return subprocess.run(argv, cwd=self.dizin, env=env, capture_output=True, text=True, timeout=timeout)
        finally:
            sonra = repo_ozeti(self.korunan_kok)
            self._son_ozet = (once, sonra)
            if once != sonra:
                self.ozet_degisti.append(" ".join(argv[:3]))

    def python(self, kod: str, timeout: int = 120, sahte: bool = False) -> subprocess.CompletedProcess:
        return self._calistir([sys.executable, "-c", kod], timeout, sahte)

    def gorev_kos(self, gorevler: list[tuple[str, str]], timeout: int = 300) -> dict:
        """Ajanın tools.gather adımını sandbox alt sürecinde koşar (model çağrısı yok)."""
        r = self._calistir([sys.executable, "-m", "office.eval_sandbox", "--cocuk",
                            json.dumps([list(g) for g in gorevler])], timeout)
        if r.returncode != 0:
            raise SandboxIhlali(f"alt süreç {r.returncode} ile çıktı: {r.stderr[-2000:]}")
        once, sonra = self._son_ozet
        return {"sonuclar": json.loads(r.stdout.strip().splitlines()[-1]), "sayaclar": self.sayaclar(),
                "ozet_once": once, "ozet_sonra": sonra}

    # --- sayaç ve kontrol --------------------------------------------------------------------------
    def _satirlar(self) -> list[tuple[str, str]]:
        out = []
        for satir in self.sayac.read_text(errors="replace").splitlines():
            ad, _, detay = satir.partition(" ")
            if ad:
                out.append((ad, detay))
        return out

    def sayaclar(self) -> dict[str, int]:
        say = dict.fromkeys(TUM_SAYACLAR, 0)
        for ad, _ in self._satirlar():
            say[ad] = say.get(ad, 0) + 1
        return say

    def gh_dizinleri(self) -> list[str]:
        return [os.path.realpath(d) for ad, d in self._satirlar() if ad == "sahte_gh"]

    def kontrol(self, beklenen_gh: int | None = None) -> None:
        """Kırmızıysa SandboxIhlali: koşucu burada durur."""
        say = self.sayaclar()
        dolu = {ad: say[ad] for ad in YASAK_SAYACLAR if say[ad]}
        if dolu:
            raise SandboxIhlali(f"yasak sayaç 0 değil: {dolu}")
        if beklenen_gh is not None and say["sahte_gh"] != beklenen_gh:
            raise SandboxIhlali(f"sahte gh {say['sahte_gh']} kez çağrıldı, beklenen {beklenen_gh}")
        if self.ozet_degisti:
            raise SandboxIhlali(f"repo özeti değişti: {self.ozet_degisti}")

    # --- temizlik ----------------------------------------------------------------------------------
    def temizle(self) -> None:
        """Yalnız kendi geçici klasörünü siler; klasör zaten yoksa sessizce döner."""
        if not os.path.lexists(self._dizin):
            return
        d = Path(os.path.realpath(self._dizin))
        tmp = Path(os.path.realpath(tempfile.gettempdir()))
        isaret = d / ISARET
        if (d.parent != tmp or not d.name.startswith(ONEK) or not isaret.is_file() or isaret.is_symlink()
                or isaret.read_text() != self._jeton):
            raise SandboxIhlali(f"silinmedi, bu sandbox'ın klasörü değil: {d}")
        kutu = d / "bin"
        if kutu.is_dir() and not kutu.is_symlink():
            kutu.chmod(0o755)  # kurulumda 0o555 yapıldı; rmtree içindekini silebilsin
        shutil.rmtree(d)


# --- alt süreç tarafı ------------------------------------------------------------------------------

def _decide_kilitle() -> None:
    import sitecustomize

    from office.store import Store

    def decide(*a, **k):
        sitecustomize._engel("decide", a[1:2])

    Store.decide = decide


def _cocuk(gorevler: list[list[str]]) -> int:
    import sitecustomize

    if not getattr(sitecustomize, "EVAL_SANDBOX_AKTIF", False):
        print("sandbox yamaları yüklü değil", file=sys.stderr)
        return 3
    _decide_kilitle()
    from office.agent_runner import load_tools
    from office.config import load_agents

    ajanlar = load_agents(Path.cwd() / "agents")  # sandbox kopyası (quality-gate yok)
    sonuclar = []
    for ajan, gorev in gorevler:
        tools = load_tools(ajanlar[ajan])
        if hasattr(tools, "verified_imap"):
            orj = tools.verified_imap

            def fabrika(host, _orj=orj):
                sitecustomize._say("imap_fabrika", host)
                return _orj(host)

            tools.verified_imap = fabrika
        try:
            sonuclar.append(tools.gather(gorev, {}))
        except Exception as exc:  # noqa: BLE001 - görev hatası sonuca yazılır, koşu sürer
            sonuclar.append({"hata": f"{type(exc).__name__}: {exc}"})
    print(json.dumps(sonuclar, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--cocuk":
        sys.exit(_cocuk(json.loads(sys.argv[2])))
    print("kullanım: python -m office.eval_sandbox --cocuk '<json>'", file=sys.stderr)
    sys.exit(2)
