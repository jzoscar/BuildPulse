"""Explain a failed build in a PR comment: the first fatal error, its root cause and a fix.

This is the lowest autonomy level of BuildPulse's fix loop (L0: suggest only). It runs as a
post-build step (a Bitbucket `after-script`, a GitHub Actions `if: failure()` step):

1. Extract  - drop compiler warnings (with their "In function" header and source snippet), then
              take the first fatal line (`error:`, `fatal error:`, `collect2: error: ld returned`,
              MSVC `error Cxxxx`, `undefined reference`) and the N lines before it.
2. Recall   - rank the team's known failure patterns (`failure-patterns.md`) against the excerpt.
3. Ask      - send the excerpt plus the best patterns to an LLM, constrained to a JSON object
              {"root_cause", "suggested_fix", "confidence"}; secrets are redacted first.
4. Fallback - on no credentials, timeout, an API error or invalid JSON, answer from the best
              matching pattern (or the bare diagnostic) so the comment is never empty.
5. Post     - as a comment on the pull request (Bitbucket Cloud or GitHub), with a timeout.

The command never fails the pipeline because of its own problems: the build step already did.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_BEFORE = 10
DEFAULT_PATTERNS = Path(".claude/skills/ci-triage/references/failure-patterns.md")

# --- 1. Extract -------------------------------------------------------------------------------

_WARNING = re.compile(r"(?:^|:\s*)warning(?:\s+[A-Z]+\d+)?:", re.IGNORECASE)
_CONTEXT_HEADER = re.compile(r":\s+(?:In (?:member )?function|In instantiation of|In constructor"
                             r"|In destructor|In lambda function|At global scope)")
_INCLUDED_FROM = re.compile(r"^\s*(?:In file included from|from)\s+\S+:\d+")
_SNIPPET = re.compile(r"^\s*(?:\d+\s*)?\|")  # "  108 | code" and "      |   ^~~~"
_FATAL = re.compile(
    r"(?:\bfatal error:|(?<![\w-])error:|\berror\s+[A-Z]+\d+:|collect2: error:|"
    r"ld returned \d+ exit status|undefined reference to|undefined symbol)",
    re.IGNORECASE,
)
# Make/Ninja summary lines that repeat the failure without adding information.
_NOISE = re.compile(r"^(?:g?make(?:\[\d+\])?: \*\*\*|ninja: build stopped|FAILED: )")


@dataclass
class Excerpt:
    fatal: str | None  # the first fatal line, None if the log has none
    lines: list[str] = field(default_factory=list)  # context lines + the fatal line, in order
    warnings_removed: int = 0

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def strip_warnings(lines: list[str]) -> tuple[list[str], int]:
    """Remove every warning diagnostic with its context header and source snippet lines."""
    keep: list[str] = []
    removed = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        if _WARNING.search(line) and not _FATAL.search(line):
            removed += 1
            # The "file: In function ...:" header (and include chain) belongs to this warning
            # unless an error follows it - drop it only if the previous kept line is a header.
            while keep and (_CONTEXT_HEADER.search(keep[-1]) or _INCLUDED_FROM.match(keep[-1])):
                keep.pop()
            i += 1
            while i < len(lines) and _SNIPPET.match(lines[i]):
                i += 1
            continue
        keep.append(line)
        i += 1
    return keep, removed


def extract_failure(text: str, before: int = DEFAULT_BEFORE) -> Excerpt:
    """The first fatal line and the `before` meaningful lines preceding it (warnings removed)."""
    lines, removed = strip_warnings(text.splitlines())
    for idx, line in enumerate(lines):
        if _FATAL.search(line):
            context = [ln for ln in lines[max(0, idx - before):idx] if not _NOISE.match(ln)]
            # Linker errors: the summary line ("collect2: error: ld returned 1") comes last, and
            # the useful "undefined reference" lines are before it. Keep the whole linker block.
            if "undefined reference" in line or "undefined symbol" in line:
                end = idx
                while end + 1 < len(lines) and not _NOISE.match(lines[end + 1]) and (
                    "ld" in lines[end + 1] or "undefined" in lines[end + 1]
                    or lines[end + 1].startswith("/")
                ):
                    end += 1
                return Excerpt(lines[end], context + lines[idx:end + 1], removed)
            return Excerpt(line, context + [line], removed)
    return Excerpt(None, [ln for ln in lines[-before:] if ln.strip()], removed)


# --- secrets ----------------------------------------------------------------------------------

_SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|ACCESS_KEY|PRIVATE_KEY)", re.IGNORECASE)
_BEARER = re.compile(r"(Authorization:\s*Bearer\s+)\S+", re.IGNORECASE)


def redact(text: str, env: dict[str, str] | None = None) -> str:
    """Mask the values of secret-looking environment variables and bearer tokens."""
    env = os.environ if env is None else env
    for name, value in env.items():
        if value and len(value) >= 8 and _SECRET_NAME.search(name):
            text = text.replace(value, f"<{name}>")
    return _BEARER.sub(r"\1<redacted>", text)


# --- 2. Recall --------------------------------------------------------------------------------

@dataclass
class Pattern:
    symptom: str
    where: str
    root_cause: str
    fix: str
    score: float = 0.0


def load_patterns(path: Path) -> list[Pattern]:
    """Rows of the `## Patterns` table in failure-patterns.md."""
    if not path.is_file():
        return []
    rows: list[Pattern] = []
    in_patterns = False
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("## "):
            in_patterns = line.strip().lower() == "## patterns"
            continue
        if not in_patterns or not line.startswith("|") or set(line) <= set("|- :"):
            continue
        cells = [c.strip().replace("\\|", "|")
                 for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) >= 4 and cells[0].lower() != "symptom":
            rows.append(Pattern(*cells[:4]))
    return rows


_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_.+-]{2,}")
_STOP = {"the", "and", "for", "with", "not", "from", "only", "use", "error", "file", "line",
         "build", "fails", "fail", "this", "that", "are", "was", "has", "our", "its"}


def _tokens(text: str) -> set[str]:
    return {w.lower().strip(".`'") for w in _WORD.findall(text)} - _STOP


_QUOTED = re.compile(r"[‘'`\"]([^’'`\"]{2,240})[’'`\"]")
_HEADER = re.compile(r"\b[\w/]+\.(?:h|hpp|hh)\b")
_FLAG = re.compile(r"-W[\w=-]+")


def key_terms(symptom: str) -> set[str]:
    """What identifies a diagnostic: quoted names, headers, -W flags (lower case). The file the
    error is in, the line number and the wording around them are left out, so the same mistake
    in another file still counts as known."""
    head = symptom.split(":", 1)[0].strip().lower() if ":" in symptom else ""
    terms = {q.strip().lower() for q in _QUOTED.findall(symptom)}
    terms |= {h.lower().rsplit("/", 1)[-1] for h in _HEADER.findall(symptom)}
    terms |= {f.lower().rstrip("=") for f in _FLAG.findall(symptom)}
    return {t for t in terms if t and t != head}


def rank_patterns(patterns: list[Pattern], excerpt: str, top: int = 3) -> list[Pattern]:
    """Patterns that best explain the excerpt (simple, explainable recall). Score: the larger of
    (a) the share of the pattern's symptom/where words found in the excerpt and (b) the share of
    the excerpt's key terms (quoted names, headers, -W flags) that the pattern's symptom names."""
    words = _tokens(excerpt)
    terms = set()
    for line in excerpt.splitlines():
        if _FATAL.search(line):
            terms |= key_terms(line.split(": ", 1)[-1] if line.startswith("/") else line)
    scored = []
    for p in patterns:
        key = _tokens(p.symptom) | _tokens(p.where)
        if not key:
            continue
        overlap = len(key & words) / len(key)
        named = len(terms & key_terms(p.symptom.replace("\\|", "|"))) / len(terms) if terms else 0.0
        score = max(overlap, named)
        if score:
            scored.append(Pattern(p.symptom, p.where, p.root_cause, p.fix, round(score, 3)))
    scored.sort(key=lambda p: p.score, reverse=True)
    return scored[:top]


# --- 3. Ask -----------------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are a senior C++ build engineer. You analyse failed CMake builds that cross-compile with GCC \
(aarch64, x86_64 Linux) and build with MSVC, and you write a short root-cause note for the pull \
request author.

Rules:
1. Base the analysis only on the log excerpt and the known patterns given. Do not assume code, \
files, targets or flags that are not shown.
2. Do not invent libraries, packages, CMake targets or compiler flags that are not named in the \
excerpt or part of the standard library / toolchain. If the fix needs information you do not \
have, say what to check instead.
3. A known pattern is a hint from the team, not a fact: use it only if the excerpt matches it.
4. Never suggest weakening the build to make it pass: no skipping tests, no removing warnings \
flags, no `|| true`, no commenting out code.
5. If the excerpt is not enough to find the cause, set root_cause to "insufficient information", \
say in suggested_fix what is missing, and set confidence to 0.
6. Keep root_cause to two sentences and suggested_fix to three, plain text."""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "root_cause": {"type": "string"},
        "suggested_fix": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["root_cause", "suggested_fix", "confidence"],
    "additionalProperties": False,
}


