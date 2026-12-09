"""Testler gerçek memory/office.db dosyasına dokunmaz: ui.app import edilince DB açılmaz, açılmaya kalkarsa test düşer."""

import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REAL_DB = ROOT / "memory" / "office.db"


def test_importing_ui_app_opens_no_db(tmp_path):
    # gerçek ofisin kopyası: import anında create_app çalışırsa buraya memory/office.db yazar
    shutil.copy(ROOT / "office.yaml", tmp_path / "office.yaml")
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT), "OFFICE_SCHEDULER": "0", "HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", "import ui.app"], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "memory" / "office.db").exists()


def test_lazy_app_still_served(tmp_path, monkeypatch):
    import ui.app as ui_app
    shutil.copy(ROOT / "office.yaml", tmp_path / "office.yaml")
    monkeypatch.setenv("OFFICE_DIR", str(tmp_path))
    monkeypatch.setattr(ui_app, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delattr(ui_app, "_app", raising=False)
    try:
        app = ui_app.app  # uvicorn ui.app:app böyle alır
    finally:
        ui_app.__dict__.pop("_app", None)  # tmp ofisin uygulaması sonraki testlere kalmaz
    assert app.title is not None and (tmp_path / "memory" / "office.db").exists()


def test_real_db_is_guarded_during_tests():
    with pytest.raises(RuntimeError, match="gerçek DB"):
        sqlite3.connect(REAL_DB)


@pytest.mark.parametrize("target", [  # K6, G6: URI ve bytes yolu da korunur
    lambda: (f"file:{REAL_DB}?mode=ro",),
    lambda: (str(REAL_DB).encode(),),
])
def test_real_db_guard_covers_uri_and_bytes(target):
    args = target()
    kwargs = {"uri": True} if str(args[0]).startswith("file:") else {}
    with pytest.raises(RuntimeError, match="gerçek DB"):
        sqlite3.connect(*args, **kwargs).close()
