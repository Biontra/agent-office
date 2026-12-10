from uuid import uuid4
from fastapi.testclient import TestClient
from ui.app import create_app


def test_google_replies_are_local_and_not_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")
    (tmp_path / "agents").mkdir()
    monkeypatch.setenv("OFFICE_GOOGLE_READ_ACCOUNT", "owner@example.invalid")
    seen = []

    def lookup(text):
        seen.append(text)
        return "Google'dan doğrudan okundu: Özel test başlığı"

    def no_model(*args, **kwargs):
        raise AssertionError("Google data must not be sent to the model")

    app = create_app(tmp_path, handler=no_model, load_env=False, google_read=lookup)
    payload = {"sentence": "bu hafta ne işim var", "chat_id": str(uuid4())}
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        blocked = client.post("/task", json=payload, headers={"X-Forwarded-For": "203.0.113.4"})
        assert blocked.status_code == 403 and not seen
        result = client.post("/task", json=payload)
    assert result.json()["text"] == "Google'dan doğrudan okundu: Özel test başlığı"
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json()["pending_approvals"] == []
    assert seen == [payload["sentence"]]
    assert b"Google'dan" not in (tmp_path / "memory/office.db").read_bytes()


def test_calendar_question_is_not_sent_to_video_or_model_when_old_attachment_remains(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")
    (tmp_path / "agents").mkdir()

    def read(sentence):
        assert sentence == "bu hafta takvimde ne var"
        return "Google Takvim · gerçek kaynak"

    def fail(*args, **kwargs):
        raise AssertionError("no model for this request")

    app = create_app(tmp_path, handler=fail, load_env=False, google_read=read)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        result = client.post("/task", json={"sentence":"bu hafta takvimde ne var",
                                           "chat_id":str(uuid4()), "attachment":"old-video-id"})
    assert result.json()["text"] == "Google Takvim · gerçek kaynak"


def test_agent_inventory_does_not_need_a_model(tmp_path, monkeypatch):
    from tests.test_secretary import make_office
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("OFFICE_GOOGLE_READ_ACCOUNT", raising=False)
    make_office(tmp_path, agents=("video-editor", "planner"))

    def fail(*args, **kwargs):
        raise AssertionError("no model for listing enabled agents")

    app = create_app(tmp_path, handler=fail, load_env=False)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        result = client.post("/task", json={"sentence": "ajanlar ne var", "chat_id":str(uuid4())})
    assert "Video kurgu" in result.json()["text"]
    assert "Takvim ve plan" in result.json()["text"]


def test_agenda_intent_tolerates_typing_errors_but_not_unrelated_requests(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    reader = GoogleReadOnly("owner@example.invalid")
    queried = []

    def fetch(*args):
        queried.append(args[args.index("--from") + 1][:10])
        return {"events": []}

    monkeypatch.setattr(reader, "_json", fetch)
    for sentence, expected in {
        "bu hafta takvimde ne va?": "2026-12-07",
        "bu haftaki planım ne": "2026-12-07",
        "haftalık programım nasıl görünüyor?": "2026-12-07",
        "bu hafta için bir çalışma planı yap": None,
        "bu hafta takvmde ne va?": "2026-12-07",
        "yarın takvmd e ne var": None,
        "bu hfta ne va?": None,
        "bu hfta takvimde neler var": "2026-12-07",
        "yarın takvimim nasl?": "2026-12-11",
        "bugn programım ne": "2026-12-10",
        "bu hafta takvimde ne var, toplantıyı sil": None,
        "yarın takvime sınav ekle": None,
        "bu hafta fizik dersinde ne işledik": None,
        "bu hafta ne var diye sormuyorum": None,
    }.items():
        queried.clear()
        assert bool(reader.respond(sentence)) == bool(expected), sentence
        assert queried == ([expected] if expected else [])


def test_short_personal_source_requests_use_only_the_live_source(tmp_path, monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))
    monkeypatch.delenv("COURSE_DIR", raising=False)
    monkeypatch.delenv("OFFICE_LOCAL_READ_REPOS", raising=False)
    monkeypatch.delenv("OFFICE_LOCAL_READ_COURSE_DIR", raising=False)
    reader = GoogleReadOnly("owner@example.invalid")
    seen = []

    def fetch(*args):
        seen.append(args)
        if args[0] == "calendar":
            assert "2026-12-11" in args[args.index("--from") + 1]
            return {"items": []}
        assert args[args.index("--max") + 1] == "1"
        return {"messages": [{"subject": "Gerçek test iletisi", "from": "Test"}]}

    monkeypatch.setattr(reader, "_json", fetch)
    for request in ("takvimde ne var", "ajandamda ne var", "bugün takvimimde neler var"):
        assert "Google Takvim" in reader.respond(request)
    for request in ("son mailim ne", "en son gelen e-posta hangisi?", "gelen son e-posta kimden geldi?", "son maili kim gönderdi?"):
        assert "Gerçek test iletisi" in reader.respond(request)
    assert "ders" in reader.respond("matematikte zincir kuralı sayfası kaç").lower()
    assert "bağlı değil" in reader.respond("kod repoları ne")
    before = list(seen)
    for request in ("takvime quiz ekle", "son mailime cevap yaz", "zincir kuralını anlat"):
        assert reader.respond(request) is None
    assert seen == before


def test_model_identity_reports_effective_configured_primary_without_calling_it(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("OFFICE_GOOGLE_READ_ACCOUNT", raising=False)
    (tmp_path / "office.yaml").write_text("secretary:\n  model: groq/openai/gpt-oss-120b\n")

    def fail(*args, **kwargs):
        raise AssertionError("the model is not a source for its own identity")

    app = create_app(tmp_path, handler=fail, load_env=False)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        for question in ("sen hangi ai sın", "hangi modeli kullanıyorsun?"):
            reply = client.post("/task", json={"sentence": question}).json()
            assert "groq/openai/gpt-oss-120b" in reply["text"]


def test_live_sources_do_not_use_sample_inbox_or_note_catalog(tmp_path, monkeypatch):
    from office.agent_runner import load_tools
    from office.config import load_agents

    monkeypatch.setenv("OFFICE_GOOGLE_READ_ACCOUNT", "owner@example.invalid")
    monkeypatch.delenv("COURSE_DIR", raising=False)
    agents = load_agents("agents", skipped=[])
    mail = load_tools(agents["inbox"]).gather("maillerimi incele", {"env": {}, "office_dir": tmp_path})
    notes = load_tools(agents["course-librarian"]).gather("notlardan bak", {})
    assert mail["_skip_model"] == "1" and "canlı Gmail" in mail["_metin"]
    assert notes["_skip_model"] == "1" and "bağlı değil" in notes["_metin"]


def test_local_course_reads_only_connected_files(tmp_path, monkeypatch):
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setenv("OFFICE_LOCAL_READ_COURSE_DIR", str(tmp_path))
    (tmp_path / "Notlar.txt").write_text("Giriş\fZincir kuralı bileşke türevi içindir.\fİntegral", encoding="utf-8")
    reply = GoogleReadOnly("owner@example.invalid").respond("notlarımda zincir kuralı hangi sayfada?")
    assert "Notlar.txt, s. 2" in reply
    assert "İntegral" not in reply


def test_afternoon_followup_reuses_date_not_private_event_text(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))
    g = GoogleReadOnly("owner@example.invalid")
    seen = []

    def fake(*args):
        seen.append(args[args.index("--from") + 1])
        def event(label, h, e):
            return {"summary":label, "start":{"dateTime":f"2026-12-12T{h}:00:00+03:00"},
                    "end":{"dateTime":f"2026-12-12T{e}:00:00+03:00"}}
        return {"items": [event("Sabah etkinliği", "09", "10"), event("Öğleden sonraki etkinlik", "14", "15")]}

    monkeypatch.setattr(g, "_json", fake)
    assert "Sabah etkinliği" in g.respond_chat("one", "yarın takvimimde neler var")
    assert g.respond_chat("two", "peki öğleden sonra") is None
    follow = g.respond_chat("one", "peki öğleden sonra")
    assert "öğleden sonra" in follow and "Sabah etkinliği" not in follow
    assert "Öğleden sonraki etkinlik" in follow and all(t.startswith("2026-12-12") for t in seen)
    assert g.respond_chat("one", "farklı bir konu") is None
    assert g.respond_chat("one", "peki öğleden sonra") is None


def test_local_repo_inventory_variations_do_not_run_a_model(monkeypatch):
    from office.google_readonly import GoogleReadOnly
    g = GoogleReadOnly("owner@example.invalid")
    monkeypatch.setattr(g, "_repos", lambda: "Gerçek yerel repo listesi")
    for q in ("hangi repolar bağlı", "şu mac'te hangi repolar bağlı", "yerel git depolarını listele"):
        assert g.respond(q) == "Gerçek yerel repo listesi"
    assert g.respond("bu repoyu sil") is None


def test_live_week_question_uses_only_the_requested_official_sheet(tmp_path, monkeypatch):
    from office.google_readonly import GoogleReadOnly
    monkeypatch.setenv("OFFICE_LOCAL_READ_WEEK_DIR", str(tmp_path))
    (tmp_path/"NEXA_Week_6_Tasks.txt").write_text(
        "ARA TESLİM ÇAR 09.12\nTESLİM CUMA 11.12 · 18.00\nSUNUM PAZAR 13.12 · 19.00")
    (tmp_path/"NEXA_Week_7_Tasks.txt").write_text("TESLİM CUMA 18.12 · 20.00")
    g = GoogleReadOnly("owner@example.invalid")
    answer = g.respond("NEXA hafta 6 teslimi ve sunumu hangi tarihte?")
    assert "11.12" in answer and "13.12" in answer and "18.12" not in answer
    assert "18:00" in answer and "19:00" in answer
    assert "bulamadım" in g.respond("NEXA hafta 8 teslimi ne zaman?")


def test_subject_noun_before_notlar_does_not_become_part_of_the_phrase(tmp_path, monkeypatch):
    from office.google_readonly import GoogleReadOnly
    monkeypatch.setenv("OFFICE_LOCAL_READ_COURSE_DIR", str(tmp_path))
    (tmp_path/"Ders.txt").write_text("Giriş\fZincir kuralı bileşke fonksiyon içindir.")
    assert "Ders.txt, s. 2" in GoogleReadOnly("owner@example.invalid").respond(
        "matematik notlarımda zincir kuralı hangi sayfada")


def test_typo_filters_and_source_terms_work_without_model(tmp_path, monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    p = tmp_path / "NEXA_Week_6_Tasks.txt"
    p.write_text("TESLİM CUMA 11.12 · 18.00\nSUNUM PAZAR 13.12 · 19.00")
    (tmp_path / "Ders.txt").write_text("Giriş\fZincir kuralı bileşke fonksiyon için kullanılır.")
    monkeypatch.setenv("OFFICE_LOCAL_READ_WEEK_DIR", str(tmp_path))
    monkeypatch.setenv("OFFICE_LOCAL_READ_COURSE_DIR", str(tmp_path))
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026,12,11))
    g = GoogleReadOnly("owner@example.invalid")
    monkeypatch.setattr(g, "_repos", lambda: "Yerel repo listesi")
    def fake(*args):
        if args[0] == "gmail":
            assert args[args.index("--max") + 1] == "1"
            return {"messages":[{"subject":"örnek","from":"test","body":"ASLA GÖSTERME"}]}
        return {"items":[]}
    monkeypatch.setattr(g, "_json", fake)
    for query,want in [
        ("yarın takvmde ne vr, sadce ögleden sonrayı yaz", "12.12, öğleden sonra"),
        ("bugün takvimde ne var sadece sabahı söyle", "11.12, sabah"),
        ("en son gelen epstayı acma, kimden gelmis ve konu ne?", "Gmail · son e-posta"),
        ("mat notlarmda zincir kurali geçiyo mu? sayfa nosu ve dosya adi yeter", "Ders.txt, s. 2"),
        ("bu pcde kaytlı git depolarını say, klasör adreslerini dökme", "Yerel repo listesi"),
        ("Nexa 6. hafta sunm ne zamn, teslmden kaç gun sonra? ikisinin saatini de ayir", "2 gün sonra"),
    ]:
        reply = g.respond(query)
        assert reply and want in reply and "ASLA GÖSTERME" not in reply, (query,reply)
    assert g.respond("yarın takvmde etkinlik ekle") is None


