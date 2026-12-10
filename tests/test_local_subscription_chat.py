from uuid import uuid4

from fastapi.testclient import TestClient

from ui.app import create_app


def test_live_subscription_write_is_local_confirmed_and_not_a_payment(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")

    def no_model(*args, **kwargs):
        raise AssertionError("a model must not see local finance data")

    def request(c, sentence, chat):
        r = c.post("/task", json={"sentence": sentence, "chat_id": chat})
        assert r.status_code == 200
        return r.json()

    def client():
        return TestClient(create_app(tmp_path, handler=no_model, load_env=False,
                                     google_read=lambda _: None),
                          base_url="http://localhost", client=("127.0.0.1", 50000))

    chat, other = str(uuid4()), str(uuid4())
    with client() as c:
        assert "kaydı yok" in request(c, "aboneliklerim ne durumda", chat)["text"]
        for bad in ("-120", "1.200", "12000,000"):
            assert "Kayıt hazırlamadım" in request(c, f"Claude için {bad} dolar verdim aboneliklere ekle", chat)["text"]
        r = request(c, "bu ay claude a 120 dolar verdim bunu abonliklere ekle", chat)
        assert r["sensitive"] and "120 USD" in r["text"] and "henüz kaydetmedim" in r["text"]
        assert "bulamadım" in request(c, "abonelik kaydını onayla", other)["text"]
        assert "kaydı yok" in request(c, "bu ay aboneliklere ne verdim?", other)["text"]
        assert "Kaydettim" in request(c, "abonelik kaydını onayla", chat)["text"]
    with client() as c:
        read = request(c, "abonelik harcamalarımı göster", chat)
        assert "Claude" in read["text"] and "USD" in read["text"] and "ekstre bağlı değil" in read["text"]
        assert "zaten kayıtlı" in request(c, "bu ay Claude için 120 USD ödedim, aboneliklere ekle", chat)["text"]


def test_visible_confirmation_cannot_apply_a_replaced_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    (tmp_path / "office.yaml").write_text("{}")

    def no_model(*args, **kwargs):
        raise AssertionError("local subscription writes do not call a model")

    chat = str(uuid4())
    with TestClient(create_app(tmp_path, handler=no_model, load_env=False, google_read=lambda _: None),
                    base_url="http://localhost", client=("127.0.0.1", 50000)) as c:
        def ask(sentence, **extra):
            return c.post("/task", json={"sentence": sentence, "chat_id": chat, **extra}).json()
        old = ask("Claude’a $120 ödedim, aboneliğe yaz")
        new = ask("Claude’a 125$ ödedim, aboneliğe yaz")
        assert "120 USD" in old["text"] and "125 USD" in new["text"]
        assert old["subscription_draft"] != new["subscription_draft"]
        denied = ask("abonelik kaydını onayla", subscription_draft=old["subscription_draft"])
        assert "eski" in denied["text"] and "kaydı yok" in ask("aboneliklerim ne durumda")["text"]
        ok = ask("abonelik kaydını onayla", subscription_draft=new["subscription_draft"])
        assert "Kaydettim" in ok["text"]
        assert "125 USD" in ask("aboneliklerim ne durumda")["text"]


def test_shorthand_expense_is_a_draft_but_prices_and_payments_are_not(tmp_path):
    from office.local_subscriptions import LocalSubscriptions, SubscriptionDraft

    tracker = LocalSubscriptions(tmp_path)
    chat = str(uuid4())
    for phrase, amount in (
        ("claude 120 dolar bu aya yaz", "120 USD"),
        ("bu aya Spotify 49,90 TL ekle", "49,90 TRY"),
        ("ChatGPT için bu ay 20 USD kaydet", "20 USD"),
        ("bu ayın giderlerine cursor 20$ yazsana", "20 USD"),
    ):
        draft = tracker.respond(chat, phrase)
        assert isinstance(draft, SubscriptionDraft), (phrase, draft)
        assert amount in draft.text and "henüz kaydetmedim" in draft.text
    for phrase in (
        "Claude bu ay 120 dolar mı?",
        "Claude 120 dolar için bu ay bir e-posta yaz",
        "Claude için bu ay 120 dolar ödeme yap",
        "Claude 120 dolar gelecek aya yaz",
        "Claude 120 dolar bu aya yazma",
    ):
        assert not isinstance(tracker.respond(chat, phrase), SubscriptionDraft), phrase
    assert not tracker.path.exists()


def test_shorthand_with_typo_and_negative_payment_clause(tmp_path):
    from office.local_subscriptions import LocalSubscriptions, SubscriptionDraft
    tracker=LocalSubscriptions(tmp_path)
    chat=str(uuid4())
    d=tracker.respond(chat,"şu aya claude için 19,95 dolar ysana, para çekme yanlız")
    assert isinstance(d,SubscriptionDraft) and "19,95 USD" in d.text
    assert not isinstance(tracker.respond(chat,"şu ay claude için 19 dolar para çek ve kaydet"), SubscriptionDraft)
    assert not tracker.path.exists()


def test_unambiguous_vendor_typo_only_produces_a_draft(tmp_path):
    from office.local_subscriptions import LocalSubscriptions, SubscriptionDraft
    tracker=LocalSubscriptions(tmp_path)
    r=tracker.respond(str(uuid4()),"bu ay spotfy 59 tl giderlerime ekle")
    assert isinstance(r,SubscriptionDraft) and "Spotify" in r.text and "59 TRY" in r.text
    assert not tracker.path.exists()


def test_preview_of_expense_has_no_approval_and_never_changes_records(tmp_path):
    from office.local_subscriptions import LocalSubscriptions, SubscriptionDraft

    ledger = LocalSubscriptions(tmp_path)
    assert isinstance(ledger.respond("chat", "bu ay spotify 59 tl giderlerime ekle"), SubscriptionDraft)
    text = ledger.respond("chat", "bu ay figmaya 15 dolar onceki aya sayma taslagini goster kaydetme")
    assert isinstance(text, str) and "Figma" in text and "15 USD" in text and "kaydetmedim" in text
    assert not ledger.path.exists()
    assert "bulamadım" in ledger.respond("chat", "abonelik kaydını onayla")
    assert not ledger.path.exists()
    assert ledger.respond("chat", "figma 15 dolarlık paketi satın al") is None
