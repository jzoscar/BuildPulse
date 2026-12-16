from pathlib import Path

import pytest

from buildpulse import learn, policy
from buildpulse.cli import main
from buildpulse.commands.explain import Pattern, load_patterns

ROOT = Path(__file__).resolve().parents[1]


def _case(cid, category, verdict, **kw):
    base = {"case": cid, "category": category, "expect": "escalate" if category == "infra" else "fix",
            "verdict": verdict, "agent_action": "fix", "agent_category": category,
            "triage_correct": True, "root_cause": "rc", "files_changed": ["native/src/a.cpp"],
            "violations": [], "agent_seconds": 1.0, "verify_seconds": 1.0, "cost_usd": 0.1,
            "turns": 3, "fatal_line": "", "fix": "", "preset": "host-debug"}
    base.update(kw)
    return base


def _results(cases, agent="claude"):
    return {"agent": agent, "model": "claude-opus-5-5", "context": "bundle", "experience": True,
            "started": "2026-12-16T00:00:00+00:00", "cases": cases}


# --- policy -----------------------------------------------------------------------------------

def test_committed_policy_starts_at_human_review():
    pol = policy.load(ROOT / "autofix-policy.toml")
    assert pol.level("compile") == "L1"
    assert pol.level("infra") == "L0"


def test_missing_file_means_l0_everywhere(tmp_path):
    pol = policy.load(tmp_path / "none.toml")
    assert pol.level("compile") == "L0"


def test_triage_categories_map_to_benchmark_categories():
    pol = policy.Policy(levels={"cmake": "L2", "infra": "L2"})
    assert pol.level("configure") == "L2"
    # infra can never be raised, not even by editing the file
    assert pol.level("dependencies") == "L0"
    assert pol.level("infra") == "L0"


def test_levels_are_earned_on_the_benchmark():
    cases = ([_case(f"c{i}", "compile", "fixed") for i in range(3)]
             + [_case("l1", "link", "fixed"), _case("l2", "link", "not-fixed")]
             + [_case("t1", "test", "fixed"), _case("t2", "test", "false-fix")]
             + [_case("i1", "infra", "escalated")])
    pol = policy.from_results(_results(cases), "run.json")
    assert pol.level("compile") == "L2"   # 100%, 3 cases, no false fix
    assert pol.level("link") == "L1"      # 50%
    assert pol.level("test") == "L0"      # a false fix keeps it at L0
    assert pol.level("infra") == "L0"
    assert "claude-opus-5-5" in pol.source


def test_calibration_agents_cannot_earn_levels():
    with pytest.raises(ValueError, match="calibration"):
        policy.from_results(_results([_case("c", "compile", "fixed")], agent="oracle"), "x")


def test_dump_round_trips(tmp_path):
    pol = policy.Policy(levels={"compile": "L2", "link": "L1"}, notes={"link": 'say "hi"'},
                        source="run · 1", updated="2026-12-16")
    path = tmp_path / "p.toml"
    path.write_text(policy.dump(pol))
    back = policy.load(path)
    assert back.level("compile") == "L2" and back.level("link") == "L1"
    assert back.level("warning") == "L0"
    assert back.notes["link"] == 'say "hi"' and back.source == "run · 1"


def test_policy_cli_set_and_level(tmp_path, capsys):
    path = tmp_path / "p.toml"
    assert main(["policy", "set", "link", "L2", "--reason", "trial", "--file", str(path)]) == 0
    capsys.readouterr()
    assert main(["policy", "level", "link", "--file", str(path)]) == 0
    assert capsys.readouterr().out.strip() == "L2"
    assert main(["policy", "set", "nope", "L2", "--reason", "x", "--file", str(path)]) == 2


def test_policy_cli_update_writes_and_reports_changes(tmp_path, capsys):
    import json

    res = tmp_path / "results.json"
    res.write_text(json.dumps(_results([_case(f"c{i}", "compile", "fixed") for i in range(3)])))
    path = tmp_path / "p.toml"
    assert main(["policy", "update", "--from", str(res), "--write", "--file", str(path)]) == 0
    assert "compile: L0 -> L2" in capsys.readouterr().err
    assert policy.load(path).level("compile") == "L2"


