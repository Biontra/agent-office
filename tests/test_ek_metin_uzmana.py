"""Gece canlı testi 5.1/11.1: kullanıcının görevle aynı mesaja yapıştırdığı ek metin uzmana ulaşmalı.

Sekreter modeli görevi kısaltınca ("agent-office reposunun durumunu özetle") ek metin düşüyordu;
uzman yalnız bu kısaltılmış görevi görüyordu.
"""

from office.secretary import handle
from tests.test_secretary import ENV, FakeModels, make_office, route

EK = "repo: agent-office\ndal: main\ncommit edilmemiş dosya: 3"
CUMLE = f"agent-office reposunun durumunu özetle.\n\n{EK}"


def test_yapistirilan_ek_metin_uzmana_ulasir(tmp_path):
    office = make_office(tmp_path, agents=("a",))
    fake = FakeModels(route(("a", "agent-office reposunun durumunu özetle")))
    handle(CUMLE, office_dir=office, call=fake, env=ENV)
    a_user = [u for k, _, u in fake.log if k == "a"][0]
    assert "commit edilmemiş dosya: 3" in a_user


def test_gorev_cumlenin_tamamiysa_ek_metin_iki_kez_gitmez(tmp_path):
    office = make_office(tmp_path, agents=("a",))
    fake = FakeModels(route(("a", CUMLE)))
    handle(CUMLE, office_dir=office, call=fake, env=ENV)
    a_user = [u for k, _, u in fake.log if k == "a"][0]
    assert a_user.count("commit edilmemiş dosya: 3") == 1
