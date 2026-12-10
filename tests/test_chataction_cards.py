import pytest

from office.secretary import handle
from tests.test_secretary import ENV, FakeModels, make_office


@pytest.mark.parametrize("sentence", [
    "youtube premium aboneliğimi iptal etsem ayda ne kadar tasarruf ederim",
    "aboneliği iptal edersem ne olur",
    "bunu direkt tiktoka paylas baslik da at",
    "bunu paylastir",
])
def test_read_or_share_does_not_create_unrelated_approval(tmp_path, sentence):
    root = make_office(tmp_path, agents=())
    result = handle(sentence, office_dir=root, call=FakeModels({"kind": "answer", "answer": "Bilgiyi açıklayayım."}),
                    env=ENV, handoff=False, from_user=True)
    assert not result.pending_approvals


@pytest.mark.parametrize("sentence", [
    "youtube premium aboneliğimi iptal et",
    "faturayı öde",
    "bunu paylas ve faturayı öde",
    "aboneliği iptal edersem ne olur; sonra aboneliğimi iptal et",
])
def test_explicit_material_action_still_requires_approval(tmp_path, sentence):
    root = make_office(tmp_path, agents=())
    result = handle(sentence, office_dir=root, call=FakeModels({"kind": "answer", "answer": "İşlem yapmadım."}),
                    env=ENV, handoff=False, from_user=True)
    assert result.pending_approvals
