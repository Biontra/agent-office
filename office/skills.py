"""On-demand skills: SKILL.md files loaded into a system prompt only when the task needs them."""

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Skill:
    name: str
    description: str
    when: list[str] = field(default_factory=list)
    body: str = ""


def _fold(text: str) -> str:
    """Case and Turkish dotted/dotless i insensitive form."""
    return text.replace("İ", "i").replace("I", "ı").lower().replace("ı", "i")


def _parse(path: Path) -> Skill | None:
    raw = path.read_text()
    if not raw.startswith("---"):
        return None
    parts = raw.split("---", 2)
    if len(parts) < 3:
        return None
    meta = yaml.safe_load(parts[1]) or {}
    name = meta.get("name") or path.parent.name
    return Skill(name=name, description=str(meta.get("description", "")),
                 when=[str(w) for w in meta.get("when") or []], body=parts[2].strip())


def load_skills(skills_dir: Path) -> dict[str, Skill]:
    skills: dict[str, Skill] = {}
    for path in sorted(Path(skills_dir).glob("*/SKILL.md")):
        skill = _parse(path)
        if skill is not None:
            skills[skill.name] = skill
    return skills


def skills_for(task: str, names: list[str], skills: dict[str, Skill]) -> list[Skill]:
    folded = _fold(task)
    chosen: list[Skill] = []
    for name in names:
        skill = skills.get(name)
        if skill is not None and any(_fold(w) in folded for w in skill.when):
            chosen.append(skill)
    return chosen
