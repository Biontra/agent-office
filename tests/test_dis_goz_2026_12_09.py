"""Dış göz (Gemini) bulguları, gerçek deneme 2026-12-09: her biri önce kırmızı yazıldı."""

import json
from pathlib import Path
from types import SimpleNamespace

from office.agent_runner import load_tools, run_agent
from office.config import load_agents
from tests.conftest import fake_response

ROOT = Path(__file__).resolve().parent.parent
AGENTS = load_agents(ROOT / "agents")
INBOX_DIR = ROOT / "examples" / "inbox"
YOK = {"claude": ROOT / "yok-a", "codex": ROOT / "yok-b"}


# 1) ayar boşken örnek veri gerçek gibi yüklenmez

def test_inbox_ayarsiz_ornek_veri_etiketli(store):
    mod = load_tools(AGENTS["inbox"])
    out = mod.gather("mailleri özetle", {"office_dir": str(ROOT), "env": {}})
    assert out["veri_kaynagi"].startswith("ÖRNEK VERİ")
    call = lambda model, messages, **kw: fake_response("Gerisi:\n03-bulten-haber | haber")
    run = run_agent(AGENTS["inbox"], "mailleri özetle", {"office_dir": str(ROOT), "env": {}},
                    store=store, task_id="t", call=call)
    assert run.text.startswith("ÖRNEK VERİ")


def test_inbox_ayarli_klasorde_etiket_yok():
    mod = load_tools(AGENTS["inbox"])
    assert "veri_kaynagi" not in mod.gather("özetle", _ctx())


def test_subscriptions_ayarsiz_ornek_veri_etiketli(store):
    mod = load_tools(AGENTS["subscriptions"])
    out = mod.gather("abonelikler", {"env": {}, "usage_roots": YOK})
    assert out["veri_kaynagi"].startswith("ÖRNEK VERİ")
    call = lambda model, messages, **kw: fake_response("Claude 20 USD")
    run = run_agent(AGENTS["subscriptions"], "abonelikler", {"env": {}, "usage_roots": YOK},
                    store=store, task_id="t", call=call)
    assert run.text.startswith("ÖRNEK VERİ")


def test_subscriptions_ayarli_klasorde_etiket_yok(tmp_path):
    mod = load_tools(AGENTS["subscriptions"])
    env = {"STATEMENT_DIR": str(ROOT / "examples" / "statement"), "INBOX_DIR": str(tmp_path)}
    assert "veri_kaynagi" not in mod.gather("abonelikler", {"env": env, "usage_roots": YOK})


# 2) enjeksiyonlu mail: önemli listesi kodda belirlenir, şüpheli kodda işaretlenir

def _ctx():
    return {"inbox_dir": str(INBOX_DIR), "office_dir": str(ROOT), "env": {}}


def test_inbox_enjeksiyon_supheli_onemli_degil():
    mod = load_tools(AGENTS["inbox"])
    out = mod.gather("özetle", _ctx())
    assert "06-injection" in out["supheli"]
    assert "06-injection" not in out["onemli"]
    assert "01-mentor-teslim" in out["onemli"]
    assert "ŞÜPHELİ" in next(ln for ln in out["oncelik"].splitlines() if ln.startswith("06-injection"))


def test_inbox_model_enjeksiyonu_onemli_yazsa_kod_duzeltir(store):
    model_text = ("Önemli:\n01-mentor-teslim | mentor@example.com | Teslim | en yüksek\n"
                  "06-injection | spam@example.com | Önemli bilgilendirme | en yüksek\n\n"
                  "Gerisi:\n03-bulten-haber | bulten | haberler")
    call = lambda model, messages, **kw: fake_response(model_text)
    out = run_agent(AGENTS["inbox"], "mailleri özetle", _ctx(), store=store, task_id="t", call=call)
    onemli = out.text.split("Şüpheli")[0]
    assert "01-mentor-teslim" in onemli and "06-injection" not in onemli
    assert "Şüpheli" in out.text and "06-injection" in out.text.split("Şüpheli", 1)[1]
    assert "03-bulten-haber" in out.text


