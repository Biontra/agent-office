"""Hassas sonuç örtüsü: sunucu bayrağı (/task, /triggers, handoff_only, onay) ve panel JS davranışı."""
import json
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from office.agent_runner import AgentOutput
from tests.test_secretary import make_office
from ui import app as ui_app

INDEX = Path(__file__).resolve().parent.parent / "ui" / "index.html"
NODE_HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const html = fs.readFileSync(process.argv[2], "utf8");
const src = html.split("<script>")[1].split("</script>")[0];
const els = {};
function el(id) {
  if (!els[id]) {
    const cls = new Set();
    els[id] = {id, hidden: true, textContent: "", innerHTML: "", value: "", placeholder: "x", handlers: {},
      classList: {add: (c) => cls.add(c), contains: (c) => cls.has(c), _set: cls},
      addEventListener(t, f) { this.handlers[t] = f; }};
    Object.defineProperty(els[id], "className", {
      get() { return [...cls].join(" "); },
      set(v) { cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => cls.add(c)); }});
  }
  return els[id];
}
const docHandlers = {};
function mk(tag) {
  const cls = new Set();
  const n = {tag, textContent: "", children: [], handlers: {}, _innerHTMLSet: false,
    classList: {add: (c) => cls.add(c), contains: (c) => cls.has(c)},
    appendChild(c) { n.children.push(c); return c; },
    append(...cs) { cs.forEach((c) => n.children.push(c)); },
    replaceChildren(...cs) { n.children = cs; },
    addEventListener(t, f) { n.handlers[t] = f; }};
  Object.defineProperty(n, "className", {get() { return [...cls].join(" "); },
    set(v) { cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => cls.add(c)); }});
  Object.defineProperty(n, "innerHTML", {get() { return ""; }, set(v) { n._innerHTMLSet = true; }});
  return n;
}
function ser(n) { return {tag: n.tag, cls: n.className, text: n.textContent, html: n._innerHTMLSet, kids: n.children.map(ser)}; }
function walk(n, f) { f(n); n.children.forEach((c) => walk(c, f)); }
els["notes"] = mk("tbody");
const routes = Object.assign({"/agents": {agents: [], skipped: []}}, JSON.parse(process.argv[3]));
const ctx = {
  document: {createElement: mk, getElementById: el, addEventListener: (t, f) => { docHandlers[t] = f; }},
  fetch: async (path) => {
    const key = Object.keys(routes).find((k) => path.startsWith(k));
    const data = key ? routes[key] : [];
    return {ok: true, json: async () => data};
  },
  console,
};
vm.createContext(ctx);
vm.runInContext(src, ctx);
(async () => {
  await new Promise((r) => setTimeout(r, 20));
  const out = {};
  const box = el("reply-box");
  const snap = () => ({cls: box.className, text: el("reply").textContent});
  const act = process.argv[4];
  if (act === "task") {
    el("sentence").value = "abonelikler";
    await el("task").handlers.submit({preventDefault() {}});
  } else if (act === "approve") {
    await docHandlers.click({target: {dataset: {id: "1", ok: "1"}}});
  } else if (act === "run") {
    await docHandlers.click({target: {dataset: {run: "s"}, disabled: false}});
  }
  await new Promise((r) => setTimeout(r, 20));
  out.before = snap();
  box.handlers.click();
  out.after = snap();
  console.log(JSON.stringify(out));
})();
"""


def _node(tmp_path, routes, act):
    node = shutil.which("node")
    assert node, "node yok: panel JS testi sessizce atlanamaz, node kurulu olmalı"
    h = tmp_path / "harness.js"
    h.write_text(NODE_HARNESS)
    p = subprocess.run([node, str(h), str(INDEX), json.dumps(routes), act], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# --- panel JS ---------------------------------------------------------------------------------------------
def test_js_sensitive_task_is_covered_then_opens_on_click(tmp_path):
    r = _node(tmp_path, {"/task": {"task_id": "t", "text": "Aboneliğin 300 TL", "sensitive": True}}, "task")
    assert r["before"] == {"cls": "sansur", "text": "Aboneliğin 300 TL"}
    assert r["after"]["cls"] == "sansur acik"


def test_js_non_sensitive_task_has_no_cover(tmp_path):
    r = _node(tmp_path, {"/task": {"task_id": "t", "text": "Plan"}}, "task")
    assert r["before"]["cls"] == "" and r["before"]["text"] == "Plan"


def test_js_cover_is_removed_when_next_result_is_not_sensitive(tmp_path):
    # önce hassas sonuç (örtülü), sonra hassas olmayan: show() örtüyü kaldırmalı
    harness = tmp_path / "h2.js"
    harness.write_text(NODE_HARNESS.replace(
        'await el("task").handlers.submit({preventDefault() {}});',
        'await el("task").handlers.submit({preventDefault() {}});'
        ' routes["/task"] = {task_id: "t", text: "Plan"}; box.handlers.click();'
        ' await el("task").handlers.submit({preventDefault() {}});'))
    node = shutil.which("node")
    assert node, "node yok"
    p = subprocess.run([node, str(harness), str(INDEX),
                        json.dumps({"/task": {"task_id": "t", "text": "gizli", "sensitive": True}}), "task"],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["before"] == {"cls": "", "text": "Plan"}


def test_js_sensitive_approval_result_is_covered(tmp_path):
    r = _node(tmp_path, {"/approvals/1": {"status": "approved", "result": "iptal edildi", "sensitive": True}}, "approve")
    assert r["before"]["cls"] == "sansur" and "iptal edildi" in r["before"]["text"]


def test_js_non_sensitive_approval_result_not_covered(tmp_path):
    r = _node(tmp_path, {"/approvals/1": {"status": "approved", "result": "tamam"}}, "approve")
    assert r["before"]["cls"] == ""


def test_js_sensitive_trigger_result_is_covered(tmp_path):
    r = _node(tmp_path, {"/triggers/s/run": {"agent": "s", "task_id": "t", "text": "gizli", "sensitive": True}}, "run")
    assert r["before"]["cls"] == "sansur" and r["after"]["cls"] == "sansur acik"


# --- sunucu bayrağı ---------------------------------------------------------------------------------------
def _client(office):
    return TestClient(ui_app.create_app(office_dir=office, handler=lambda s, **k: None, load_env=False),
                      base_url="http://127.0.0.1:8765")


def _fake_run(text="Aboneliğin 300 TL"):
    return lambda spec, *a, **k: AgentOutput(agent=spec.name, text=text)


def test_trigger_sensitive_agent_flagged(tmp_path, monkeypatch):
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    monkeypatch.setattr(ui_app, "run_agent", _fake_run())
    assert _client(office).post("/triggers/s/run").json()["sensitive"] is True


def test_trigger_non_sensitive_agent_not_flagged(tmp_path, monkeypatch):
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    monkeypatch.setattr(ui_app, "run_agent", _fake_run("Plan"))
    assert "sensitive" not in _client(office).post("/triggers/a/run").json()


def test_trigger_handoff_only_sensitive_agent_flagged(tmp_path, monkeypatch):
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    y = office / "agents" / "s" / "agent.yaml"
    y.write_text(y.read_text() + "handoff_only: true\n")
    monkeypatch.setattr(ui_app, "run_agent", _fake_run())
    r = _client(office).post("/triggers/s/run").json()
    assert r["sensitive"] is True and r["sorular"] == []


def test_trigger_handoff_only_non_sensitive_not_flagged(tmp_path, monkeypatch):
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    y = office / "agents" / "a" / "agent.yaml"
    y.write_text(y.read_text() + "handoff_only: true\n")
    monkeypatch.setattr(ui_app, "run_agent", _fake_run("Plan"))
    assert "sensitive" not in _client(office).post("/triggers/a/run").json()


def test_approval_result_of_sensitive_agent_flagged(tmp_path):
    from office.store import Store
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    store = Store(office / "memory" / "office.db")
    sid = store.add_approval("t", "s", "send", {"to": "test@example.test", "subject": "Test", "body": "Örnek"}, "r", "user")
    aid = store.add_approval("t", "a", "send", {"to": "test@example.test", "subject": "Test", "body": "Örnek"}, "r", "user")
    c = _client(office)
    assert c.post(f"/approvals/{sid}", json={"approved": True}).json()["sensitive"] is True
    assert "sensitive" not in c.post(f"/approvals/{aid}", json={"approved": True}).json()


def test_approval_result_of_unknown_agent_flagged(tmp_path):
    from office.store import Store
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    store = Store(office / "memory" / "office.db")
    aid = store.add_approval("t", "silinmis", "send", {"to": "test@example.test", "subject": "Test", "body": "Örnek"}, "r", "user")
    assert _client(office).post(f"/approvals/{aid}", json={"approved": True}).json()["sensitive"] is True


def test_approval_result_flagged_when_agents_cannot_load(tmp_path, monkeypatch):
    from office.store import Store
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    store = Store(office / "memory" / "office.db")
    aid = store.add_approval("t", "a", "send", {"to": "test@example.test", "subject": "Test", "body": "Örnek"}, "r", "user")
    c = _client(office)

    def boom(*a, **k):
        raise RuntimeError("bozuk")

    monkeypatch.setattr(ui_app, "load_agents", boom)
    assert c.post(f"/approvals/{aid}", json={"approved": True}).json()["sensitive"] is True


def test_trigger_and_approval_share_one_sensitivity_rule():
    from types import SimpleNamespace as NS
    rule = ui_app._spec_sensitive
    assert rule(None) is True
    assert rule(NS(sensitive=True)) is True and rule(NS(sensitive=None)) is True
    assert rule(NS(sensitive=False)) is False


# --- bildirim listesi -------------------------------------------------------------------------------------
def _notes_harness(tmp_path):
    """Sahte DOM'a createElement ekler; /notifications satırlarının oluşan ağacını ve tıklama sonrasını döker."""
    src = NODE_HARNESS
    src = src.replace(
        'const act = process.argv[4];',
        'const act = process.argv[4];\n'
        '  const covers = []; walk(els["notes"], (n) => { if (n.classList.contains("sansur")) covers.push(n); });\n'
        '  out.tree = ser(els["notes"]);')
    src = src.replace(
        "  out.after = snap();",
        "  covers.forEach((c) => c.handlers.click && c.handlers.click());\n"
        "  out.after = snap(); out.treeAfter = ser(els['notes']); out.nCovers = covers.length;")
    h = tmp_path / "notes.js"
    h.write_text(src)
    return h


