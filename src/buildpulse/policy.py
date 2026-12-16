"""Autonomy policy for the build-fix agent: `autofix-policy.toml`.

Per failure category, how far the agent may go on its own:

    L0  suggest   comment on the PR with the root cause and a suggested fix (buildpulse explain)
    L1  propose   open a fix PR; a human reviews and merges
    L2  auto      open a fix PR and enable auto-merge: it merges once every required check is green

A category earns its level on the benchmark (`buildpulse eval`, thresholds in
`evaluation/report.py`), never by assertion: `buildpulse policy update --from results.json`
rewrites the file from a scored run. `buildpulse policy set <category> L0 --reason ...` demotes
a category by hand, for example after a reverted auto-fix. Infrastructure failures stay at L0.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from buildpulse.evaluation.cases import CATEGORIES

DEFAULT_PATH = Path("autofix-policy.toml")
LEVELS = ("L0", "L1", "L2")
DEFAULT_LEVEL = "L0"

# `buildpulse triage` categories -> benchmark categories.
TRIAGE_TO_CATEGORY = {
    "compile": "compile",
    "link": "link",
    "configure": "cmake",
    "test": "test",
    "dependencies": "infra",
    "infrastructure": "infra",
    "command": "infra",
}


@dataclass
class Policy:
    levels: dict[str, str] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    source: str = ""
    updated: str = ""

    def level(self, category: str) -> str:
        category = TRIAGE_TO_CATEGORY.get(category, category)
        if category == "infra":
            return "L0"
        return self.levels.get(category, DEFAULT_LEVEL)


def load(path: Path = DEFAULT_PATH) -> Policy:
    if not path.is_file():
        return Policy()
    data = tomllib.loads(path.read_text())
    levels = {k: v for k, v in data.get("levels", {}).items() if v in LEVELS}
    return Policy(levels=levels, notes=dict(data.get("notes", {})),
                  source=data.get("source", ""), updated=data.get("updated", ""))


def dump(policy: Policy) -> str:
    out = [
        "# Autonomy of the build-fix agent per failure category (see src/buildpulse/policy.py).",
        "#   L0 = comment with the root cause, L1 = open a fix PR for review,",
        "#   L2 = open a fix PR with auto-merge (merges only when every required check is green).",
        "# Earned on the benchmark: `buildpulse policy update --from eval/results/<run>/results.json`.",
        "# Demote by hand: `buildpulse policy set <category> L0 --reason \"reverted #123\"`.",
        "",
        f"source = {json.dumps(policy.source, ensure_ascii=False)}",
        f"updated = {json.dumps(policy.updated)}",
        "",
        "[levels]",
    ]
    out += [f'{cat} = "{policy.level(cat)}"' for cat in CATEGORIES]
    if policy.notes:
        out += ["", "[notes]"]
        out += [f"{cat} = {json.dumps(note, ensure_ascii=False)}" for cat, note in sorted(policy.notes.items())]
    return "\n".join(out) + "\n"


CALIBRATION_AGENTS = ("oracle", "noop", "cheat")


def from_results(results: dict, source: str) -> Policy:
    """Levels earned by a scored run. Calibration agents prove the harness, not an agent."""
    from buildpulse.evaluation import report

    if results.get("agent") in CALIBRATION_AGENTS:
        raise ValueError(f"{results['agent']!r} is a calibration agent: its scores say the "
                         "harness works, not that an agent may act on its own")

    cats = report.by_category(results["cases"])
    levels = {cat: stats["level"] for cat, stats in cats.items()}
    notes = {}
    for cat, stats in cats.items():
        fix = stats["fix_rate"]
        notes[cat] = (f"{stats['cases']} cases, fix rate "
                      f"{'-' if fix is None else f'{fix * 100:.0f}%'}, "
                      f"{stats['counts']['false-fix']} false fixes")
    agent = results.get("agent", "?") + (f" ({results['model']})" if results.get("model") else "")
    return Policy(levels=levels, notes=notes, source=f"{source} · agent {agent}",
                  updated=date.today().isoformat())


def set_level(policy: Policy, category: str, level: str, reason: str) -> Policy:
    if category not in CATEGORIES:
        raise ValueError(f"unknown category {category!r} ({', '.join(CATEGORIES)})")
    if level not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}")
    policy.levels[category] = level
    policy.notes[category] = f"set to {level} by hand: {reason}"
    policy.updated = date.today().isoformat()
    return policy
