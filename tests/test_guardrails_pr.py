import subprocess
from pathlib import Path

from buildpulse.cli import main
from buildpulse.evaluation import guardrails


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "r"
    (repo / "native" / "src").mkdir(parents=True)
    (repo / "native" / "tests").mkdir()
    (repo / "native" / "src" / "a.cpp").write_text("int a() { return 1; }\n")
    (repo / "native" / "tests" / "test_a.cpp").write_text("TEST(A, One) { EXPECT_EQ(a(), 1); }\n")
    (repo / "native" / "CMakeLists.txt").write_text("add_compile_options(-Wall -Werror)\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    _git(repo, "switch", "-qc", "fix")
    return repo


def _commit(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fix")


def test_clean_fix_with_a_new_test_and_a_lesson_passes(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / "native" / "src" / "a.cpp").write_text("int a() { return 1; }  // fixed\n")
    (repo / "native" / "tests" / "test_b.cpp").write_text("TEST(B, New) {}\n")
    lesson = repo / guardrails.ALLOWED_FILES[0]
    lesson.parent.mkdir(parents=True)
    lesson.write_text("| x | y | z | w |\n")
    _commit(repo)
    assert guardrails.check_git(repo, "main") == []
    assert main(["guardrails", "-C", str(repo), "--base", "main"]) == 0


def test_editing_an_existing_test_or_weakening_the_build_is_blocked(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / "native" / "tests" / "test_a.cpp").write_text("TEST(A, DISABLED_One) {}\n")
    (repo / "native" / "CMakeLists.txt").write_text("add_compile_options(-Wall)\n")
    (repo / "ci.sh").write_text("make || true\n")
    _commit(repo)
    rules = {v.rule for v in guardrails.check_git(repo, "main")}
    assert {"edited-tests", "removed-warnings", "out-of-scope"} <= rules
    assert main(["guardrails", "-C", str(repo), "--base", "main"]) == 1
    assert "edited-tests" in capsys.readouterr().out


def test_benchmark_mode_still_forbids_new_tests():
    assert [v.rule for v in guardrails.check("", ["native/tests/test_new.cpp"])] == ["edited-tests"]


def test_bad_ref_is_a_usage_error(tmp_path):
    repo = _repo(tmp_path)
    assert main(["guardrails", "-C", str(repo), "--base", "nope"]) == 2