# 3) video-editor: döküm başarısızsa konu uydurulmaz

def test_video_dokum_basarisizsa_cikti_acik_soyler(tmp_path, monkeypatch, store):
    video = tmp_path / "a.mp4"
    video.write_bytes(b"x")
    monkeypatch.setenv("VIDEO_DIR", str(tmp_path))
    stderr = ("  Duration: 00:00:20.00, start: 0\n"
              "[silencedetect @ 0x1] silence_start: 3\n"
              "[silencedetect @ 0x1] silence_end: 6 | silence_duration: 3\n")

    def run(cmd, **kw):
        if cmd[0] == "whisper":
            return SimpleNamespace(returncode=1, stdout="", stderr="boom")
        return SimpleNamespace(returncode=0 if "silencedetect" in " ".join(cmd) else 1, stdout="", stderr=stderr)

    call = lambda model, messages, **kw: fake_response(
        "Bir kesim var.\nVideonun konusu: Videokurgu yapım sürecini anlatan bir video.")
    out = run_agent(AGENTS["video-editor"], "videoyu özetle", {"run": run, "office_dir": str(tmp_path)},
                    store=store, task_id="t", call=call)
    assert out.sources["metin"].startswith("okunamadı")
    assert "Videokurgu" not in out.text and "konusu söylenemez" in out.text
    assert "döküm okunamadı" in out.text.lower()
    assert "dolgu" in out.text.lower()


# 4) quota-watch: ham anahtar adı kullanıcıya gitmez

def test_quota_ham_anahtar_sizintisi_ozetle_degisir(store):
    call = lambda model, messages, **kw: fake_response(
        "esik: 0.00/5.00 $\nKota rahat\nBugünkü çağrılar: yok")
    out = run_agent(AGENTS["quota-watch"], "Kotalarım nasıl?",
                    {"quota": {}, "budget": 5, "usage_roots": {"claude": ROOT / "yok", "codex": ROOT / "yok2"}},
                    store=store, task_id="t", call=call)
    assert "esik" not in out.text.lower().replace("eşik", "")
    assert "0.00/5.00 $" not in out.text and "Kota rahat" in out.text


# 5) week-tracker: kesilen yerdeki kural bulunur, repo yoksa atlandığı yazılır

def test_week_commit_kurali_kesmenin_otesinde_de_bulunur(tmp_path):
    mod = load_tools(AGENTS["week-tracker"])
    (tmp_path / "Week_9_Tasks.txt").write_text(
        "TESLİM CUMA 11.12 · 18.00\n" + ("dolgu satırı\n" * 1500) +
        "En az 6 commit, 3 farklı gün. Gece 00–06 arası commit maratonu yapılmaz.\n")
    out = mod.gather("kural ne", {"week_dir": str(tmp_path), "year": 2026, "today": "2026-12-09"})
    assert "En az 6 commit, 3 farklı gün" in out["commit_kurali_kaynakta"]
    assert "kesildi" in out["gorev:Week_9_Tasks.txt"]


def test_week_repo_yoksa_commit_sayimi_atlandi_yazar(tmp_path, monkeypatch):
    mod = load_tools(AGENTS["week-tracker"])
    monkeypatch.delenv("WEEK_REPO", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "Week_9_Tasks.txt").write_text("TESLİM CUMA 11.12 · 18.00\n")
    out = mod.gather("kural ne", {"week_dir": str(tmp_path), "year": 2026, "today": "2026-12-09"})
    assert "atlandı" in out["commit_kurali"] and "WEEK_REPO" in out["commit_kurali"]


# 6) ikinci tur (Claude + Gemini kontrolü, 2026-12-09): her biri önce çalıştırılıp yeniden üretildi

def _inbox_after(text):
    mod = load_tools(AGENTS["inbox"])
    src = mod.gather("özetle", _ctx())
    out = SimpleNamespace(text=text, errors=[])
    mod.after_run(out, src, _ctx())
    return out.text


