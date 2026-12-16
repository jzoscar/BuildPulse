"""Source format check that runs before the build, in the style of a kCodeCheck-type script.

Line-level regex rules only: fast (seconds for thousands of files), no compiler, no
compile database. Semantic checks belong to clang-tidy and the compiler (-Werror).

Each finding names file, line and rule, and the whole run can be written as a JUnit XML
report (one test case per rule) so CI shows which rule broke without opening the log.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

SOURCE_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}
HEADER_SUFFIXES = {".h", ".hh", ".hpp", ".hxx"}
SKIP_DIRS = {"build", "_deps", ".git", "third_party", "external"}
MAX_LINE = 120


@dataclass(frozen=True)
class Finding:
    path: Path
    line: int
    rule: str
    message: str

    def render(self, root: Path) -> str:
        try:
            shown = self.path.relative_to(root)
        except ValueError:
            shown = self.path
        return f"{shown}:{self.line}: [{self.rule}] {self.message}"


@dataclass(frozen=True)
class LineRule:
    name: str
    message: str
    test: Callable[[str], bool]
    headers_only: bool = False


LINE_RULES: list[LineRule] = [
    LineRule("no-tabs", "tab character; indent with spaces", lambda s: "\t" in s),
    LineRule("trailing-space", "trailing whitespace", lambda s: s != s.rstrip(" ")),
    LineRule("crlf", "Windows line ending (CRLF)", lambda s: s.endswith("\r")),
    LineRule("line-length", f"line longer than {MAX_LINE} characters",
             lambda s: len(s.rstrip("\r")) > MAX_LINE),
    LineRule("using-namespace-in-header", "`using namespace` in a header leaks into every includer",
             lambda s: re.match(r"\s*using\s+namespace\s", s) is not None, headers_only=True),
    LineRule("no-raw-printf", "printf/puts in library code; return a Status or use pulse::core::log",
             lambda s: re.search(r"(?<![\w:.])(printf|puts)\s*\(", s) is not None
             and not s.lstrip().startswith("//")),
    LineRule("todo-owner", "TODO without an owner; write TODO(name): ...",
             lambda s: re.search(r"\bTODO\b(?!\()", s) is not None),
]

FILE_RULES = ("pragma-once", "final-newline")

# Files where printing is the point (the CLI and test drivers).
PRINT_ALLOWED = re.compile(r"(^|/)(app|tests?)/")


def iter_sources(paths: Iterable[Path]) -> Iterator[Path]:
    for root in paths:
        if root.is_file():
            if root.suffix in SOURCE_SUFFIXES:
                yield root
            continue
        for path in sorted(root.rglob("*")):
            if path.suffix in SOURCE_SUFFIXES and path.is_file() and not (
                    SKIP_DIRS & set(path.relative_to(root).parts)):
                yield path


def check_file(path: Path) -> list[Finding]:
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    is_header = path.suffix in HEADER_SUFFIXES
    allow_print = PRINT_ALLOWED.search(path.as_posix()) is not None
    findings: list[Finding] = []
    for number, line in enumerate(text.split("\n"), start=1):
        for rule in LINE_RULES:
            if rule.headers_only and not is_header:
                continue
            if rule.name == "no-raw-printf" and allow_print:
                continue
            if rule.test(line):
                findings.append(Finding(path, number, rule.name, rule.message))
    if is_header and not re.search(r"^\s*#\s*pragma\s+once\b", text, re.MULTILINE):
        findings.append(Finding(path, 1, "pragma-once", "header has no `#pragma once`"))
    if raw and not raw.endswith(b"\n"):
        findings.append(Finding(path, text.count("\n") + 1, "final-newline",
                                "file does not end with a newline"))
    return findings


def check(paths: Iterable[Path]) -> tuple[list[Path], list[Finding]]:
    files = list(iter_sources(paths))
    findings = [f for path in files for f in check_file(path)]
    return files, findings


def rule_names() -> list[str]:
    return [r.name for r in LINE_RULES] + list(FILE_RULES)


def to_junit(files: list[Path], findings: list[Finding], root: Path) -> str:
    """One test case per rule: a failing rule lists every file:line that broke it."""
    cases = []
    for rule in rule_names():
        hits = [f for f in findings if f.rule == rule]
        if hits:
            body = escape("\n".join(f.render(root) for f in hits))
            cases.append(f'    <testcase classname="codecheck" name={quoteattr(rule)}>\n'
                         f'      <failure message={quoteattr(f"{len(hits)} finding(s)")}>'
                         f"{body}</failure>\n    </testcase>")
        else:
            cases.append(f'    <testcase classname="codecheck" name={quoteattr(rule)}/>')
    failures = sum(1 for rule in rule_names() if any(f.rule == rule for f in findings))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<testsuites>\n  <testsuite name="codecheck" tests="{len(rule_names())}" '
            f'failures="{failures}" files="{len(files)}">\n'
            + "\n".join(cases) + "\n  </testsuite>\n</testsuites>\n")