def test_named_missing_recording_does_not_choose_another_or_call_model(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.delenv("RECORDINGS_DIR", raising=False)
    (tmp_path / "office.yaml").write_text("{}")

    def fail(*args, **kwargs):
        raise AssertionError("Missing recordings do not go to the model")

    app = create_app(tmp_path, handler=fail, load_env=False)
    with TestClient(app, base_url="http://localhost") as client:
        r = client.post("/task", json={"sentence":"olmayan-ders-42.wav kaydını yazya çevir; baska bi kaydı sakın kullanma"})
    assert r.status_code == 200
    assert "olmayan-ders-42.wav" in r.json()["text"] and "bulamadım" in r.json()["text"]
    assert not r.json()["artifacts"]


def test_plain_typos_route_with_equivalent_calendar_words_and_honor_time_bounds(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026,12,11))
    g=GoogleReadOnly("owner@example.invalid")
    def fake(*args):
        if args[0]=="gmail":
            assert args[args.index("--max") + 1]=="1"
            return {"messages":[{"subject":"örnek","from":"test"}]}
        def event(name,h,e):
            return {"summary":name,"start":{"dateTime":f"2026-12-11T{h}:00:00+03:00"},"end":{"dateTime":f"2026-12-11T{e}:00:00+03:00"}}
        return {"items":[event("Öğleden sonraki iş","14","15"),event("Akşamki iş","21","22")]}
    monkeypatch.setattr(g,"_json",fake)
    monkeypatch.setattr(g,"_repos",lambda:"Yerel repo listesi")
    evening=g.respond("bugun takvmimde neler vr sadece aksami goster") or ""
    assert "Akşamki iş" in evening and "Öğleden sonraki iş" not in evening
    afternoon=g.respond("bugun takvmimde ne vr sadce ogleden sonrayi soyle") or ""
    assert "Öğleden sonraki iş" in afternoon and "Akşamki iş" not in afternoon
    assert (g.respond("en yeni epostanin gonderenini yaz icerigi acma") or "").startswith("Gmail · son e-posta")
    assert g.respond("hangi git repolari bagli alakasiz klasorleri sayma")=="Yerel repo listesi"


