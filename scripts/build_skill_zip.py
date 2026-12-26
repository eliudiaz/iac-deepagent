#!/usr/bin/env python3
"""Build and lint the Agensi skill zip for skills/iac-guardrails."""

from __future__ import annotations

import argparse
import ast
import sys
import zipfile
from pathlib import Path

FORBIDDEN_SUFFIXES = {".exe", ".dll", ".jar", ".wasm", ".so", ".dylib"}
FORBIDDEN_DIR_NAMES = {"node_modules", ".venv", "venv"}
SKIP_DIR_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache"}
SKIP_FILE_NAMES = {".DS_Store"}
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_FILES = 1000
MAX_SCRIPT_BYTES = 20 * 1024
STDLIB_ROOTS = set(sys.stdlib_module_names) | {"__future__"}


class LintError(Exception):
    """Raised when the skill package violates a distribution rule."""


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def skill_root() -> Path:
    return repo_root() / "skills" / "iac-guardrails"


def parse_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---\n"):
        raise LintError("SKILL.md must start with YAML frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise LintError("SKILL.md frontmatter is not closed")
    data: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line or line.startswith(" ") or line.startswith("-"):
            continue
        key, _, value = line.partition(":")
        data[key.strip()] = value.strip()
    return data


def iter_skill_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIR_NAMES for part in path.parts):
            continue
        if path.is_dir():
            if path.name in FORBIDDEN_DIR_NAMES:
                raise LintError(f"forbidden directory in skill: {path.relative_to(root)}")
            continue
        if path.name in SKIP_FILE_NAMES or path.suffix == ".pyc":
            continue
        files.append(path)
    return files


def _lint_script_source(name: str, source: str) -> None:
    extra = set()
    tree = ast.parse(source, filename=name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            extra.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            extra.add(node.module.split(".")[0])
    extra -= STDLIB_ROOTS
    if extra:
        raise LintError(f"{name} imports non-stdlib modules: {sorted(extra)}")
    if "__file__" in source:
        raise LintError(f"{name} must not read sibling files via __file__")
    if any(token in source for token in ("references/", "templates/", "SKILL.md")):
        raise LintError(f"{name} must not read sibling skill files")


def lint_skill_tree(root: Path) -> None:
    skill_md = root / "SKILL.md"
    if not skill_md.is_file():
        raise LintError("SKILL.md is missing from the skill root")
    text = skill_md.read_text(encoding="utf-8")
    meta = parse_frontmatter(text)
    if not meta.get("name") or not meta.get("description"):
        raise LintError("SKILL.md frontmatter must include name and description")
    if "http://" in text or "https://" in text:
        raise LintError("SKILL.md must not contain external URLs")

    files = iter_skill_files(root)
    if len(files) >= MAX_FILES:
        raise LintError(f"skill contains {len(files)} files; limit is {MAX_FILES}")
    total = sum(path.stat().st_size for path in files)
    if total >= MAX_ZIP_BYTES:
        raise LintError(f"skill size {total} exceeds {MAX_ZIP_BYTES} bytes")

    for path in files:
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            raise LintError(f"forbidden binary extension: {path.relative_to(root)}")
        if any(part in FORBIDDEN_DIR_NAMES for part in path.parts):
            raise LintError(f"forbidden path component: {path.relative_to(root)}")
        if path.parent.name == "scripts" or "scripts" in path.relative_to(root).parts:
            if path.stat().st_size >= MAX_SCRIPT_BYTES:
                raise LintError(f"script exceeds 20 KB: {path.relative_to(root)}")
            if path.suffix == ".py":
                _lint_script_source(path.name, path.read_text(encoding="utf-8"))


def lint_zip(zip_path: Path) -> None:
    if zip_path.stat().st_size >= MAX_ZIP_BYTES:
        raise LintError("zip exceeds 50 MB")
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        if len(names) >= MAX_FILES:
            raise LintError("zip contains 1000 or more files")
        if "SKILL.md" not in names:
            raise LintError("zip root must contain SKILL.md")
        skill_text = archive.read("SKILL.md").decode("utf-8")
        meta = parse_frontmatter(skill_text)
        if not meta.get("name") or not meta.get("description"):
            raise LintError("zip SKILL.md frontmatter must include name and description")
        if "http://" in skill_text or "https://" in skill_text:
            raise LintError("zip SKILL.md must not contain external URLs")
        for info in archive.infolist():
            name = info.filename
            suffix = Path(name).suffix.lower()
            if suffix in FORBIDDEN_SUFFIXES:
                raise LintError(f"forbidden binary in zip: {name}")
            if any(part in FORBIDDEN_DIR_NAMES for part in Path(name).parts):
                raise LintError(f"forbidden path in zip: {name}")
            if name.startswith("scripts/") and info.file_size >= MAX_SCRIPT_BYTES:
                raise LintError(f"zip script exceeds 20 KB: {name}")
            if name.startswith("scripts/") and name.endswith(".py"):
                _lint_script_source(Path(name).name, archive.read(name).decode("utf-8"))


def build_zip(output: Path) -> Path:
    root = skill_root()
    lint_skill_tree(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    files = iter_skill_files(root)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(root).as_posix())
    lint_zip(output)
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and lint the iac-guardrails skill zip.")
    parser.add_argument("--output", default=str(repo_root() / "dist" / "iac-guardrails-skill.zip"))
    parser.add_argument("--lint-only", action="store_true")
    args = parser.parse_args(argv)
    output = Path(args.output)
    try:
        if args.lint_only:
            if output.is_file():
                lint_zip(output)
            else:
                lint_skill_tree(skill_root())
        else:
            build_zip(output)
            print(f"wrote {output}")
        print("lint: ok")
    except LintError as exc:
        print(f"lint: failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
