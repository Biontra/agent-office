"""Office and agent configuration loading."""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from office.models import is_local

REQUIRED = ("role", "model")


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


def load_agents(agents_dir: Path) -> dict[str, AgentSpec]:
    agents: dict[str, AgentSpec] = {}
    for yml in sorted(Path(agents_dir).glob("*/agent.yaml")):
        name = yml.parent.name
        data = yaml.safe_load(yml.read_text()) or {}
        for key in REQUIRED:
            if not data.get(key):
                raise ValueError(f"{name}: {key} eksik")
        spec = AgentSpec(
            name=data.get("name", name),
            role=data["role"],
            model=data["model"],
            fallback=list(data.get("fallback") or []),
            tools=list(data.get("tools") or []),
            needs_approval=list(data.get("needs_approval") or []),
            sensitive=bool(data.get("sensitive", False)),
            enabled=bool(data.get("enabled", True)),
            triggers=list(data.get("triggers") or []),
            skills=list(data.get("skills") or []),
            handoff_only=bool(data.get("handoff_only", False)),
            dir=yml.parent,
        )
        if spec.sensitive and not all(is_local(m) for m in spec.chain):
            raise ValueError(f"{spec.name}: hassas ajan yalnız yerel model kullanır")
        if spec.enabled:
            agents[spec.name] = spec
    return agents


def load_office(path: Path = Path("office.yaml")) -> dict:
    return yaml.safe_load(Path(path).read_text()) or {}
