import json

from office.agent_runner import AgentOutput
from office.secretary import _verified_lookup

EXAM_NOTE = ("Ders notlarımda Newton'un üçüncü yasasını bul, etki ve tepkiyi açıkla "
             "ve dosya adı ile sayfa numarasını yaz.")
REPO_REQUEST = "Agent-Office reposunda son commit mesajını ve çalışma ağacında kaç değişiklik olduğunu söyle."


def test_course_answer_is_kept_when_exact_file_and_page_were_read():
    hits = json.dumps([{"file": "fizik.txt", "page": 3, "snippet": "Her etkiye eşit ve zıt tepki vardır."}])
    text = "Her etkiye eşit ve zıt tepki vardır.\n<fizik.txt> s.3"
    result = AgentOutput("course-librarian", text, sources={"hits_json": hits})
    assert _verified_lookup(result, EXAM_NOTE) == text
    result.text = text.replace("s.3", "s.5")
    assert _verified_lookup(result, EXAM_NOTE) is None
    result.text = text.replace("fizik.txt", "baska.txt")
    assert _verified_lookup(result, EXAM_NOTE) is None


def test_repo_answer_uses_git_values_not_a_generated_followup():
    result = AgentOutput("project-watch", "Hangi sistemden bakayım?", sources={
        "repo:agent-office": "repo: agent-office (/agent-office)\ndal: main\ncommit edilmemiş dosya: 0\n"
                             "gönderilmemiş commit: bilinmiyor\nson commit: abc1234 Örnek başlangıç (bugün, 0 gün önce)"})
    assert _verified_lookup(result, REPO_REQUEST) == (
        "Son commit mesajı: Örnek başlangıç\nCommit edilmemiş değişiklik olan dosya: 0")
    assert _verified_lookup(result, REPO_REQUEST.replace("Agent-Office", "Başka-Repo")) is None
    assert _verified_lookup(result, REPO_REQUEST + " Bir de push et.") is None
    result.sources["repo:agent-office"] = result.sources["repo:agent-office"].replace("dosya: 0", "dosya: bilinmiyor")
    assert _verified_lookup(result, REPO_REQUEST) is None


def test_verified_quota_suppresses_corrected_format_only_not_source_failures():
    from office.secretary import _failed_steps
    result = AgentOutput("quota-watch", "", errors=[
        "model ham kaynak anahtarı yazdı (esik/ay_maliyet...); satırlar kodca düzeltildi",
        "okunamadı: kullanım kaydı",
    ])
    assert "satırlar kodca düzeltildi" in _failed_steps([result])
    tail = _failed_steps([result], verified=result)
    assert "satırlar kodca düzeltildi" not in tail
    assert "okunamadı: kullanım kaydı" in tail