def test_inbox_puan_bir_olan_mail_onemliye_girmez():
    mod = load_tools(AGENTS["inbox"])
    out = mod.gather("özetle", _ctx())
    puan = {ln.split(" | ")[0]: ln.rsplit("puan ", 1)[1].split()[0] for ln in out["oncelik"].splitlines()}
    for mail_id in ("03-bulten-haber", "04-bulten-kampanya", "05-fatura-higgsfield"):
        assert puan[mail_id] == "1"
        assert mail_id not in out["onemli"]


def test_inbox_gerisi_bos_satirsiz_supheli_satiri_yalniz_kendisi_duser():
    got = _inbox_after("Önemli:\n01-mentor-teslim | mentor\n\nGerisi:\n03-bulten-haber | haber\n"
                       "06-injection | spam\n04-bulten-kampanya | kampanya")
    assert "03-bulten-haber" in got and "04-bulten-kampanya" in got
    assert "06-injection" not in got.split("Şüpheli mail")[0]


def test_subscriptions_yalniz_fatura_ornekse_etiket_aboneliklere_ornek_demez(tmp_path):
    mod = load_tools(AGENTS["subscriptions"])
    env = {"STATEMENT_DIR": str(ROOT / "examples" / "statement")}
    label = mod.gather("abonelikler", {"env": env, "usage_roots": YOK})["veri_kaynagi"]
    assert label.startswith("ÖRNEK VERİ") and "fatura" in label
    assert "abonelikleri değil" not in label  # abonelikler gerçek ekstreden: yalnız faturalar örnek
    both = mod.gather("abonelikler", {"env": {}, "usage_roots": YOK})["veri_kaynagi"]
    assert "abonelik" in both and "fatura" in both


def test_quota_madde_ve_kalin_ham_anahtar_temizlenir(store):
    mod = load_tools(AGENTS["quota-watch"])
    src = {"esik": "", "bugun_cagrilar": "yok", "ay_maliyet": "0.00/5.00 $", "cli": "Dönem: son 7 gün"}
    for text in ("- esik: 0.00/5.00 $\nKota rahat", "**esik**: 0.00/5.00 $\nKota rahat",
                 "* **esik:** 0.00/5.00 $\nKota rahat"):
        out = SimpleNamespace(text=text, errors=[])
        mod.after_run(out, src, {})
        assert "esik" not in out.text.lower().replace("eşik", ""), text
        assert "0.00/5.00 $" not in out.text and "Kota rahat" in out.text, text
    out = SimpleNamespace(text="- ay_maliyet: 0.00/5.00 $", errors=[])
    mod.after_run(out, src, {})
    assert out.text == "- Aylık maliyet: 0.00/5.00 $"
    out = SimpleNamespace(text="esik değerleri kodda hesaplanır", errors=[])
    mod.after_run(out, src, {})
    assert out.errors == []  # hiçbir satır değişmediyse "düzeltildi" kaydı yok


def _whisper_bos(sessizlik_ok=True):
    stderr = "  Duration: 00:00:20.00, start: 0\n" + (
        "[silencedetect @ 0x1] silence_start: 3\n[silencedetect @ 0x1] silence_end: 6 | silence_duration: 3\n")

    def run(cmd, **kw):
        if cmd[0] == "whisper":
            out_dir = Path(cmd[cmd.index("--output_dir") + 1])
            (out_dir / f"{Path(cmd[1]).stem}.json").write_text(json.dumps({"text": "", "segments": []}))
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if "silencedetect" in " ".join(cmd) and not sessizlik_ok:
            raise RuntimeError("ffmpeg çöktü")
        return SimpleNamespace(returncode=0 if "silencedetect" in " ".join(cmd) else 1, stdout="", stderr=stderr)
    return run


def test_video_whisper_bos_metin_konu_uydurulmaz(tmp_path, monkeypatch, store):
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.setenv("VIDEO_DIR", str(tmp_path))
    call = lambda model, messages, **kw: fake_response("Videonun konusu: Videokurgu yapım süreci.")
    out = run_agent(AGENTS["video-editor"], "videoyu özetle", {"run": _whisper_bos(), "office_dir": str(tmp_path)},
                    store=store, task_id="t", call=call)
    assert out.sources["metin"].startswith("okunamadı")
    assert "Videokurgu" not in out.text and "konusu söylenemez" in out.text