# --- learn ------------------------------------------------------------------------------------

PATTERNS = """# Patterns

## Toolchains

| Job | Compiler |
|---|---|
| x | gcc |

## Patterns

| Symptom | Where | Root cause | Fix |
|---|---|---|---|
| `xmmintrin.h`: No such file | aarch64 cross | x86 intrinsics | guard them |

## Later section

text
"""


def test_normalise_symptom_drops_paths_lines_and_addresses():
    raw = ("/tmp/ws/native/src/core/checksum.cpp:6:10: fatal error: xmmintrin.h: No such file "
           "or directory")
    assert learn.normalise_symptom(raw) == "checksum.cpp: fatal error: xmmintrin.h: No such file or directory"
    ld = "/usr/lib/gcc-cross/bin/ld: main.cpp:(.text+0x1a2f): undefined reference to `f()'"
    assert learn.normalise_symptom(ld) == "ld: main.cpp:(.text+0x…): undefined reference to `f()'"


def test_key_terms_ignore_the_file_name():
    terms = learn.key_terms("measure.cpp: error: unused variable ‘threshold’ [-Werror=unused-variable]")
    assert terms == {"threshold", "-werror=unused-variable"}


def test_known_symptom_in_another_file_is_a_duplicate(tmp_path):
    path = tmp_path / "fp.md"
    path.write_text(PATTERNS)
    cand = Pattern("buffer.cpp: fatal error: xmmintrin.h: No such file or directory",
                   "linux-arm64", "x86 intrinsic", "guard")
    out = learn.add(path, cand)
    assert not out.added and out.duplicate_of.symptom.startswith("`xmmintrin.h`")
    assert path.read_text() == PATTERNS


def test_new_lesson_goes_at_the_end_of_the_patterns_table(tmp_path):
    path = tmp_path / "fp.md"
    path.write_text(PATTERNS)
    cand = Pattern("profile.cpp: error: control reaches end of non-void function [-Werror=return-type]",
                   "host-debug (warning)", "a | path returns nothing", "return the status")
    assert learn.add(path, cand).added
    rows = load_patterns(path)
    assert [r.symptom for r in rows][-1] == cand.symptom
    assert rows[-1].root_cause == "a | path returns nothing"
    assert "a \\| path returns nothing" in path.read_text()
    assert "## Later section" in path.read_text()
    # adding it again is a no-op
    assert not learn.add(path, cand).added


def test_dry_run_dedups_within_the_batch(tmp_path):
    path = tmp_path / "fp.md"
    path.write_text(PATTERNS)
    pending: list = []
    a = Pattern("x.cpp: error: ‘rx’ was not declared in this scope", "w", "r", "f")
    b = Pattern("y.cpp: error: ‘rx’ was not declared in this scope", "w", "r", "f")
    assert learn.add(path, a, write=False, pending=pending).added
    assert not learn.add(path, b, write=False, pending=pending).added
    assert path.read_text() == PATTERNS


def test_lessons_come_only_from_verified_fixes():
    cases = [
        _case("ok", "warning", "fixed", fatal_line="/w/a.cpp:1:2: error: unused variable ‘t’",
              fix="removed it", files_changed=["native/src/a.cpp"]),
        _case("bad", "test", "false-fix", fatal_line="/w/b.cpp:1: error: x"),
        _case("nf", "link", "not-fixed", fatal_line="/w/c.cpp:1: error: y"),
    ]
    lessons = learn.from_results(_results(cases))
    assert len(lessons) == 1
    assert lessons[0].symptom == "a.cpp: error: unused variable ‘t’"
    assert lessons[0].where == "host-debug (warning), native/src/a.cpp"
    assert lessons[0].fix == "removed it (verified: eval ok)"


def test_learn_cli_manual_row(tmp_path, capsys):
    path = tmp_path / "fp.md"
    path.write_text(PATTERNS)
    rc = main(["learn", "--patterns", str(path), "--symptom", "error: ‘foo’ is not a member",
               "--where", "MSVC", "--root-cause", "missing include", "--fix", "include it"])
    assert rc == 0
    assert load_patterns(path)[-1].where == "MSVC"
    assert main(["learn", "--patterns", str(path), "--symptom", "x"]) == 2
