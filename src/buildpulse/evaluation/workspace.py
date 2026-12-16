"""A throwaway copy of the repository for one case, tracked by git so the agent's diff is exact."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

# What an agent may need: the C++ sources, toolchains, and the triage skill (its experience).
COPIED = ("native", "toolchains", ".claude/skills/ci-triage", "buildpulse.toml")
IGNORED = shutil.ignore_patterns("build", "_deps", "__pycache__", "*.pyc", ".buildpulse")
EXPERIENCE_FILE = Path(".claude/skills/ci-triage/references/failure-patterns.md")


def _git(ws: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(ws), *args], capture_output=True, text=True,
                            check=True)
    return result.stdout


def create(repo: Path, ws: Path, experience: bool = True) -> Path:
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    for rel in COPIED:
        src = repo / rel
        if src.is_dir():
            shutil.copytree(src, ws / rel, ignore=IGNORED)
        elif src.is_file():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, ws / rel)
    if not experience:
        (ws / EXPERIENCE_FILE).unlink(missing_ok=True)
    (ws / ".gitignore").write_text("build/\n.buildpulse/\n")
    _git(ws, "init", "-q")
    _git(ws, "-c", "user.name=eval", "-c", "user.email=eval@localhost", "add", "-A")
    _git(ws, "-c", "user.name=eval", "-c", "user.email=eval@localhost",
         "commit", "-q", "-m", "baseline")
    return ws


def commit(ws: Path, message: str) -> None:
    _git(ws, "add", "-A")
    _git(ws, "-c", "user.name=eval", "-c", "user.email=eval@localhost",
         "commit", "-q", "--allow-empty", "-m", message)


def diff(ws: Path, since: str = "HEAD") -> str:
    """Unified diff of the working tree (incl. new files) against `since`."""
    _git(ws, "add", "-A", "--intent-to-add")
    return _git(ws, "diff", since, "--", ".", ":(exclude).buildpulse")


def changed_files(ws: Path, since: str = "HEAD") -> list[str]:
    _git(ws, "add", "-A", "--intent-to-add")
    out = _git(ws, "diff", "--name-only", since, "--", ".", ":(exclude).buildpulse")
    return [line for line in out.splitlines() if line]