def build_user_prompt(excerpt: Excerpt, patterns: list[Pattern], environment: dict) -> str:
    env = ", ".join(f"{k}={v}" for k, v in environment.items() if v) or "unknown"
    known = "\n".join(
        f"- Symptom: {p.symptom} | Where: {p.where} | Root cause: {p.root_cause} | Fix: {p.fix}"
        for p in patterns
    ) or "- none matched"
    return (
        f"A CI build failed. Environment: {env}.\n"
        f"Below is the first fatal error and the lines before it; {excerpt.warnings_removed} "
        "compiler warning(s) were removed.\n\n"
        f"<build_log>\n{excerpt.text}\n</build_log>\n\n"
        f"Known failure patterns from this team that may be relevant:\n{known}\n\n"
        "Identify the root cause and a concise, actionable fix."
    )


class LLMError(Exception):
    pass


def _validate(data: object) -> dict:
    if not isinstance(data, dict):
        raise LLMError("response is not a JSON object")
    for key in ("root_cause", "suggested_fix"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise LLMError(f"response has no {key}")
    confidence = data.get("confidence", 0.5)
    if not isinstance(confidence, (int, float)):
        confidence = 0.5
    return {"root_cause": data["root_cause"].strip(),
            "suggested_fix": data["suggested_fix"].strip(),
            "confidence": max(0.0, min(1.0, float(confidence)))}


def _parse_json_text(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise LLMError("no JSON object in response")
    try:
        return _validate(json.loads(text[start:end + 1]))
    except json.JSONDecodeError as exc:
        raise LLMError(f"invalid JSON: {exc}") from exc


def ask_anthropic(system: str, user: str, model: str, timeout: float) -> dict:
    """Claude API through the official SDK, JSON-schema constrained output."""
    try:
        import anthropic
    except ImportError as exc:
        raise LLMError("the anthropic package is not installed (pip install 'buildpulse[llm]')") from exc
    client = anthropic.Anthropic(timeout=timeout, max_retries=1)
    try:
        response = client.messages.create(
            model=model,
            max_tokens=2000,
            system=system,
            output_config={"effort": "low",
                           "format": {"type": "json_schema", "schema": RESPONSE_SCHEMA}},
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.APITimeoutError as exc:
        raise LLMError(f"timed out after {timeout:.0f}s") from exc
    except anthropic.AuthenticationError as exc:
        raise LLMError("no valid Anthropic credentials") from exc
    except anthropic.RateLimitError as exc:
        raise LLMError("rate limited") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"API error {exc.status_code}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError("cannot reach the API") from exc
    if response.stop_reason == "refusal":
        raise LLMError("the model declined the request")
    text = next((b.text for b in response.content if b.type == "text"), "")
    return _parse_json_text(text)


def ask_claude_cli(system: str, user: str, model: str | None, timeout: float) -> dict:
    """Claude Code in headless mode (`claude -p`): no API key needed where it is signed in."""
    exe = shutil.which("claude")
    if not exe:
        raise LLMError("claude CLI not found")
    cmd = [exe, "-p", user, "--output-format", "json", "--append-system-prompt",
           system + "\nReply with only the JSON object: "
           '{"root_cause": "...", "suggested_fix": "...", "confidence": 0.0-1.0}',
           "--max-turns", "1", "--disallowedTools", "Bash,Edit,Write"]
    if model:
        cmd += ["--model", model]
    try:
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise LLMError(f"timed out after {timeout:.0f}s") from exc
    if proc.returncode != 0:
        raise LLMError(f"claude exited {proc.returncode}: {proc.stderr.strip()[:200]}")
    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise LLMError("claude printed no JSON") from exc
    return _parse_json_text(str(envelope.get("result", "")))


def choose_backend(requested: str) -> str:
    if requested != "auto":
        return requested
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "anthropic"
    if shutil.which("claude"):
        return "claude-cli"
    return "none"


# --- 4. Fallback ------------------------------------------------------------------------------

def fallback(excerpt: Excerpt, patterns: list[Pattern], reason: str) -> dict:
    if patterns and patterns[0].score >= 0.3:
        p = patterns[0]
        return {"root_cause": p.root_cause, "suggested_fix": p.fix,
                "confidence": round(min(0.6, p.score), 2),
                "note": f"From the team's known patterns (LLM unavailable: {reason})."}
    fatal = excerpt.fatal or "no fatal error line found"
    return {"root_cause": f"The build stopped at: {fatal}",
            "suggested_fix": "Open the full log at the line above; no known pattern matched.",
            "confidence": 0.0,
            "note": f"Deterministic summary only (LLM unavailable: {reason})."}


# --- result + comment -------------------------------------------------------------------------

@dataclass
class Explanation:
    root_cause: str
    suggested_fix: str
    confidence: float
    source: str  # anthropic | claude-cli | patterns | log
    fatal: str | None
    excerpt: str
    patterns: list[dict] = field(default_factory=list)
    note: str | None = None
    environment: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def to_markdown(self, run_url: str | None = None) -> str:
        env = ", ".join(f"{k}={v}" for k, v in self.environment.items() if v)
        out = [
            "### BuildPulse: why this build failed",
            "",
            f"**Root cause:** {self.root_cause}",
            "",
            f"**Suggested fix:** {self.suggested_fix}",
            "",
            f"_Confidence {self.confidence:.0%} · source: {self.source}"
            + (f" · {env}" if env else "") + "_",
        ]
        if self.note:
            out += ["", f"_{self.note}_"]
        out += ["", "<details><summary>First fatal error and the lines before it</summary>", "",
                "```", self.excerpt, "```", "", "</details>"]
        if run_url:
            out += ["", f"[Full build log]({run_url})"]
        out += ["", "_Suggestion only (autonomy level L0). A person decides what to change._"]
        return "\n".join(out)


def explain(log_text: str, patterns_path: Path, backend: str = "auto",
            model: str = DEFAULT_MODEL, timeout: float = 60.0, before: int = DEFAULT_BEFORE,
            environment: dict | None = None) -> Explanation:
    excerpt = extract_failure(redact(log_text), before=before)
    patterns = rank_patterns(load_patterns(patterns_path), excerpt.text)
    environment = environment or {}
    backend = choose_backend(backend)
    answer: dict
    source = backend
    if excerpt.fatal is None:
        answer = fallback(excerpt, patterns, "no fatal error in the log")
        source = "log"
    elif backend == "none":
        answer = fallback(excerpt, patterns, "no LLM configured")
        source = "patterns" if answer["confidence"] > 0 else "log"
    else:
        user = build_user_prompt(excerpt, patterns, environment)
        try:
            if backend == "anthropic":
                answer = ask_anthropic(SYSTEM_PROMPT, user, model, timeout)
            elif backend == "claude-cli":
                answer = ask_claude_cli(SYSTEM_PROMPT, user, None, timeout)
            else:
                raise LLMError(f"unknown backend {backend}")
        except LLMError as exc:
            answer = fallback(excerpt, patterns, str(exc))
            source = "patterns" if answer["confidence"] > 0 else "log"
    return Explanation(
        root_cause=answer["root_cause"], suggested_fix=answer["suggested_fix"],
        confidence=answer["confidence"], source=source, fatal=excerpt.fatal,
        excerpt=excerpt.text, patterns=[asdict(p) for p in patterns], note=answer.get("note"),
        environment=environment,
    )


# --- 5. Post ----------------------------------------------------------------------------------

def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> int:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status


def post_comment(target: str, body: str, timeout: float = 15.0,
                 env: dict[str, str] | None = None) -> str:
    """Post `body` on the current PR. Returns a one-line status; never raises."""
    env = os.environ if env is None else env
    try:
        if target == "bitbucket":
            ws, slug, pr = (env.get("BITBUCKET_WORKSPACE"), env.get("BITBUCKET_REPO_SLUG"),
                            env.get("BITBUCKET_PR_ID"))
            token = env.get("BITBUCKET_ACCESS_TOKEN")
            if not (ws and slug and pr):
                return "skipped: not a pull-request pipeline (no BITBUCKET_PR_ID)"
            if not token:
                return "skipped: BITBUCKET_ACCESS_TOKEN not set"
            url = (f"https://api.bitbucket.org/2.0/repositories/{ws}/{slug}"
                   f"/pullrequests/{pr}/comments")
            status = _post_json(url, {"content": {"raw": body}},
                                {"Authorization": f"Bearer {token}"}, timeout)
        elif target == "github":
            repo, pr, token = env.get("GITHUB_REPOSITORY"), env.get("PR_NUMBER"), env.get("GH_TOKEN")
            if not (repo and pr):
                return "skipped: no GITHUB_REPOSITORY / PR_NUMBER"
            if not token:
                return "skipped: GH_TOKEN not set"
            url = f"https://api.github.com/repos/{repo}/issues/{pr}/comments"
            status = _post_json(url, {"body": body}, {"Authorization": f"Bearer {token}",
                                                      "Accept": "application/vnd.github+json"},
                                timeout)
        else:
            return "skipped: no target"
    except urllib.error.HTTPError as exc:
        return f"failed: HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return f"failed: {exc}"
    return f"posted (HTTP {status})"
