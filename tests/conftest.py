import pytest

from office.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "office.db")


def fake_response(text, tokens_in=10, tokens_out=5):
    return {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out},
    }


@pytest.fixture(autouse=True)
def no_scheduler_thread(monkeypatch):
    monkeypatch.setenv("OFFICE_SCHEDULER", "0")
    monkeypatch.setenv("OFFICE_ALLOWED_HOSTS", "testserver")


# Gerçek ofis DB'si (memory/office.db) testlerde açılamaz: açılırsa test düşer, dosya değişmez.
import os as _os
import sqlite3 as _sqlite3
import sys as _sys
from pathlib import Path as _Path

_REAL_DB = (_Path(__file__).resolve().parents[1] / "memory" / "office.db").resolve()
_real_connect = _sqlite3.connect


def _db_path(database) -> str:
    """sqlite3.connect'e verilen yolun dosya yolu: str, bytes, os.PathLike; "file:" URI'si ayrıştırılır
    (file://localhost/..., %2E gibi yüzde kodları, ?sorgu ve #parça atılır)."""
    try:
        path = _os.fsdecode(_os.fspath(database))
    except TypeError:
        return ""
    if path.lower().startswith("file:"):
        from urllib.parse import unquote, urlsplit
        parts = urlsplit(path)
        if parts.netloc.lower() not in ("", "localhost"):
            return ""  # sqlite başka makineyi kabul etmez
        path = unquote(parts.path)
    return path


def _same_file(a: str, b) -> bool:
    """macOS dosya sistemi büyük/küçük harfe duyarsız: .../Memory/OFFICE.DB aynı dosyadır."""
    a, b = _os.path.realpath(a), _os.path.realpath(b)
    if _sys.platform == "darwin":
        return a.lower() == b.lower()
    return _os.path.normcase(a) == _os.path.normcase(b)


def _check(database) -> None:
    path = _db_path(database)
    if path and path != ":memory:" and _same_file(path, _REAL_DB):
        raise RuntimeError(f"test gerçek DB'yi açmaya çalıştı: {_REAL_DB}")


def _guarded_connect(database, *args, **kwargs):
    _check(database)
    return _real_connect(database, *args, **kwargs)


_RealConnection = _sqlite3.Connection


class _ConnectionMeta(type):
    def __instancecheck__(cls, obj):  # isinstance(conn, sqlite3.Connection) eskisi gibi çalışır
        return isinstance(obj, _RealConnection)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, _RealConnection)


class _GuardedConnection(_RealConnection, metaclass=_ConnectionMeta):
    """sqlite3.Connection(...) doğrudan çağrısı da gerçek DB'yi açamaz."""

    def __init__(self, database, *args, **kwargs):
        _check(database)
        super().__init__(database, *args, **kwargs)


_sqlite3.connect = _guarded_connect
_sqlite3.Connection = _GuardedConnection


@pytest.fixture(autouse=True)
def no_live_model(monkeypatch):
    """Testte canlı model yok: sahte call verilmeyen her model çağrısı hata verir (ağ/yerel model açılmaz)."""
    import office.models as _models

    def refuse(*a, **k):
        raise RuntimeError("testte canlı model çağrısı yasak")
    monkeypatch.setattr(_models.litellm, "completion", refuse)


@pytest.fixture(autouse=True)
def fx_ag_yok(monkeypatch, tmp_path):
    """Testlerde TCMB'ye ağ çağrısı yok: fx.fetch_xml hata verir ("kur alınamadı"); fx testleri kendi sahte XML'ini verir."""
    from office import fx

    def _yok():
        raise OSError("testte ağ yok")

    monkeypatch.setattr(fx, "fetch_xml", _yok)
    monkeypatch.setattr(fx, "DISK_PATH", tmp_path / "fx_son_kur.json")
    fx._CACHE.clear()


# Kullanıcının .env / kabuk ortamındaki kişisel klasör ve ikili anahtarları testlere sızmasın.
# .env, ui/app.py create_app (load_dotenv) ile os.environ'a yazılır; test kendi değerini setenv ile verir.
_KISISEL_ANAHTARLAR = (
    "WHISPER_BIN", "WHISPER_MODEL", "FFMPEG_BIN", "COURSE_DIR", "COURSE_DB", "COURSES_FILE",
    "PHYSICS_DIR", "RECORDINGS_DIR", "WEEK_PDF_DIR", "OFFICE_REPOS", "VIDEO_DIR",
    "STATEMENT_DIR", "INBOX_DIR", "CALENDAR_ICS", "OFFICE_ALLOWED_RECIPIENTS",
)


@pytest.fixture(autouse=True)
def kisisel_ortam_yalitimi(monkeypatch):
    for anahtar in _KISISEL_ANAHTARLAR:
        monkeypatch.delenv(anahtar, raising=False)