def test_calendar_filter_can_come_before_question_without_punctuation(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))
    reader = GoogleReadOnly("owner@example.invalid")
    days = []

    def fake(*args):
        days.append(args[args.index("--from") + 1][:10])
        return {"items": [
            {"summary": "Sabah dersi", "start": {"dateTime": "2026-12-12T09:00:00+03:00"}},
            {"summary": "Öğleden sonra dersi", "start": {"dateTime": "2026-12-12T14:00:00+03:00"}},
        ]}

    monkeypatch.setattr(reader, "_json", fake)
    for q in ("yarna ogleden sora takvmde ne cikiyo sabahi bosver",
              "yarın sadece öğleden sonra programım nasıl",
              "yarin takvmde ne var sadece ogleden sonrasi"):
        response = reader.respond(q)
        assert response and "Öğleden sonra dersi" in response and "Sabah dersi" not in response, q

    assert reader.respond("yarın sabah takvimde ne var öğleden sonrayı da yaz") is None
    from office.google_readonly import _agenda_selection
    assert _agenda_selection("yarin ogleden sonra takvimde ne var sonra son maili ozetle") == (None, None)
    assert reader.respond("yarın öğleden sonra takvimde ne var toplantıyı sil") is None
    assert days == ["2026-12-12"] * 3


