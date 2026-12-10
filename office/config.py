"""Office and agent configuration loading."""

from dataclasses import dataclass, field, replace
from pathlib import Path

import logging
import os
import re

import yaml

from office.models import is_local, provider_has_key

log = logging.getLogger(__name__)

REQUIRED = ("role", "model")
AGENT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")  # The user calls agents "@name"; "#n" and "/" stay free for labels


def valid_agent_name(name) -> bool:
    return isinstance(name, str) and AGENT_NAME.fullmatch(name) is not None


def step_labels(previous: list[dict]) -> list[str]:
    """One name per step: the agent's name, or "name#n" (its n-th run) when it ran more than once, so a
    second run never overwrites the first one's sources or output. The one rule used by the runner, the
    secretary and the quality gate; valid names never contain "#" or "/", so a label cannot collide.
    A step that already carries "label" keeps it: the runner labels the whole plan before it hides
    sensitive steps from a cloud agent, so hiding a step never renames the others."""
    names = [p["agent"] for p in previous]
    seen: dict[str, int] = {}
    labels = []
    for n, p in zip(names, previous):
        seen[n] = seen.get(n, 0) + 1
        given = p.get("label")
        labels.append(given if isinstance(given, str) and given else
                      n if names.count(n) == 1 else f"{n}#{seen[n]}")
    return labels


@dataclass
class AgentSpec:
    name: str
    role: str
    model: str
    fallback: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    needs_approval: list[str] = field(default_factory=list)
    sensitive: bool = False
    enabled: bool = True
    triggers: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    handoff_only: bool = False
    dir: Path = Path(".")

    @property
    def chain(self) -> list[str]:
        return [self.model, *self.fallback]


def _name_problem(folder: str, name, agents: dict) -> str | None:
    """Why this folder cannot be loaded as an agent, or None. Names follow the rule, a yaml name equals its
    folder name and nothing overwrites an agent already loaded."""
    rule = "yalnız küçük harf, rakam, - ve _ olabilir, ilk karakter harf ya da rakam"
    if not valid_agent_name(folder):
        return f"{folder!r}: geçersiz ajan adı (klasör); {rule}"
    if not valid_agent_name(name):
        return f"{name!r}: geçersiz ajan adı (klasör {folder} içindeki name:); {rule}"
    if name != folder:
        return f"{folder}: yaml'daki ajan adı ({name!r}) klasör adıyla aynı değil"
    if name in agents:
        return f"{folder}: ajan adı {name!r} zaten yüklü"
    return None


class SkippedFolder(str):
    """One folder left out by a lenient load. As a string it is the full reason (old callers read it so);
    .folder is the folder name, .reason a short fixed reason (no text from the file) for the user's screens."""

    def __new__(cls, folder: str, reason: str, detail: str):
        obj = super().__new__(cls, detail)
        obj.folder, obj.reason = folder, reason
        return obj


_YES_NO = {"true": True, "yes": True, "1": True, "evet": True,
           "false": False, "no": False, "0": False, "hayır": False, "hayir": False}


def yes_no(value) -> bool:
    """The one reader for every yes/no field: a real bool, the integers 1/0, or one of
    true/false/yes/no/1/0/evet/hayır as text (case and spaces ignored). Anything else is a broken folder:
    bool("false") is True, so a quoted "false" must never switch a flag on."""
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in _YES_NO:
        return _YES_NO[value.strip().lower()]
    raise ValueError("değer geçersiz (true/false, yes/no, evet/hayır ya da 1/0 olmalı)")


_enabled = yes_no  # old name

# The one field-type table of agent.yaml. "str": non-empty text; "list": a list of texts (empty or missing
# is []; a single text is NOT a list, it would split into letters); "bool": read by yes_no. A folder whose
# field breaks its type is never loaded. Keys not in the table are ignored.
FIELD_TYPES = {
    "name": "str",
    "role": "str",
    "model": "str",
    "fallback": "list",
    "tools": "list",
    "needs_approval": "list",
    "skills": "list",
    "triggers": "list",
    "enabled": "bool",
    "sensitive": "bool",
    "handoff_only": "bool",
}
_KIND_TEXT = {"str": "metin olmalı", "list": "metin listesi olmalı",
              "bool": "true/false, yes/no, evet/hayır ya da 1/0 olmalı"}


