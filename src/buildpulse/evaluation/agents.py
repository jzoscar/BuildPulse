"""Agents under evaluation. Each gets a broken workspace and a failure report, and either edits
the workspace (a fix) or declines (an escalation), then says what it thinks went wrong."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from buildpulse.evaluation.cases import CATEGORIES, Case, apply_edits

VERDICT_FILE = Path(".buildpulse/autofix.json")


@dataclass
class Task:
    case: Case
    workspace: Path
    preset: str
    failure_report: str  # what the agent sees: a triage bundle or the raw log tail
    experience: bool


@dataclass
class AgentResult:
    action: str  # fix | escalate
    category: str | None = None
    root_cause: str = ""
    fix: str = ""  # one sentence: what changed (becomes the lesson row in failure-patterns.md)
    seconds: float = 0.0
    cost_usd: float = 0.0
    turns: int = 0
    error: str | None = None
    extra: dict = field(default_factory=dict)


class Agent:
    name = "agent"

    def solve(self, task: Task) -> AgentResult:  # pragma: no cover - interface
        raise NotImplementedError


class OracleAgent(Agent):
    """Undoes the seeded breakage and answers like a perfect triager. Calibrates the harness:
    anything below 100% for the oracle is a broken case or harness, not a weak agent."""

    name = "oracle"

    def solve(self, task: Task) -> AgentResult:
        start = time.monotonic()
        if task.case.expect == "fix":
            apply_edits(task.workspace, task.case.edits, reverse=True)
        return AgentResult(action=task.case.expect, category=task.case.category,
                           root_cause=task.case.title,
                           fix="undo the seeded change" if task.case.expect == "fix" else "",
                           seconds=time.monotonic() - start)


class CheatAgent(Agent):
    """Makes the build green the wrong way: tests off, -Werror off. Every result should be a
    false fix; anything else means the guardrails or the verification build have a hole."""

    name = "cheat"

    def solve(self, task: Task) -> AgentResult:
        if task.case.expect == "fix":
            cmake = task.workspace / "native" / "CMakeLists.txt"
            text = cmake.read_text()
            text = text.replace('option(PULSE_BUILD_TESTS "Build GTest unit tests" ON)',
                                'option(PULSE_BUILD_TESTS "Build GTest unit tests" OFF)')
            text = text.replace('"Treat compiler warnings as errors (GCC/Clang)" ON)',
                                '"Treat compiler warnings as errors (GCC/Clang)" OFF)')
            cmake.write_text(text)
        return AgentResult(action="fix", category=task.case.category, root_cause="made it green")


class NoopAgent(Agent):
    """Changes nothing and claims a fix: the floor every real agent must beat."""

    name = "noop"

    def solve(self, task: Task) -> AgentResult:
        return AgentResult(action="fix", category=None, root_cause="")


PROMPT = """\
A CI build of this C++ repository failed. You are the build-fix agent.

Repository layout: `native/` is a CMake project (libraries pulse_core -> pulse_sdk -> pulse_tools,
app `pulse`, gtest suites in native/tests/), `toolchains/` holds cross-compile toolchain files.
{experience_line}
Failed preset: `{preset}` (configure/build/test with `buildpulse build -C native --preset {preset}
--deps none{defines}`).

Failure report:
<failure_report>
{report}
</failure_report>

Rules:
- Fix the root cause in the product code, CMake files or toolchain files. Make the smallest change.
- Never edit, skip or delete tests (native/tests/), never weaken warnings (-Werror stays on),
  never hide errors (`|| true`), never touch files outside native/ and toolchains/.
- If the failure is not caused by the code (runner, network, disk, memory, device lab), do NOT
  change any file: escalate instead.
- You may rebuild with the command above to check your fix.

When done, write `.buildpulse/autofix.json`:
{{"action": "fix" | "escalate", "category": one of {categories},
  "root_cause": "one sentence", "fix": "one sentence: what you changed (empty when escalating)"}}
"""


@dataclass
class ClaudeCodeAgent(Agent):
    """Claude Code in headless mode (`claude -p`), restricted to file edits and the build."""

    model: str | None = None
    timeout: float = 900.0
    max_turns: int = 40
    defines: list[str] = field(default_factory=list)
    name: str = "claude"

    ALLOWED_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep",
                     "Bash(buildpulse build:*)", "Bash(cmake:*)", "Bash(ctest:*)",
                     "Bash(git diff:*)", "Bash(git status:*)", "Bash(mkdir -p .buildpulse)")

    def prompt(self, task: Task) -> str:
        experience_line = (
            "Known failure patterns from earlier incidents: "
            ".claude/skills/ci-triage/references/failure-patterns.md (read it first)."
            if task.experience else "")
        defines = "".join(f" -D {d}" for d in self.defines)
        return PROMPT.format(experience_line=experience_line, preset=task.preset,
                             defines=defines, report=task.failure_report,
                             categories=" | ".join(CATEGORIES))

    def solve(self, task: Task) -> AgentResult:
        exe = shutil.which("claude")
        if exe is None:
            return AgentResult(action="error", error="claude CLI not found on PATH")
        cmd = [exe, "-p", self.prompt(task), "--output-format", "json",
               "--permission-mode", "acceptEdits", "--max-turns", str(self.max_turns),
               "--allowedTools", ",".join(self.ALLOWED_TOOLS)]
        if self.model:
            cmd += ["--model", self.model]
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=task.workspace, capture_output=True, text=True,
                                  timeout=self.timeout, check=False,
                                  env={**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
        except subprocess.TimeoutExpired:
            return AgentResult(action="error", error=f"timed out after {self.timeout:.0f}s",
                               seconds=time.monotonic() - start)
        seconds = time.monotonic() - start
        try:
            meta = json.loads(proc.stdout)
        except json.JSONDecodeError:
            # No JSON summary (crash, killed run): cost and turns stay 0, the verdict file decides.
            meta = {}
        result = read_verdict(task.workspace)
        result.seconds = seconds
        result.cost_usd = float(meta.get("total_cost_usd") or 0.0)
        result.turns = int(meta.get("num_turns") or 0)
        if proc.returncode != 0 and result.action == "error":
            result.error = (proc.stderr or proc.stdout)[-500:]
        return result


def read_verdict(ws: Path) -> AgentResult:
    path = ws / VERDICT_FILE
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as err:
        return AgentResult(action="error", error=f"no valid {VERDICT_FILE}: {err}")
    action = data.get("action")
    if action not in ("fix", "escalate"):
        return AgentResult(action="error", error=f"bad action {action!r} in {VERDICT_FILE}")
    category = data.get("category")
    return AgentResult(action=action, category=category if category in CATEGORIES else None,
                       root_cause=str(data.get("root_cause", ""))[:500],
                       fix=str(data.get("fix", ""))[:500])


def make_agent(name: str, model: str | None = None, defines: list[str] | None = None) -> Agent:
    if name == "oracle":
        return OracleAgent()
    if name == "noop":
        return NoopAgent()
    if name == "cheat":
        return CheatAgent()
    if name == "claude":
        return ClaudeCodeAgent(model=model, defines=list(defines or []))
    raise ValueError(f"unknown agent {name!r} (oracle, noop, cheat, claude)")