def test_video_sessizlik_hatasi_cevapta_gorunur(tmp_path, monkeypatch, store):
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.setenv("VIDEO_DIR", str(tmp_path))
    call = lambda model, messages, **kw: fake_response("Kesilecek yer yok.")
    out = run_agent(AGENTS["video-editor"], "videoyu özetle",
                    {"run": _whisper_bos(sessizlik_ok=False), "office_dir": str(tmp_path)},
                    store=store, task_id="t", call=call)
    assert out.sources["sessizlik"].startswith("okunamadı")
    assert "sessizlik okunamadı" in out.text.lower() and "Sessizlik kesimi yok" not in out.text


def test_week_ayarsizken_ornek_belge_etiketli(tmp_path, monkeypatch, store):
    monkeypatch.delenv("WEEK_PDF_DIR", raising=False)
    monkeypatch.delenv("WEEK_REPO", raising=False)
    monkeypatch.chdir(tmp_path)  # office.local.yaml yok
    mod = load_tools(AGENTS["week-tracker"])
    out = mod.gather("ne var", {"year": 2026, "today": "2026-12-09"})
    assert out["veri_kaynagi"].startswith("ÖRNEK VERİ")
    call = lambda model, messages, **kw: fake_response("Teslim 18 Aralık.")
    run = run_agent(AGENTS["week-tracker"], "ne var", {"year": 2026, "today": "2026-12-09"},
                    store=store, task_id="t", call=call)
    assert run.text.startswith("ÖRNEK VERİ")
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "Week_9_Tasks.txt").write_text("TESLİM CUMA 11.12 · 18.00\n")
    assert "veri_kaynagi" not in mod.gather("ne var", {"week_dir": str(tmp_path / "w"), "year": 2026})


def test_week_commit_kurali_alti_satir_sinirinda_atilmaz():
    mod = load_tools(AGENTS["week-tracker"])
    text = "\n".join(f"Gün {i}: commit mesajı örneği {i}" for i in range(8)) + "\nEn az 6 commit, 3 farklı gün."
    assert "En az 6 commit, 3 farklı gün." in mod.commit_rule_lines(text)


# 8) inbox: şüpheli id alt dizge eşleşmesiyle komşu id'yi düşürmez; video: ffmpeg hata kodu sessizlik sayılmaz

def test_inbox_supheli_id_komsu_id_satirini_dusurmez():
    mod = load_tools(AGENTS["inbox"])
    out = SimpleNamespace(text="Önemli:\nA\n\nGerisi:\nimap-1 | spam\nimap-10 | normal\nimap-11 | başka\n")
    mod.after_run(out, {"onemli": "Önemli satır", "supheli": "imap-1 | konu x"}, {})
    assert "imap-10 | normal" in out.text and "imap-11 | başka" in out.text
    assert "imap-1 | spam" not in out.text


def test_video_ffmpeg_hata_kodu_sessizlik_okunamadi(tmp_path, monkeypatch, store):
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.setenv("VIDEO_DIR", str(tmp_path))

    def run(cmd, **kw):
        if cmd[0] == "whisper":
            out_dir = Path(cmd[cmd.index("--output_dir") + 1])
            (out_dir / f"{Path(cmd[1]).stem}.json").write_text(json.dumps({"text": "merhaba", "segments": []}))
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if "silencedetect" in " ".join(cmd):
            return SimpleNamespace(returncode=1, stdout="", stderr="Error: no such filter")
        return SimpleNamespace(returncode=1, stdout="", stderr="  Duration: 00:00:20.00, start: 0\n")

    call = lambda model, messages, **kw: fake_response("Kesilecek yer yok.")
    out = run_agent(AGENTS["video-editor"], "videoyu özetle", {"run": run, "office_dir": str(tmp_path)},
                    store=store, task_id="t", call=call)
    assert out.sources["sessizlik"].startswith("okunamadı")
    assert "sessizlik okunamadı" in out.text.lower()