def test_course_page_lookup_separates_topic_from_output_format(tmp_path, monkeypatch):
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setenv("OFFICE_LOCAL_READ_COURSE_DIR", str(tmp_path))
    (tmp_path / "Hafta.txt").write_text("Giriş\fZincir kuralı bileşke fonksiyonda kullanılır.\fİntegral")
    reader = GoogleReadOnly("owner@example.invalid")
    for q in ("mat notlarmda zincir kurali nerde sayfa no yeter",
              "ders notlarımda zincir kuralı nerede sadece sayfa numarasını yaz",
              "zincir kuralı sayfa numarası kaç"):
        response = reader.respond(q)
        assert response and "Hafta.txt, s. 2" in response, q
    assert reader.respond("sayfa notları hakkında çalışma planı hazırla") is None
    assert reader.respond("zincir kuralını anlat ve örnek çöz") is None


def test_compound_class_and_mail_reads_both_without_guessing(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 10))
    reader = GoogleReadOnly("owner@example.invalid")
    calls = []
    subject = ["Due on Sunday, 13 December 2026, 12:00 AM: QUIZ 8"]

    def fetch(*args):
        calls.append(args)
        if args[0] == "calendar":
            def evt(title, stamp, **extra):
                return {"summary": title, "start": {"dateTime": stamp}, **extra}
            return {"items": [
                evt("Fizik I (FENS111)", "2026-12-11T14:00:00+03:00"),
                evt("İPTAL · Tarih (KHAS103)", "2026-12-11T08:00:00+03:00"),
                evt("Hazırlık hatırlatması", "2026-12-11T08:30:00+03:00"),
                evt("Lineer Cebir (FENS105)", "2026-12-11T09:00:00+03:00"),
            ]}
        assert args == ("gmail", "messages", "search", "in:inbox", "--max", "1")
        return {"messages": [{"subject": subject[0], "date": "2026-12-10"}]}

    monkeypatch.setattr(reader, "_json", fetch)
    for q in (
        "yrn ilk dersimi bul sonra son mailden bi teslim varsa tarihle karsilastr",
        "en yeni epostadaki son teslim tarihi bugünkü ilk dersimden önce mi sonra mı",
    ):
        if q.startswith("en yeni"):
            monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))
        reply = reader.respond(q)
        assert "09:00" in reply and "Lineer Cebir" in reply
        assert "13.12.2026" in reply and "2 gün sonra" in reply
        assert "Hatırlatma" not in reply and "Fizik" not in reply
    subject[0] = "Kulüp toplantısı 13 Aralık 2026"
    reply = reader.respond("bugun ilk dersimle son maildeki teslim tarihini kiyasla")
    assert "Lineer Cebir" in reply and "doğrulanabilir" in reply and "13.12" not in reply
    assert [c[0] for c in calls] == ["calendar", "gmail"] * 3
    assert reader.respond("yarın ilk dersimi bul son maili de sil") is None


