"""Load stack manifests and resolve deployment order."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(slots=True)
class StackManifest:
    name: str
    path: Path
    depends_on: list[str]
    resources: list[dict[str, Any]]
    outputs: dict[str, Any]
    description: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def terraform_dir(self) -> Path:
        return self.path


def load_stack_manifest(stack_dir: Path) -> StackManifest:
    manifest_path = stack_dir / "stack.yaml"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"missing stack manifest: {manifest_path}")
    raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    name = str(raw.get("name") or stack_dir.name)
    return StackManifest(
        name=name,
        path=stack_dir,
        depends_on=list(raw.get("depends_on") or []),
        resources=list(raw.get("resources") or []),
        outputs=dict(raw.get("outputs") or {}),
        description=str(raw.get("description") or ""),
        raw=raw,
    )


class StackRegistry:
    """Discover stacks on disk and produce a dependency-safe order."""

    def __init__(self, stacks_dir: Path) -> None:
        self.stacks_dir = Path(stacks_dir)
        self._stacks = self._discover()

    def _discover(self) -> dict[str, StackManifest]:
        if not self.stacks_dir.is_dir():
            raise FileNotFoundError(f"stacks directory not found: {self.stacks_dir}")
        stacks: dict[str, StackManifest] = {}
        for child in sorted(self.stacks_dir.iterdir()):
            if child.is_dir() and (child / "stack.yaml").is_file():
                manifest = load_stack_manifest(child)
                stacks[manifest.name] = manifest
        if not stacks:
            raise FileNotFoundError(f"no stacks found in {self.stacks_dir}")
        return stacks

    def get(self, name: str) -> StackManifest:
        try:
            return self._stacks[name]
        except KeyError as exc:
            raise KeyError(f"unknown stack: {name}") from exc

    def all(self) -> list[StackManifest]:
        return [self._stacks[name] for name in self.ordered_names()]

    def ordered_names(self) -> list[str]:
        pending = {name: set(stack.depends_on) for name, stack in self._stacks.items()}
        for name, deps in pending.items():
            missing = deps - set(self._stacks)
            if missing:
                raise ValueError(f"stack {name} depends on unknown stacks: {sorted(missing)}")
        ordered: list[str] = []
        ready = sorted(name for name, deps in pending.items() if not deps)
        while ready:
            name = ready.pop(0)
            ordered.append(name)
            for other, deps in pending.items():
                if name in deps:
                    deps.remove(name)
                    if not deps and other not in ordered and other not in ready:
                        ready.append(other)
                        ready.sort()
        if len(ordered) != len(pending):
            raise ValueError("stack dependency cycle detected")
        return ordered
