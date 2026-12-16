from pathlib import Path

from buildpulse.cli import main
from buildpulse.commands import codecheck

ROOT = Path(__file__).resolve().parents[1]


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def rules(findings):
    return sorted({f.rule for f in findings})


def test_sample_project_is_clean():
    files, findings = codecheck.check([ROOT / "native"])
    assert files, "expected C++ sources under native/"
    assert findings == []


def test_line_rules(tmp_path):
    src = write(tmp_path / "src" / "a.cpp",
                "int f() {\n\treturn 1; \n}\n// TODO fix\n// TODO(kun): ok\n"
                "void g() { printf(\"x\"); snprintf(b, 1, \"y\"); }\n" + "x" * 121 + "\n")
    _, findings = codecheck.check([src])
    by_line = {(f.line, f.rule) for f in findings}
    assert (2, "no-tabs") in by_line
    assert (2, "trailing-space") in by_line
    assert (4, "todo-owner") in by_line
    assert (6, "no-raw-printf") in by_line
    assert (7, "line-length") in by_line
    assert not any(f.line == 5 for f in findings)
    assert sum(f.rule == "no-raw-printf" for f in findings) == 1  # snprintf is fine


def test_header_rules_and_file_rules(tmp_path):
    hdr = write(tmp_path / "include" / "b.hpp", "using namespace std;\r\nint x;")
    _, findings = codecheck.check([hdr])
    assert rules(findings) == ["crlf", "final-newline", "pragma-once", "using-namespace-in-header"]


def test_printing_is_allowed_in_app_and_tests(tmp_path):
    write(tmp_path / "src" / "app" / "main.cpp", 'int main() { puts("hi"); }\n')
    write(tmp_path / "tests" / "t.cpp", 'void t() { printf("x"); }\n')
    _, findings = codecheck.check([tmp_path])
    assert findings == []


def test_build_trees_are_skipped(tmp_path):
    write(tmp_path / "build" / "gen.cpp", "\tbad\n")
    write(tmp_path / "src" / "_deps" / "dep.cpp", "\tbad\n")
    files, _ = codecheck.check([tmp_path])
    assert files == []


def test_junit_has_one_case_per_rule(tmp_path):
    src = write(tmp_path / "c.cpp", "\tint y;\n")
    files, findings = codecheck.check([src])
    xml = codecheck.to_junit(files, findings, tmp_path)
    assert xml.count("<testcase") == len(codecheck.rule_names())
    assert 'failures="1"' in xml
    assert "c.cpp:1: [no-tabs]" in xml


def test_cli_exit_code_and_report(tmp_path, capsys):
    write(tmp_path / "d.cpp", "int z; \n")
    report = tmp_path / "out" / "codecheck.xml"
    assert main(["codecheck", str(tmp_path), "--junit", str(report)]) == 1
    assert "[trailing-space]" in capsys.readouterr().out
    assert report.is_file()
    assert main(["codecheck", str(ROOT / "native")]) == 0