def _field(folder: str, data: dict, key: str):
    """The checked value of one field (its default when missing); _FolderError naming the field otherwise."""
    kind = FIELD_TYPES[key]
    value = data.get(key)
    if value is None and (key not in data or kind != "bool"):  # an empty yes/no field is not a yes or a no
        if key in REQUIRED:
            raise _FolderError(f"{key} eksik", f"{folder}: {key} eksik")
        return [] if kind == "list" else {"name": folder, "enabled": True}.get(key, False)
    ok = True
    if kind == "str":
        ok = isinstance(value, str) and bool(value.strip())
        if not ok and key in REQUIRED and isinstance(value, str):
            raise _FolderError(f"{key} eksik", f"{folder}: {key} eksik")
    elif kind == "list":
        ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        if ok and not all(v.strip() for v in value):
            reason = f"{key} alanında boş öğe var"
            raise _FolderError(reason, f"{folder!r}: {reason}")
    else:
        try:
            value = yes_no(value)
        except ValueError:
            ok = False
    if not ok:
        reason = f"{key} alanı türü hatalı ({_KIND_TEXT[kind]})"
        raise _FolderError(reason, f"{folder!r}: {reason}")
    return list(value) if kind == "list" else value


class _FolderError(ValueError):
    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason


def _load_one(yml: Path, agents: dict) -> AgentSpec | None:
    """The folder's agent, None when it is switched off. Raises on anything broken; _FolderError carries a
    short reason, a raw yaml/type error gets its reason from the caller."""
    folder = yml.parent.name
    data = yaml.safe_load(yml.read_text())
    data = {} if data is None else data
    if not isinstance(data, dict):
        raise _FolderError("agent.yaml bir sözlük değil", f"{folder!r}: agent.yaml bir sözlük değil")
    if not _field(folder, data, "enabled"):
        return None  # a disabled folder is never checked further
    name = data.get("name", folder)
    if name is not None and not isinstance(name, str):
        reason = f"name alanı türü hatalı ({_KIND_TEXT['str']})"
        raise _FolderError(reason, f"{folder!r}: {reason}")
    problem = _name_problem(folder, name, agents)
    if problem is not None:
        reason = ("geçersiz ajan adı" if not valid_agent_name(folder) or not valid_agent_name(name) else
                  "yaml'daki ad klasör adıyla aynı değil" if name != folder else "ajan adı zaten yüklü")
        raise _FolderError(reason, problem)
    for key in REQUIRED:  # absent/None/blank text -> "eksik", present with a wrong type -> "türü hatalı"
        _field(name, data, key)
    fields = {key: _field(name, data, key) for key in FIELD_TYPES}
    spec = AgentSpec(**{k: v for k, v in fields.items() if k in AgentSpec.__dataclass_fields__},
                     dir=yml.parent)
    if spec.sensitive and not all(is_local(m) for m in spec.chain):
        raise _FolderError("hassas ajan yalnız yerel model kullanır",
                           f"{spec.name}: hassas ajan yalnız yerel model kullanır")
    return spec


def load_agents(agents_dir: Path, skipped: list[str] | None = None) -> dict[str, AgentSpec]:
    """skipped=None: a broken folder raises (ValueError, a yaml error, ...). With a list: every folder that
    cannot be loaded, whatever the reason, is left out; a SkippedFolder goes in the list and a warning in
    the log, the rest of the office still loads. A disabled folder (enabled: false) is never checked."""
    # Optional single-provider runtime. Keep the authored model matrix in YAML;
    # never reinterpret a local-only or sensitive agent as eligible for cloud.
    shared = os.getenv("OFFICE_SHARED_GEMINI_MODEL", "").strip()
    if not re.fullmatch(r"gemini/[a-zA-Z0-9._-]+", shared) or not provider_has_key(shared):
        shared = ""
    agents: dict[str, AgentSpec] = {}
    for yml in sorted(Path(agents_dir).glob("*/agent.yaml")):
        folder = yml.parent.name
        try:
            spec = _load_one(yml, agents)
        except (ValueError, TypeError, AttributeError, OSError, yaml.YAMLError) as exc:
            if skipped is None:
                raise
            if isinstance(exc, _FolderError):
                reason, detail = exc.reason, str(exc)
            elif isinstance(exc, yaml.YAMLError):
                reason, detail = "agent.yaml okunamadı (yaml hatası)", f"{folder!r}: yaml hatası"
            elif isinstance(exc, (OSError, UnicodeDecodeError)):
                reason, detail = "agent.yaml okunamadı", f"{folder!r}: agent.yaml okunamadı"
            else:
                reason, detail = "agent.yaml alan türü hatalı", f"{folder!r}: alan türü hatalı ({type(exc).__name__})"
            skipped.append(SkippedFolder(folder, reason, detail))
            log.warning("ajan klasörü atlandı: %s (%s)", detail, reason)
            continue
        if spec is not None:
            if shared and not spec.sensitive and not is_local(spec.model):
                spec = replace(spec, model=shared, fallback=[])
            agents[spec.name] = spec
    return agents


def load_office(path: Path = Path("office.yaml")) -> dict:
    return yaml.safe_load(Path(path).read_text()) or {}
