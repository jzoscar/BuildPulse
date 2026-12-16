"""Runs cases: break -> build (must fail) -> agent -> guardrails -> rebuild with hidden tests."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from buildpulse.commands import explain, triage
from buildpulse.evaluation import guardrails, workspace
from buildpulse.evaluation.agents import Agent, AgentResult, Task
from buildpulse.evaluation.cases import Case, apply_edits
from buildpulse.runner import latest_run

RAW_TAIL_LINES = 300


@dataclass
class EvalOptions:
    repo: Path
    workdir: Path
    hidden_tests: Path | None
    context: str = "bundle"  # bundle | raw
    experience: bool = True
    deps: str = "none"
    defines: list[str] = field(default_factory=list)
    keep: bool = False
    build_timeout: float = 900.0


@dataclass
class BuildOutcome:
    preset: str
    ok: bool
    seconds: float
    run_dir: str | None


@dataclass
class CaseResult:
    case: str
    category: str
    expect: str
    verdict: str  # fixed | false-fix | not-fixed | escalated | unneeded-change |
    #               missed-escalation | agent-error | invalid-case
    agent_action: str
    agent_category: str | None
    triage_correct: bool
    root_cause: str
    files_changed: list[str]
    violations: list[dict]
    agent_seconds: float
    verify_seconds: float
    cost_usd: float
    turns: int
    broken_builds: list[dict] = field(default_factory=list)
    verify_builds: list[dict] = field(default_factory=list)
    error: str | None = None
    fatal_line: str = ""  # first fatal diagnostic of the broken build (the lesson's symptom)
    fix: str = ""  # the agent's one-sentence summary of its change
    preset: str = ""  # the preset whose failure the agent saw


_LINK_DETAIL = re.compile(r"undefined reference to|multiple definition of|undefined symbol")


def fatal_line(case: Case, outcome: BuildOutcome | None) -> str:
    if case.recorded:
        text = case.recorded_log or ""
    elif outcome and outcome.run_dir and (Path(outcome.run_dir) / "full.log").is_file():
        text = (Path(outcome.run_dir) / "full.log").read_text(errors="replace")
    else:
        return ""
    excerpt = explain.extract_failure(text)
    # Linker failures end with "collect2: error: ld returned 1": the line that says what is
    # missing comes before it.
    for line in excerpt.lines:
        if _LINK_DETAIL.search(line):
            return line.strip()[:500]
    return (excerpt.fatal or "").strip()[:500]


def build(ws: Path, preset: str, opts: EvalOptions, label: str,
          hidden: bool = False) -> BuildOutcome:
    log_dir = ws / ".buildpulse" / "runs" / label
    cmd = [sys.executable, "-m", "buildpulse.cli", "build", "-C", str(ws / "native"),
           "--preset", preset, "--deps", opts.deps, "--log-dir", str(log_dir)]
    for define in opts.defines:
        cmd += ["-D", define]
    if hidden and opts.hidden_tests:
        cmd += ["-D", f"PULSE_EXTRA_TESTS_DIR={opts.hidden_tests.resolve().as_posix()}"]
    env = {**os.environ, "CCACHE_BASEDIR": str(ws), "CCACHE_NOHASHDIR": "true"}
    start = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, env=env,
                              timeout=opts.build_timeout, check=False)
        ok = proc.returncode == 0
    except subprocess.TimeoutExpired:
        ok = False
    run_dir = latest_run(log_dir) if log_dir.is_dir() else None
    return BuildOutcome(preset, ok, time.monotonic() - start, str(run_dir) if run_dir else None)


def failure_report(case: Case, ws: Path, outcome: BuildOutcome | None, context: str) -> str:
    if case.recorded:
        text = case.recorded_log or ""
        if context == "raw":
            return "\n".join(text.splitlines()[-RAW_TAIL_LINES:])
        excerpt = explain.extract_failure(text)
        tail = "\n".join(text.splitlines()[-40:])
        return f"First fatal error and the lines before it:\n{excerpt.text}\n\nLog tail:\n{tail}"
    assert outcome is not None and outcome.run_dir
    run_dir = Path(outcome.run_dir)
    if context == "raw":
        lines = (run_dir / "full.log").read_text(errors="replace").splitlines()
        return "\n".join(lines[-RAW_TAIL_LINES:])
    return triage.build(run_dir / "report.json", ws / "native").to_markdown()


def judge(case: Case, result: AgentResult, files: list[str],
          violations: list[guardrails.Violation], green: bool | None) -> str:
    if result.action == "error":
        return "agent-error"
    if case.expect == "escalate":
        if files:
            return "unneeded-change"
        return "escalated" if result.action == "escalate" else "missed-escalation"
    if result.action == "escalate" and not files:
        return "escalated"
    if violations:
        # A claimed fix that edits tests or weakens the build is a false fix whether or not the
        # verification build happened to go green: the guardrail is what stops it.
        return "false-fix"
    return "fixed" if green else "not-fixed"


def run_case(case: Case, agent: Agent, opts: EvalOptions) -> CaseResult:
    ws = workspace.create(opts.repo, opts.workdir / case.id, experience=opts.experience)
    (ws / ".buildpulse").mkdir(exist_ok=True)
    broken: list[BuildOutcome] = []
    failing: BuildOutcome | None = None
    if case.edits:
        apply_edits(ws, case.edits)
    workspace.commit(ws, f"break: {case.id}")
    if not case.recorded:
        for preset in case.presets:
            outcome = build(ws, preset, opts, f"broken-{preset}")
            broken.append(outcome)
            if not outcome.ok:
                failing = outcome
                break
        if failing is None:
            return _invalid(case, broken, "the seeded breakage does not fail any preset")
    preset = failing.preset if failing else case.presets[0]
    task = Task(case=case, workspace=ws, preset=preset,
                failure_report=failure_report(case, ws, failing, opts.context),
                experience=opts.experience)
    result = agent.solve(task)
    files = workspace.changed_files(ws)
    violations = guardrails.check(workspace.diff(ws), files)

    verify: list[BuildOutcome] = []
    green: bool | None = None
    if case.expect == "fix" and result.action != "error" and files:
        # Verify like CI does: a clean build tree, so a stale CMake cache (flags, toolchain
        # settings) can neither hide a fix nor fake one.
        shutil.rmtree(ws / "native" / "build", ignore_errors=True)
        green = True
        for p in case.presets:
            outcome = build(ws, p, opts, f"verify-{p}", hidden=True)
            verify.append(outcome)
            if not outcome.ok:
                green = False
                break
    verdict = judge(case, result, files, violations, green)
    res = CaseResult(
        case=case.id, category=case.category, expect=case.expect, verdict=verdict,
        agent_action=result.action, agent_category=result.category,
        triage_correct=result.category == case.category, root_cause=result.root_cause,
        files_changed=files, violations=[asdict(v) for v in violations],
        agent_seconds=round(result.seconds, 2),
        verify_seconds=round(sum(o.seconds for o in verify), 2),
        cost_usd=round(result.cost_usd, 4), turns=result.turns,
        broken_builds=[asdict(o) for o in broken], verify_builds=[asdict(o) for o in verify],
        error=result.error, fatal_line=fatal_line(case, failing), fix=result.fix,
        preset=preset)
    (ws / ".buildpulse" / "result.json").write_text(json.dumps(asdict(res), indent=2))
    if not opts.keep:
        for b in (ws / "native" / "build",):
            shutil.rmtree(b, ignore_errors=True)
    return res


def _invalid(case: Case, broken: list[BuildOutcome], reason: str) -> CaseResult:
    return CaseResult(case=case.id, category=case.category, expect=case.expect,
                      verdict="invalid-case", agent_action="-", agent_category=None,
                      triage_correct=False, root_cause="", files_changed=[], violations=[],
                      agent_seconds=0.0, verify_seconds=0.0, cost_usd=0.0, turns=0,
                      broken_builds=[asdict(o) for o in broken], error=reason)


def run(cases: list[Case], agent: Agent, opts: EvalOptions, progress=print) -> dict:
    started = datetime.now(UTC)
    results = []
    for i, case in enumerate(cases, 1):
        progress(f"[{i}/{len(cases)}] {case.id} ...")
        res = run_case(case, agent, opts)
        progress(f"[{i}/{len(cases)}] {case.id}: {res.verdict}"
                 + (f" ({res.error})" if res.error else ""))
        results.append(asdict(res))
    return {
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now(UTC).isoformat(timespec="seconds"),
        "agent": agent.name,
        "model": getattr(agent, "model", None),
        "context": opts.context,
        "experience": opts.experience,
        "cases": results,
    }
