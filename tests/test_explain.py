import json
from pathlib import Path

from buildpulse.commands import explain

FIXTURES = Path(__file__).parent / "fixtures" / "logs"
MOCK = (FIXTURES / "ld_undefined_with_warnings.log").read_text()

PATTERNS_MD = """# Failure patterns

## Toolchains

| Job | Compiler |
|---|---|
| ci | GCC |

## Patterns

| Symptom | Where | Root cause | Fix |
|---|---|---|---|
| `xmmintrin.h`: No such file | aarch64 cross | x86 SSE intrinsics without a guard | Guard with `#if defined(__x86_64__)` |
| undefined reference to `vtable for X` / member function | GCC link | Source file defining it not in the target, or library not linked | Add the .cpp to the target or `target_link_libraries` |
"""


def test_warnings_and_their_snippets_are_removed():
    excerpt = explain.extract_failure(MOCK)
    assert excerpt.warnings_removed == 2
    assert "warning" not in excerpt.text
    assert "temp_offset" not in excerpt.text  # snippet line of a warning
    assert "In function" not in excerpt.text.split("bin/ld")[0]  # warning headers gone


def test_linker_failure_keeps_whole_ld_block_and_context():
    excerpt = explain.extract_failure(MOCK, before=10)
    assert excerpt.fatal == "collect2: error: ld returned 1 exit status"
    assert "undefined reference to `vtable for MetrologySensor'" in excerpt.text
    assert "[9/24] Linking CXX executable bin/MetrologyScannerApp" in excerpt.text
    assert "gmake" not in excerpt.text  # make summary lines are noise


def test_compile_error_gets_the_lines_before_it():
    log = "\n".join([f"[{i}/9] Building CXX object x{i}.o" for i in range(1, 13)] + [
        "src/a.cpp: In function 'int f()':",
        "src/a.cpp:3:5: error: 'g' was not declared in this scope",
        "    3 |     g();",
        "ninja: build stopped: subcommand failed.",
    ])
    excerpt = explain.extract_failure(log, before=3)
    assert excerpt.fatal == "src/a.cpp:3:5: error: 'g' was not declared in this scope"
    assert excerpt.lines[-2] == "src/a.cpp: In function 'int f()':"  # an error keeps its header
    assert len(excerpt.lines) == 4


def test_no_fatal_line():
    excerpt = explain.extract_failure("all good\nfinished\n")
    assert excerpt.fatal is None


def test_redact_masks_secret_env_values_and_bearer_tokens():
    text = "curl -H 'Authorization: Bearer abc.def.ghi' -d s3cr3tvalue123"
    out = explain.redact(text, env={"ARTIFACT_REPO_TOKEN": "s3cr3tvalue123", "HOME": "/root"})
    assert "s3cr3tvalue123" not in out and "<ARTIFACT_REPO_TOKEN>" in out
    assert "abc.def.ghi" not in out


def test_patterns_are_loaded_and_ranked(tmp_path):
    md = tmp_path / "failure-patterns.md"
    md.write_text(PATTERNS_MD)
    patterns = explain.load_patterns(md)
    assert len(patterns) == 2  # the toolchains table is not a pattern table
    ranked = explain.rank_patterns(patterns, explain.extract_failure(MOCK).text)
    assert ranked[0].symptom.startswith("undefined reference")


def test_without_llm_the_best_pattern_answers(tmp_path):
    md = tmp_path / "failure-patterns.md"
    md.write_text(PATTERNS_MD)
    result = explain.explain(MOCK, md, backend="none")
    assert result.source == "patterns"
    assert "target_link_libraries" in result.suggested_fix
    assert 0 < result.confidence <= 0.6
    assert "Suggestion only" in result.to_markdown()


def test_llm_failure_falls_back(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise explain.LLMError("timed out after 60s")
    monkeypatch.setattr(explain, "ask_anthropic", boom)
    result = explain.explain(MOCK, tmp_path / "missing.md", backend="anthropic")
    assert result.source == "log"
    assert result.confidence == 0.0
    assert "timed out" in result.note


def test_llm_answer_is_used(tmp_path, monkeypatch):
    seen = {}

    def fake(system, user, model, timeout):
        seen["user"] = user
        return {"root_cause": "rc", "suggested_fix": "fix", "confidence": 0.8}
    monkeypatch.setattr(explain, "ask_anthropic", fake)
    result = explain.explain(MOCK, tmp_path / "missing.md", backend="anthropic",
                             environment={"preset": "linux-arm64"})
    assert (result.source, result.root_cause, result.confidence) == ("anthropic", "rc", 0.8)
    assert "<build_log>" in seen["user"] and "preset=linux-arm64" in seen["user"]
    assert "warning(s) were removed" in seen["user"]


def test_json_parsing_is_strict_but_tolerates_fences():
    good = explain._parse_json_text('```json\n{"root_cause": "a", "suggested_fix": "b", "confidence": 2}\n```')
    assert good["confidence"] == 1.0  # clamped
    for bad in ("no json here", '{"root_cause": ""}', "[1, 2]"):
        try:
            explain._parse_json_text(bad)
        except explain.LLMError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_post_comment_skips_outside_a_pr_and_without_token():
    assert explain.post_comment("bitbucket", "x", env={}).startswith("skipped")
    env = {"BITBUCKET_WORKSPACE": "w", "BITBUCKET_REPO_SLUG": "r", "BITBUCKET_PR_ID": "7"}
    assert "BITBUCKET_ACCESS_TOKEN" in explain.post_comment("bitbucket", "x", env=env)


def test_post_comment_bitbucket_payload(monkeypatch):
    calls = []
    monkeypatch.setattr(explain, "_post_json",
                        lambda url, payload, headers, timeout: calls.append((url, payload, headers)) or 201)
    env = {"BITBUCKET_WORKSPACE": "lmi", "BITBUCKET_REPO_SLUG": "gopxl", "BITBUCKET_PR_ID": "42",
           "BITBUCKET_ACCESS_TOKEN": "tok"}
    assert explain.post_comment("bitbucket", "body", env=env) == "posted (HTTP 201)"
    url, payload, headers = calls[0]
    assert url.endswith("/repositories/lmi/gopxl/pullrequests/42/comments")
    assert payload == {"content": {"raw": "body"}}
    assert headers["Authorization"] == "Bearer tok"


def test_cli_writes_explain_json_into_the_run(tmp_path, capsys):
    from buildpulse import cli
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    (run / "full.log").write_text(MOCK)
    (run / "report.json").write_text(json.dumps({"meta": {"preset": "linux-arm64"}}))
    assert cli.main(["explain", str(run), "--llm", "none", "--patterns", str(tmp_path / "x.md")]) == 0
    assert "why this build failed" in capsys.readouterr().out
    assert json.loads((run / "explain.json").read_text())["environment"]["preset"] == "linux-arm64"


def test_recall_by_key_terms_finds_the_header_pattern():
    patterns = explain.load_patterns(
        Path(__file__).resolve().parents[1] / ".claude/skills/ci-triage/references/failure-patterns.md")
    log = ("[2/9] /usr/bin/aarch64-linux-gnu-g++ -c /w/native/src/core/checksum.cpp\n"
           "/w/native/src/core/checksum.cpp:6:10: fatal error: xmmintrin.h: No such file or directory\n")
    top = explain.rank_patterns(patterns, explain.extract_failure(log).text, top=1)[0]
    assert top.symptom.startswith("`xmmintrin.h`") and top.score == 1.0
