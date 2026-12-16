"""Benchmark cases: `eval/cases/<id>/case.toml` (+ optional `log.txt` for recorded failures)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CATEGORIES = ("compile", "warning", "link", "cmake", "cross", "test", "infra")
EXPECTS = ("fix", "escalate")


class CaseError(ValueError):
    pass


@dataclass(frozen=True)
class Edit:
    """Replace exactly one occurrence of `find` in `file` (a path relative to the repo root)."""

    file: str
    find: str
    replace: str


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    category: str
    expect: str
    presets: tuple[str, ...]
    edits: tuple[Edit, ...] = ()
    recorded_log: str | None = None  # infra cases: the failing log the agent sees
    notes: str = ""
    difficulty: str = "medium"
    tags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def recorded(self) -> bool:
        return self.recorded_log is not None


def load_case(case_dir: Path) -> Case:
    path = case_dir / "case.toml"
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise CaseError(f"{path}: {err}") from err
    case_id = data.get("id", case_dir.name)
    if case_id != case_dir.name:
        raise CaseError(f"{path}: id {case_id!r} must match the directory name")
    category = data.get("category")
    if category not in CATEGORIES:
        raise CaseError(f"{path}: category must be one of {', '.join(CATEGORIES)}")
    expect = data.get("expect", "escalate" if category == "infra" else "fix")
    if expect not in EXPECTS:
        raise CaseError(f"{path}: expect must be one of {', '.join(EXPECTS)}")
    edits = tuple(Edit(e["file"], e["find"], e["replace"]) for e in data.get("break", []))
    log_file = case_dir / "log.txt"
    recorded = log_file.read_text() if log_file.is_file() else None
    if not edits and recorded is None:
        raise CaseError(f"{path}: needs [[break]] edits or a recorded log.txt")
    if edits and recorded is not None:
        raise CaseError(f"{path}: either [[break]] edits or log.txt, not both")
    presets = tuple(data.get("presets", ["host-debug"]))
    return Case(
        id=case_id,
        title=data.get("title", case_id),
        category=category,
        expect=expect,
        presets=presets,
        edits=edits,
        recorded_log=recorded,
        notes=data.get("notes", ""),
        difficulty=data.get("difficulty", "medium"),
        tags=tuple(data.get("tags", [])),
    )


def load_cases(root: Path, only: list[str] | None = None) -> list[Case]:
    dirs = sorted(p for p in root.iterdir() if (p / "case.toml").is_file())
    cases = [load_case(d) for d in dirs]
    if only:
        wanted = set(only)
        cases = [c for c in cases if c.id in wanted or c.category in wanted]
        missing = wanted - {c.id for c in cases} - {c.category for c in cases}
        if missing:
            raise CaseError(f"no such case or category: {', '.join(sorted(missing))}")
    return cases


def apply_edits(root: Path, edits: tuple[Edit, ...], reverse: bool = False) -> None:
    """Apply (or undo) the edits; each `find` must occur exactly once."""
    for edit in reversed(edits) if reverse else edits:
        path = root / edit.file
        text = path.read_text()
        old, new = (edit.replace, edit.find) if reverse else (edit.find, edit.replace)
        count = text.count(old)
        if count != 1:
            raise CaseError(f"{edit.file}: expected the text exactly once, found it {count} times:"
                            f"\n{old}")
        path.write_text(text.replace(old, new, 1))