def test_deadlines_are_explicit_and_must_not_conflict():
    from datetime import date
    from office.class_mail_compare import deadline_days

    assert deadline_days("Teslim tarihi: 12 Aralık 2026") == {date(2026, 12, 12)}
    assert deadline_days("Son teslim 2026-12-14") == {date(2026, 12, 14)}
    assert deadline_days("Toplantı 12.12.2026") == set()
    assert deadline_days("Teslim tarihi: 13 Aralık") == set()
    assert deadline_days("Teslim tarihi: 31.02.2026") == set()
    assert deadline_days("Teslim 13.12.2026\nTeslim 14.12.2026") == {date(2026, 12, 13), date(2026, 12, 14)}


def test_class_compare_only_reads_latest_body_and_keeps_result_private(tmp_path, monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))
    (tmp_path / "office.yaml").write_text("{}")
    (tmp_path / "agents").mkdir()
    reader = GoogleReadOnly("owner@example.invalid")
    calls = []

    def fetch(*args):
        calls.append(args)
        if args[0] == "calendar":
            return {"items": [{"summary": "Ders: Matematik", "start": {"dateTime": "2026-12-11T09:00:00+03:00"}}]}
        if args[1] == "messages":
            return {"messages": [{"id": "eabc12345", "subject": "Ders duyurusu"}]}
        assert args == ("gmail", "get", "eabc12345", "--format", "full")
        return {"body": "Özel metin dışarı çıkmaz.\nSon teslim: 11.12.2026\n> Teslim: 01.01.2027"}

    def no_model(*args, **kwargs):
        raise AssertionError("the compare must not call a model")

    monkeypatch.setattr(reader, "_json", fetch)
    app = create_app(tmp_path, handler=no_model, load_env=False, google_read=reader.respond)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        result = client.post("/task", json={"sentence": "ilk dersimle en son maildeki teslim aynı gün mü bugun"})
        assert result.headers["Cache-Control"] == "no-store"
    answer = result.json()["text"]
    assert "aynı gün" in answer and "metninde" in answer
    assert "Özel metin" not in answer and "01.01" not in answer
    assert len(calls) == 3 and calls[1][-2:] == ("--max", "1")
    assert b"Ders: Matematik" not in (tmp_path / "memory/office.db").read_bytes()