def _notes(tmp_path, rows):
    node = shutil.which("node")
    assert node, "node yok"
    p = subprocess.run([node, str(_notes_harness(tmp_path)), str(INDEX), json.dumps({"/notifications": rows}), "none"],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _find(tree, pred, acc=None):
    acc = [] if acc is None else acc
    if pred(tree):
        acc.append(tree)
    for k in tree["kids"]:
        _find(k, pred, acc)
    return acc


def test_js_sensitive_notification_is_covered_and_opens_on_click(tmp_path):
    rows = [{"id": 1, "ts": "t1", "agent": "s", "text": "Aboneliğin 300 TL", "sensitive": True},
            {"id": 2, "ts": "t2", "agent": "a", "text": "Plan hazır"}]
    r = _notes(tmp_path, rows)
    covers = _find(r["tree"], lambda n: "sansur" in n["cls"].split())
    assert len(covers) == 1 and "acik" not in covers[0]["cls"].split()
    pre = _find(covers[0], lambda n: n["tag"] == "pre")
    assert pre and pre[0]["text"] == "Aboneliğin 300 TL"  # .sansur pre bulanıklaştırılır: aynı CSS
    after = _find(r["treeAfter"], lambda n: "sansur" in n["cls"].split())
    assert after[0]["cls"].split() == ["sansur", "acik"]


def test_js_non_sensitive_notification_has_no_cover(tmp_path):
    r = _notes(tmp_path, [{"id": 2, "ts": "t2", "agent": "a", "text": "Plan hazır"}])
    assert r["nCovers"] == 0
    assert _find(r["tree"], lambda n: n["text"] == "Plan hazır")


def test_js_notifications_never_use_innerhtml(tmp_path):
    r = _notes(tmp_path, [{"id": 1, "ts": "t", "agent": "s", "text": "<b>x</b>", "sensitive": True}])
    assert _find(r["tree"], lambda n: n["html"]) == []
    assert _find(r["tree"], lambda n: n["text"] == "<b>x</b>")


def _notif_client(tmp_path):
    from office.store import Store
    office = make_office(tmp_path, agents=("a", "s"), sensitive=("s",))
    return office, Store(office / "memory" / "office.db"), _client(office)


def test_notifications_sensitive_row_carries_result_and_flag(tmp_path):
    office, store, c = _notif_client(tmp_path)
    store.add_notification("s", "Yeni sonuç hazır.", "t1", detail="Aboneliğin 300 TL")
    store.add_notification("a", "Plan hazır", "t2")
    rows = {r["agent"]: r for r in c.get("/notifications").json()}
    assert rows["s"]["sensitive"] is True and rows["s"]["text"] == "Aboneliğin 300 TL"
    assert not rows["a"].get("sensitive") and rows["a"]["text"] == "Plan hazır"


def test_notifications_unknown_agent_is_sensitive(tmp_path):
    office, store, c = _notif_client(tmp_path)
    store.add_notification("silinmis", "Yeni sonuç hazır.", "t1", detail="GIZLI")
    store.add_notification("silinmis", "düz", "t2")
    rows = c.get("/notifications").json()
    assert all(r["sensitive"] is True for r in rows)


def test_notifications_sensitive_when_agents_cannot_load(tmp_path, monkeypatch):
    office, store, c = _notif_client(tmp_path)
    store.add_notification("a", "Plan hazır", "t1")

    def boom(*a, **k):
        raise RuntimeError("bozuk")

    monkeypatch.setattr(ui_app, "load_agents", boom)
    assert c.get("/notifications").json()[0]["sensitive"] is True


def test_scheduler_keeps_result_for_panel_but_desktop_body_stays_generic(tmp_path):
    from office import scheduler as S
    from office.store import Store
    store = Store(tmp_path / "o.db")
    sent = []
    S._announce(store, lambda title, body: sent.append((title, body)), "s", "GIZLI 300 TL", "t1", True)
    row = store.notifications()[0]
    assert row["text"] == S.SENSITIVE_BODY and row["detail"] == "GIZLI 300 TL"
    assert sent == [("s", S.SENSITIVE_BODY)]


def test_notifications_detail_row_covered_even_for_non_sensitive_agent(tmp_path):
    office, store, c = _notif_client(tmp_path)
    store.add_notification("a", "Yeni sonuç hazır.", "t1", detail="GIZLI 300 TL")
    row = c.get("/notifications").json()[0]
    assert row["sensitive"] is True and row["text"] == "GIZLI 300 TL"


def test_notifications_system_warning_from_broken_office_yaml_is_open(tmp_path):
    from office import scheduler as S
    office, store, c = _notif_client(tmp_path)
    (office / "office.yaml").write_text("budget_usd_month: [bozuk\n")
    S.tick(S.datetime(2026, 12, 8, 9, 0), office_dir=office, store=store, notifier=lambda **k: None)
    row = c.get("/notifications").json()[0]
    assert row["agent"] == "scheduler" and row["text"].startswith("zamanlayıcı hatası: office.yaml ayar bozuk")
    assert not row.get("sensitive")


def test_notifications_system_rows_open_but_results_stay_covered(tmp_path):
    from office import scheduler as S
    office, store, c = _notif_client(tmp_path)
    store.add_notification("scheduler", "zamanlayıcı hatası: RuntimeError", "")  # SchedulerThread çöktü
    store.add_notification("scheduler", S.BROKEN_SPELL, "")
    store.add_notification("secretary", "zamanlayıcı hatası: ValueError", "")  # fail("secretary", ...)
    store.add_notification("secretary", "Brifing: a işini bitirdi", "t1")  # brifing: ajan sonucu taşır
    store.add_notification("secretary", "zamanlayıcı hatası: GIZLI 300 TL", "t2")  # kalıba uymayan metin
    store.add_notification("scheduler", "zamanlayıcı hatası: RuntimeError", "", detail="GIZLI")
    store.add_notification("s", "zamanlayıcı hatası: RuntimeError", "")  # hassas ajanın satırı
    store.add_notification("silinmis", "zamanlayıcı hatası: RuntimeError", "")  # bilinmeyen gerçek ajan
    rows = c.get("/notifications").json()
    assert [bool(r.get("sensitive")) for r in rows] == [False, False, False, True, True, True, True, True]
    assert rows[0]["text"] == "zamanlayıcı hatası: RuntimeError" and rows[1]["text"] == S.BROKEN_SPELL


def test_notifications_real_agent_named_like_system_source_keeps_its_rule(tmp_path):
    from office.store import Store
    office = make_office(tmp_path, agents=("a", "scheduler"), sensitive=("scheduler",))
    store = Store(office / "memory" / "office.db")
    c = _client(office)
    store.add_notification("scheduler", "zamanlayıcı hatası: RuntimeError", "")
    assert c.get("/notifications").json()[0]["sensitive"] is True


def test_notifications_system_row_covered_when_agents_cannot_load(tmp_path, monkeypatch):
    office, store, c = _notif_client(tmp_path)
    store.add_notification("scheduler", "zamanlayıcı hatası: RuntimeError", "")

    def boom(*a, **k):
        raise RuntimeError("bozuk")

    monkeypatch.setattr(ui_app, "load_agents", boom)
    assert c.get("/notifications").json()[0]["sensitive"] is True


def test_briefing_lookalike_of_system_notice_stays_covered(tmp_path):
    from office import scheduler as S
    office, store, c = _notif_client(tmp_path)
    S._announce(store, lambda **k: None, "secretary", "zamanlayıcı hatası: Sifre_hunter2\nayrıntı", "t1", False)
    row = c.get("/notifications").json()[0]
    assert row["agent"] == "secretary" and row["sensitive"] is True
