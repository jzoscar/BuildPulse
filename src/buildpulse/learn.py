"""Experience capture: turn a verified fix into a row of failure-patterns.md.

The knowledge base the build-fix agent reads first (`buildpulse explain`, the ci-triage skill)
is a Markdown table that people can review in a PR like any other change. A lesson is added only
when it is new: a row whose symptom and location already match an existing row (same word
overlap `buildpulse explain` uses for recall) is a duplicate and is skipped.

Where lessons come from:
- a scored benchmark run (`buildpulse learn --from eval/results/<run>/results.json`): only cases
  judged `fixed` (verified by a clean rebuild with the hidden tests, no guardrail violation);
- a fix PR (`buildpulse learn --symptom ... --where ... --root-cause ... --fix ...`): the
  ci-triage skill adds the row in the same PR as the fix, so the reviewer approves both.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from buildpulse.commands.explain import Pattern, load_patterns, rank_patterns

DEFAULT_PATTERNS = Path(".claude/skills/ci-triage/references/failure-patterns.md")
DUPLICATE_SCORE = 0.5

_PATH_COLON = re.compile(r"(?:[\w./\\-]+/)?([\w.-]+\.(?:c|cc|cpp|cxx|h|hpp|cmake|txt)):\d+(?::\d+)?")
_HEX = re.compile(r"\b0x[0-9a-fA-F]+\b")
_TOOL_PATH = re.compile(r"^\S*/(ld|collect2|ld\.\w+)(?=:)")
_QUOTED = re.compile(r"[‘'`\"]([^’'`\"]{2,240})[’'`\"]")
_HEADER = re.compile(r"\b[\w/]+\.(?:h|hpp|hh)\b")
_CMAKE_PROBE = re.compile(r"cmTC_\w+")
_FLAG = re.compile(r"-W[\w=-]+")


@dataclass
class Outcome:
    pattern: Pattern
    added: bool
    duplicate_of: Pattern | None = None


def _cell(text: str) -> str:
    text = " ".join(text.split())
    return text.replace("|", "\\|")


def normalise_symptom(fatal: str) -> str:
    """A diagnostic line without the build-tree path, line numbers and addresses."""
    text = _TOOL_PATH.sub(r"\1", fatal.strip())
    text = _PATH_COLON.sub(r"\1", text)
    text = _HEX.sub("0x…", text)
    text = _CMAKE_PROBE.sub("cmTC_*", text)
    return " ".join(text.split())[:400]


def key_terms(symptom: str) -> set[str]:
    """What identifies a diagnostic: quoted names, headers, -W flags (lower case). The file the
    error is in, the line number and the wording around them are left out, so the same mistake
    in another file still counts as known."""
    head = symptom.split(":", 1)[0].strip().lower() if ":" in symptom else ""
    terms = {q.strip().lower() for q in _QUOTED.findall(symptom)}
    terms |= {h.lower().rsplit("/", 1)[-1] for h in _HEADER.findall(symptom)}
    terms |= {f.lower().rstrip("=") for f in _FLAG.findall(symptom)}
    return {t for t in terms if t and t != head}


def find_duplicate(patterns: list[Pattern], candidate: Pattern,
                   threshold: float = DUPLICATE_SCORE) -> Pattern | None:
    """The known pattern that already explains this symptom, if any."""
    key = key_terms(candidate.symptom)
    if not key:
        best = rank_patterns(patterns, f"{candidate.symptom} {candidate.where}", top=1)
        return best[0] if best and best[0].score >= threshold else None
    best_score, best = 0.0, None
    for p in patterns:
        known = key_terms(p.symptom.replace("\\|", "|"))
        score = len(key & known) / len(key)
        if score > best_score:
            best_score, best = score, p
    return best if best_score >= threshold else None


def add(path: Path, candidate: Pattern, threshold: float = DUPLICATE_SCORE,
        write: bool = True, pending: list[Pattern] | None = None) -> Outcome:
    """Append `candidate` unless a known row (or one in `pending`, for dry runs) covers it."""
    patterns = load_patterns(path) + list(pending or [])
    dup = find_duplicate(patterns, candidate, threshold)
    if dup is not None:
        return Outcome(candidate, added=False, duplicate_of=dup)
    if write:
        _append_row(path, candidate)
    if pending is not None:
        pending.append(candidate)
    return Outcome(candidate, added=True)


def _append_row(path: Path, p: Pattern) -> None:
    row = f"| {_cell(p.symptom)} | {_cell(p.where)} | {_cell(p.root_cause)} | {_cell(p.fix)} |"
    lines = path.read_text().splitlines() if path.is_file() else []
    start = next((i for i, ln in enumerate(lines) if ln.strip().lower() == "## patterns"), None)
    if start is None:
        lines += ["", "## Patterns", "", "| Symptom | Where | Root cause | Fix |",
                  "|---|---|---|---|", row]
    else:
        end = start + 1
        last_row = None
        while end < len(lines) and not lines[end].startswith("## "):
            if lines[end].startswith("|"):
                last_row = end
            end += 1
        if last_row is None:
            lines[start + 1:start + 1] = ["", "| Symptom | Where | Root cause | Fix |",
                                          "|---|---|---|---|", row]
        else:
            lines.insert(last_row + 1, row)
    path.write_text("\n".join(lines) + "\n")


def from_results(results: dict) -> list[Pattern]:
    """Lesson candidates from the verified fixes of a benchmark run."""
    out = []
    for case in results.get("cases", []):
        if case.get("verdict") != "fixed" or not case.get("fatal_line"):
            continue
        files = ", ".join(case.get("files_changed", [])[:3])
        where = f"{case.get('preset') or '?'} ({case['category']})" + (f", {files}" if files else "")
        fix = case.get("fix") or f"changed {files}"
        out.append(Pattern(normalise_symptom(case["fatal_line"]), where,
                           case.get("root_cause") or "-", f"{fix} (verified: eval {case['case']})"))
    return out