def test_local_latest_commit_uses_only_named_configured_checkout(tmp_path, monkeypatch):
    import subprocess
    from office.google_readonly import GoogleReadOnly

    repo = tmp_path / "agent-office"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
    git("init", "-q")
    (repo / "a.txt").write_text("original")
    git("add", "a.txt")
    head = git("-c", "user.name=Testing", "-c", "user.email=test@example.invalid", "commit", "-qm", "Improve particle labels")
    before = git("status", "--porcelain")
    monkeypatch.setenv("OFFICE_LOCAL_READ_REPOS", str(repo))
    reader = GoogleReadOnly("owner@example.invalid")
    for q in ("agent office deposunda en son commit hangi dosyalara dokunmus sadece dosya adlarini ve kisa sebebini yaz degisiklik yapma",
              "son committe hangi dosyalar değişmiş agent office"):
        reply = reader.respond(q)
        assert reply and "a.txt" in reply and "Improve particle labels" in reply and str(tmp_path) not in reply, q
    assert git("status", "--porcelain") == before
    assert "bağlı" in reader.respond("olmayan repo son commit hangi dosyalar")
    assert reader.respond("agent office son committe hangi dosyalar değişmiş sonra bunları sil") is None


def test_local_course_finds_definition_in_subject_folder_without_guessing(tmp_path, monkeypatch):
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setenv("OFFICE_LOCAL_READ_COURSE_DIR", str(tmp_path))
    mat = tmp_path / "Mat 1"
    mat.mkdir()
    (mat / "Türev ve Tanım.txt").write_text(
        "Limit ve türev, program özeti.\fTürevin limit tanımı: türev fark oranının limitidir.")
    (tmp_path / "Gündem.txt").write_text("Sabah limit var. " * 80 + "türev tanımı başka konu")
    reader = GoogleReadOnly("owner@example.invalid")
    for q in ("derse girerken gostericem bana kendi notlarimdan limitin turev tanimina donustugu sayfayi bul sontan yazma",
              "bizim notlarda limit kullanılarak türevin tanımlandığı sayfayı bul"):
        reply = reader.respond(q)
        assert reply and "Türev ve Tanım.txt, s. 2" in reply and "Gündem.txt" not in reply, q


def test_agenda_handles_split_day_words_and_conversational_order(monkeypatch):
    from datetime import date
    from office.google_readonly import GoogleReadOnly

    monkeypatch.setattr("office.daily_chat.istanbul_today", lambda: date(2026, 12, 11))
    reader = GoogleReadOnly("owner@example.invalid")
    queried = []

    def fake(*args):
        queried.append(args[args.index("--from") + 1][:10])
        return {"items": []}

    monkeypatch.setattr(reader, "_json", fake)
    for q in ("bu gün takvimde ne var", "takvimimde bugün neler var",
              "bi bak bu gün takvimim nasıl", "bu gün takvime baksana ne var",
              "bu gün takvimde ne var sadece akşamı yaz"):
        assert "Google Takvim" in (reader.respond(q) or ""), q
    for q in ("bu gün takvime sınav ekle", "bu gün takvimde mi çalışıyor",
              "bu gün takvimde ne var diye sormuyorum", "bu gün ders planı yaz"):
        assert reader.respond(q) is None, q
    assert queried == ["2026-12-11"] * 5


def test_live_mac_model_profile_does_not_fall_back_to_sample_calendar_or_spending(monkeypatch):
    from office.agent_runner import load_tools
    from office.config import load_agents

    monkeypatch.setenv("OFFICE_GOOGLE_READ_ACCOUNT", "owner@example.invalid")
    monkeypatch.setenv("OFFICE_SHARED_GEMINI_MODEL", "gemini/gemini-flash-lite-latest")
    agents = load_agents("agents", skipped=[])
    calendar = load_tools(agents["planner"]).gather("takvime bak", {"env": {}})
    expenses = load_tools(agents["subscriptions"]).gather("harcamamı özetle", {"env": {}})
    assert calendar["_skip_model"] == expenses["_skip_model"] == "1"
    assert "gerçek takvim" in calendar["_metin"] and "elle" in expenses["_metin"]
    assert "veri_kaynagi" not in expenses
