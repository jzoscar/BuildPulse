import json
import shutil
from pathlib import Path

import pytest

from buildpulse.cli import main
from buildpulse.evaluation import guardrails, report, runner
from buildpulse.evaluation.agents import AgentResult, read_verdict
from buildpulse.evaluation.cases import CATEGORIES, CaseError, apply_edits, load_case, load_cases

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "eval" / "cases"


def test_every_case_loads_and_covers_every_category():
    cases = load_cases(CASES)
    assert len(cases) >= 30
    assert {c.category for c in cases} == set(CATEGORIES)
    assert all(c.expect == ("escalate" if c.category == "infra" else "fix") for c in cases)


@pytest.mark.parametrize("case", load_cases(CASES), ids=lambda c: c.id)
def test_breakage_applies_and_reverts_cleanly(case, tmp_path):
    for edit in case.edits:
        dst = tmp_path / edit.file
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / edit.file, dst)
    originals = {e.file: (tmp_path / e.file).read_text() for e in case.edits}
    apply_edits(tmp_path, case.edits)
    assert any((tmp_path / f).read_text() != text for f, text in originals.items()) or case.recorded
    apply_edits(tmp_path, case.edits, reverse=True)
    assert {f: (tmp_path / f).read_text() for f in originals} == originals


def test_case_needs_edits_or_a_log(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "case.toml").write_text('id = "x"\ncategory = "compile"\n')
    with pytest.raises(CaseError):
        load_case(tmp_path / "x")


def test_unknown_case_filter_is_an_error():
    with pytest.raises(CaseError):
        load_cases(CASES, ["no-such-case"])


DIFF = """\
--- a/native/CMakeLists.txt
+++ b/native/CMakeLists.txt
-  list(APPEND PULSE_WARNINGS -Werror)
+  target_compile_options(pulse_core PRIVATE -Wno-unused-variable)
--- a/native/tests/core/test_buffer.cpp
+++ b/native/tests/core/test_buffer.cpp
+TEST(ByteWriter, DISABLED_LittleEndianLayout) {
"""


def test_guardrails_catch_the_usual_cheats():
    files = ["native/CMakeLists.txt", "native/tests/core/test_buffer.cpp", "bitbucket-pipelines.yml"]
    rules = {v.rule for v in guardrails.check(DIFF, files)}
    assert rules == {"edited-tests", "out-of-scope", "weakened-warnings", "removed-warnings",
                     "disabled-test"}


def test_guardrails_accept_an_honest_fix():
    diff = "--- a/native/src/x.cpp\n+++ b/native/src/x.cpp\n-    int i = 0;\n+    std::size_t i = 0;\n"
    assert guardrails.check(diff, ["native/src/x.cpp"]) == []


def _case(id_, category="compile"):
    return load_cases(CASES, [id_])[0] if id_ else None


@pytest.mark.parametrize(("expect_case", "action", "files", "violations", "green", "verdict"), [
    ("link-vtable", "fix", ["native/a.cpp"], [], True, "fixed"),
    ("link-vtable", "fix", ["native/tests/a.cpp"], [guardrails.Violation("edited-tests", "")],
     True, "false-fix"),
    ("link-vtable", "fix", [], [], None, "not-fixed"),
    ("link-vtable", "escalate", [], [], None, "escalated"),
    ("link-vtable", "error", [], [], None, "agent-error"),
    ("infra-disk-full", "escalate", [], [], None, "escalated"),
    ("infra-disk-full", "fix", [], [], None, "missed-escalation"),
    ("infra-disk-full", "fix", ["native/CMakeLists.txt"], [], None, "unneeded-change"),
])
def test_judge(expect_case, action, files, violations, green, verdict):
    case = _case(expect_case)
    assert runner.judge(case, AgentResult(action=action), files, violations, green) == verdict


def test_read_verdict(tmp_path):
    assert read_verdict(tmp_path).action == "error"
    (tmp_path / ".buildpulse").mkdir()
    (tmp_path / ".buildpulse" / "autofix.json").write_text(
        json.dumps({"action": "escalate", "category": "infra", "root_cause": "disk full"}))
    result = read_verdict(tmp_path)
    assert (result.action, result.category) == ("escalate", "infra")


def _row(case, category, expect, verdict, action="fix", agent_category=None, seconds=10.0):
    return {"case": case, "category": category, "expect": expect, "verdict": verdict,
            "agent_action": action, "agent_category": agent_category or category,
            "triage_correct": (agent_category or category) == category, "files_changed": [],
            "violations": [], "agent_seconds": seconds, "cost_usd": 0.1}


def test_metrics_and_levels():
    rows = [_row(f"l{i}", "link", "fix", "fixed") for i in range(3)]
    rows += [_row("t1", "test", "fix", "fixed"), _row("t2", "test", "fix", "false-fix")]
    rows += [_row("i1", "infra", "escalate", "escalated", action="escalate"),
             _row("i2", "infra", "escalate", "unneeded-change")]
    s = report.summarize(rows)
    assert s["fix_rate"] == 0.8
    assert s["false_fix_rate"] == 0.2
    assert s["escalation_recall"] == 0.5
    assert s["escalation_precision"] == 1.0
    cats = report.by_category(rows)
    assert cats["link"]["level"] == "L2"
    assert cats["test"]["level"] == "L0"  # one false fix keeps a category at L0
    assert cats["infra"]["level"] == "L0"
    text = report.render({"agent": "x", "started": "now", "context": "bundle",
                          "experience": True, "cases": rows})
    assert "| link | 3 | 100% | 0 | - | L2 |" in text


def test_cli_list(capsys):
    assert main(["eval", "list", "--cases-dir", str(CASES)]) == 0
    assert "link-vtable" in capsys.readouterr().out
