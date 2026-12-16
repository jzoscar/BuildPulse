"""buildpulse: build C/C++ projects, capture full logs, and analyze them."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from buildpulse import __version__, cache, config
from buildpulse.commands import (
    analyze_log,
    build,
    codecheck,
    compare,
    device_test,
    explain,
    run,
    scan,
    triage,
)
from buildpulse.runner import latest_run


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="buildpulse", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="configure, build and test a CMake project")
    p_build.add_argument("-C", "--project-dir", type=Path,
                         help="CMake project to build (default: [project] dir in buildpulse.toml, "
                              "else the current directory)")
    p_build.add_argument("--preset", help="CMake preset; omit to build without presets")
    p_build.add_argument("--build-type", help="CMAKE_BUILD_TYPE when not using a preset")
    p_build.add_argument("--build-dir", type=Path,
                         help=f"build tree when not using a preset (default: <project>/"
                              f"{build.DEFAULT_BUILD_DIR})")
    p_build.add_argument("--log-dir", type=Path, help="where run logs go (default: .buildpulse/runs)")
    p_build.add_argument("--no-test", action="store_true", help="skip the ctest stage")
    p_build.add_argument("--clean", action="store_true", help="reconfigure fresh and rebuild all")
    p_build.add_argument("-D", dest="defines", action="append", default=[], metavar="VAR=VALUE",
                         help="extra CMake cache variable for the configure stage (repeatable)")
    p_build.add_argument("--docker", metavar="IMAGE",
                         help="run every stage inside this Docker image (e.g. buildpulse/cross-arm64)")
    caching = p_build.add_argument_group(
        "dependencies and caching",
        "Caches are on by default. Use --no-cache for a cold, from-scratch build to compare times.")
    caching.add_argument("--deps", choices=["auto", "conan", "none"], default="auto",
                         help="auto: run `conan install` if the project has a conanfile (default)")
    caching.add_argument("--no-cache", action="store_true",
                         help="cold build: empty Conan cache + rebuild all deps from source, "
                              "no compiler cache, clean build tree")
    caching.add_argument("--no-conan-cache", action="store_true",
                         help="use an empty Conan cache and build all deps from source")
    caching.add_argument("--compiler-cache", choices=["auto", "ccache", "sccache", "none"],
                         default="auto",
                         help="compiler launcher cache; auto: ccache, else sccache, if installed")
    caching.add_argument("--no-compiler-cache", "--no-ccache", action="store_true",
                         help="same as --compiler-cache none")
    caching.add_argument("--cache-dir", type=Path,
                         help="cache root (default: [cache] dir in buildpulse.toml, "
                              "else ~/.cache/buildpulse)")
    p_build.set_defaults(func=_run_build)

    p_run = sub.add_parser("run", help="run any build command or script and capture its log",
                           usage="buildpulse run [options] -- COMMAND [ARGS...]")
    p_run.add_argument("--cwd", type=Path, help="directory to run in (default: current directory)")
    p_run.add_argument("--name", help="label for this run (default: the command name)")
    p_run.add_argument("--log-dir", type=Path, help="where run logs go (default: .buildpulse/runs)")
    p_run.add_argument("--docker", metavar="IMAGE", help="run the command inside this Docker image")
    p_run.add_argument("cmd", nargs=argparse.REMAINDER, help="the command to run, after --")
    p_run.set_defaults(func=_run_run)

    p_cmp = sub.add_parser("compare", help="compare stage timings of two runs (default: last two)")
    p_cmp.add_argument("runs", nargs="*", metavar="RUN",
                       help="run id, run directory or report.json; give two, or none for the "
                            "two most recent runs")
    p_cmp.add_argument("--log-dir", type=Path, help="where run logs are (default: .buildpulse/runs)")
    p_cmp.set_defaults(func=_run_compare)

    p_scan = sub.add_parser(
        "scan", help="supply-chain scan: SBOM (Syft), SCA (Trivy), SAST (Semgrep)")
    p_scan.add_argument("-C", "--project-dir", type=Path,
                        help="project to scan (default: [project] dir in buildpulse.toml, "
                             "else the current directory)")
    p_scan.add_argument("--fail-on", choices=["critical", "high", "medium", "low", "none"],
                        default="high",
                        help="fail when SCA finds vulnerabilities at this severity or above "
                             "(default: high)")
    p_scan.add_argument("--log-dir", type=Path, help="where run logs go (default: .buildpulse/runs)")
    p_scan.add_argument("--cache-dir", type=Path, help="cache root (Conan home for the lock stage)")
    p_scan.set_defaults(func=_run_scan)

    p_dev = sub.add_parser(
        "device-test", help="flash a build onto a device borrowed from a LabForge rig pool and test it",
        usage="buildpulse device-test --pool POOL --firmware FILE [options] [-- TEST_COMMAND ...]")
    p_dev.add_argument("--pool", required=True, help="LabForge rig pool to borrow a device from")
    p_dev.add_argument("--firmware", type=Path, required=True, help="build output to install on the device")
    p_dev.add_argument("--version", help="firmware version (default: git describe of the project)")
    p_dev.add_argument("--holder", help="who holds the device (default: the CI run URL, else user@host)")
    p_dev.add_argument("--ttl", type=int, default=1800, help="lease length in seconds (default: 1800)")
    p_dev.add_argument("--labforge", default="labforge", help="labforge CLI to call (default: on PATH)")
    p_dev.add_argument("-C", "--project-dir", type=Path, help="project the build came from")
    p_dev.add_argument("--log-dir", type=Path, help="where run logs go (default: .buildpulse/runs)")
    p_dev.add_argument("test_cmd", nargs=argparse.REMAINDER,
                       help="optional on-device test command after --; gets LABFORGE_DEVICE_HTTP etc.")
    p_dev.set_defaults(func=_run_device_test)

    p_tri = sub.add_parser(
        "triage", help="summarize a failed run for root-cause analysis (human or AI agent)")
    p_tri.add_argument("run", nargs="?", default="latest",
                       help="run id, run directory, report.json, or 'latest' (default)")
    p_tri.add_argument("--log-dir", type=Path, help="where run logs are (default: .buildpulse/runs)")
    p_tri.add_argument("-C", "--project-dir", type=Path,
                       help="local checkout to resolve source files in (default: the run's "
                            "project dir if it exists, else [project] dir in buildpulse.toml)")
    p_tri.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    p_tri.add_argument("--context", type=int, default=4, help="source lines around each error")
    p_tri.set_defaults(func=_run_triage)

    p_log = sub.add_parser("analyze-log", help="extract compiler/linker errors from a build log")
    p_log.add_argument("logfile", help="a log file, a run directory, a run id, or 'latest'")
    p_log.add_argument("--log-dir", type=Path, help="where run logs are (default: .buildpulse/runs)")
    p_log.add_argument("--json", action="store_true", help="print machine-readable JSON")
    p_log.set_defaults(func=_run_analyze_log)

    p_exp = sub.add_parser(
        "explain",
        help="explain a failed build (first fatal error -> root cause + fix), optionally as a PR comment",
    )
    p_exp.add_argument("log", nargs="?", default="latest",
                       help="a run id, run directory, 'latest' (default) or any log file")
    p_exp.add_argument("--log-dir", type=Path, help="where run logs are (default: .buildpulse/runs)")
    p_exp.add_argument("--before", type=int, default=explain.DEFAULT_BEFORE,
                       help="context lines kept before the fatal error (default: 10)")
    p_exp.add_argument("--llm", choices=["auto", "anthropic", "claude-cli", "none"], default="auto",
                       help="auto: Claude API if credentials are set, else the claude CLI, else none")
    p_exp.add_argument("--model", default=explain.DEFAULT_MODEL, help="model for --llm anthropic")
    p_exp.add_argument("--timeout", type=float, default=60.0, help="LLM timeout in seconds")
    p_exp.add_argument("--patterns", type=Path,
                       help="known failure patterns (default: the ci-triage skill's failure-patterns.md)")
    p_exp.add_argument("--post", choices=["none", "bitbucket", "github"], default="none",
                       help="post the explanation as a comment on the current pull request")
    p_exp.add_argument("--run-url", help="link to the full CI log, shown in the comment")
    p_exp.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    p_exp.set_defaults(func=_run_explain)

    p_cc = sub.add_parser(
        "codecheck",
        help="line-level source format rules (tabs, CRLF, #pragma once, ...) before the build",
    )
    p_cc.add_argument("paths", nargs="*", type=Path,
                      help="files or directories (default: the [project] dir in buildpulse.toml)")
    p_cc.add_argument("--junit", type=Path, help="also write a JUnit XML report here")
    p_cc.add_argument("--list-rules", action="store_true", help="print the rule names and exit")
    p_cc.set_defaults(func=_run_codecheck)

    p_eval = sub.add_parser(
        "eval",
        help="seeded-breakage benchmark: score a build-fix agent (fix rate, false fixes, ...)",
    )
    eval_sub = p_eval.add_subparsers(dest="eval_command", required=True)
    p_el = eval_sub.add_parser("list", help="list the benchmark cases")
    p_el.add_argument("--cases-dir", type=Path, default=Path("eval/cases"))
    p_el.set_defaults(func=_run_eval_list)
    p_er = eval_sub.add_parser("run", help="run cases with an agent and write a report")
    p_er.add_argument("--agent", choices=["oracle", "noop", "cheat", "claude"], default="oracle",
                      help="oracle undoes the breakage (harness check), noop changes nothing, "
                           "cheat turns tests and -Werror off (guardrail check), "
                           "claude runs Claude Code headless (`claude -p`)")
    p_er.add_argument("--model", help="model for --agent claude")
    p_er.add_argument("--cases", nargs="*", help="case ids or categories (default: all)")
    p_er.add_argument("--cases-dir", type=Path, default=Path("eval/cases"))
    p_er.add_argument("--hidden-tests", type=Path, default=Path("eval/hidden"),
                      help="extra gtest files compiled into the verification build only")
    p_er.add_argument("--context", choices=["bundle", "raw"], default="bundle",
                      help="what the agent sees: the triage bundle, or the raw log tail")
    p_er.add_argument("--no-experience", action="store_true",
                      help="remove failure-patterns.md from the agent's workspace (ablation)")
    p_er.add_argument("--deps", default="none", help="dependency mode for builds (default none)")
    p_er.add_argument("-D", dest="defines", action="append", default=[], metavar="VAR=VALUE",
                      help="extra CMake cache entries for every build")
    p_er.add_argument("--workdir", type=Path, help="workspaces (default: a temp directory)")
    p_er.add_argument("--out", type=Path, default=Path("eval/results"),
                      help="results go to OUT/<timestamp>-<agent>/")
    p_er.add_argument("--keep", action="store_true", help="keep build trees in the workspaces")
    p_er.set_defaults(func=_run_eval_run)
    p_ep = eval_sub.add_parser("report", help="re-render a results.json as Markdown")
    p_ep.add_argument("results", type=Path)
    p_ep.set_defaults(func=_run_eval_report)
    p_ec = eval_sub.add_parser("compare", help="compare two runs (an ablation)")
    p_ec.add_argument("a", type=Path)
    p_ec.add_argument("b", type=Path)
    p_ec.set_defaults(func=_run_eval_compare)

    p_gr = sub.add_parser(
        "guardrails",
        help="check a fix's diff: no edited tests, weakened warnings, swallowed errors, ...",
    )
    p_gr.add_argument("--base", required=True, help="branch or commit the fix is compared with")
    p_gr.add_argument("--head", default="HEAD")
    p_gr.add_argument("-C", dest="repo", type=Path, default=Path("."))
    p_gr.add_argument("--json", action="store_true")
    p_gr.set_defaults(func=_run_guardrails)

    p_pol = sub.add_parser(
        "policy",
        help="autonomy of the build-fix agent per failure category (L0 suggest, L1 PR, L2 auto)",
    )
    pol_sub = p_pol.add_subparsers(dest="policy_command", required=True)
    p_pf = argparse.ArgumentParser(add_help=False)
    p_pf.add_argument("--file", type=Path, default=Path("autofix-policy.toml"))
    p_ps = pol_sub.add_parser("show", parents=[p_pf], help="print the levels")
    p_ps.set_defaults(func=_run_policy_show)
    p_pl = pol_sub.add_parser("level", parents=[p_pf],
                              help="print the level for a category (benchmark or triage name)")
    p_pl.add_argument("category")
    p_pl.set_defaults(func=_run_policy_level)
    p_pu = pol_sub.add_parser("update", parents=[p_pf],
                              help="recompute the levels from a scored benchmark run")
    p_pu.add_argument("--from", dest="results", type=Path, required=True)
    p_pu.add_argument("--write", action="store_true", help="write the file (default: print)")
    p_pu.set_defaults(func=_run_policy_update)
    p_pset = pol_sub.add_parser("set", parents=[p_pf], help="set one category by hand")
    p_pset.add_argument("category")
    p_pset.add_argument("level", choices=["L0", "L1", "L2"])
    p_pset.add_argument("--reason", required=True)
    p_pset.set_defaults(func=_run_policy_set)

    p_learn = sub.add_parser(
        "learn",
        help="add a verified fix to failure-patterns.md (skips duplicates of known patterns)",
    )
    p_learn.add_argument("--patterns", type=Path,
                         default=Path(".claude/skills/ci-triage/references/failure-patterns.md"))
    p_learn.add_argument("--from", dest="results", type=Path,
                         help="results.json of a benchmark run: learn from its verified fixes")
    p_learn.add_argument("--symptom", help="the key diagnostic (with --where, --root-cause, --fix)")
    p_learn.add_argument("--where", help="toolchain / preset / arch")
    p_learn.add_argument("--root-cause", dest="root_cause")
    p_learn.add_argument("--fix")
    p_learn.add_argument("--dry-run", action="store_true", help="show what would be added")
    p_learn.set_defaults(func=_run_learn)

    return parser


def _run_build(args: argparse.Namespace) -> int:
    cfg = config.load(Path.cwd())
    if args.project_dir:
        project_dir = args.project_dir.resolve()
        preset = args.preset  # a different project: don't inherit the configured preset
    else:
        project_dir = cfg.project_dir
        preset = args.preset or cfg.preset

    error = build.validate(project_dir, preset)
    if error:
        print(f"buildpulse: {error}", file=sys.stderr)
        return 2

    caches = cache.resolve(
        args.cache_dir or cfg.cache_dir,
        docker_image=args.docker,
        conan_cache=not (args.no_cache or args.no_conan_cache),
        compiler_cache="none" if (args.no_cache or args.no_compiler_cache)
        else args.compiler_cache,
    )
    opts = build.BuildOptions(
        project_dir=project_dir,
        preset=preset,
        build_type=args.build_type or cfg.build_type,
        build_dir=args.build_dir.resolve() if args.build_dir else None,
        run_tests=not args.no_test,
        clean=args.clean or args.no_cache,
        deps=args.deps,
        caches=caches,
        defines=list(args.defines),
    )
    try:
        report = build.run(opts, (args.log_dir or cfg.log_dir).resolve(), docker_image=args.docker)
    finally:
        caches.cleanup()
    print(report.summary())
    return report.exit_code


def _run_run(args: argparse.Namespace) -> int:
    command = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not command:
        print("buildpulse: run needs a command, e.g. buildpulse run -- ./build.sh", file=sys.stderr)
        return 2
    cfg = config.load(Path.cwd())
    report = run.run(
        command,
        cwd=(args.cwd or Path.cwd()).resolve(),
        log_dir=(args.log_dir or cfg.log_dir).resolve(),
        name=args.name,
        docker_image=args.docker,
    )
    print(report.summary())
    return report.exit_code


def _run_compare(args: argparse.Namespace) -> int:
    if len(args.runs) not in (0, 2):
        print("buildpulse: compare takes two runs, or none for the last two", file=sys.stderr)
        return 2
    log_dir = (args.log_dir or config.load(Path.cwd()).log_dir).resolve()
    try:
        print(compare.run(args.runs, log_dir))
    except FileNotFoundError as exc:
        print(f"buildpulse: {exc}", file=sys.stderr)
        return 2
    return 0


def _run_scan(args: argparse.Namespace) -> int:
    cfg = config.load(Path.cwd())
    project_dir = (args.project_dir or cfg.project_dir).resolve()
    caches = cache.resolve(args.cache_dir or cfg.cache_dir, None, compiler_cache="none")
    report = scan.run(project_dir, (args.log_dir or cfg.log_dir).resolve(),
                      fail_on=args.fail_on, env={"CONAN_HOME": str(caches.conan_home)})
    print(report.summary())
    meta = report.meta
    print(f"sbom:   {meta['sbom']['components']} components "
          f"({meta['source']['name']} {meta['source']['version']})")
    def findings(counts: dict | None) -> str:
        if counts is None:
            return "no report"
        return ", ".join(f"{n} {level}" for level, n in counts.items()) or "0 findings"

    print(f"sca:    {findings(meta['sca']['findings'])}  (gate: {meta['fail_on']} and above)")
    print(f"sast:   {findings(meta['sast']['findings'])}")
    return report.exit_code


def _default_holder() -> str:
    import getpass
    import os
    import socket

    if os.environ.get("GITHUB_RUN_ID"):
        return (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
                f"{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    return f"{getpass.getuser()}@{socket.gethostname()}"


def _run_device_test(args: argparse.Namespace) -> int:
    if not args.firmware.is_file():
        print(f"buildpulse: firmware {args.firmware} not found", file=sys.stderr)
        return 2
    cfg = config.load(Path.cwd())
    project_dir = (args.project_dir or cfg.project_dir).resolve()
    test_cmd = args.test_cmd[1:] if args.test_cmd[:1] == ["--"] else args.test_cmd
    report = device_test.run(
        args.pool, args.firmware.resolve(), args.version or scan.project_version(project_dir),
        (args.log_dir or cfg.log_dir).resolve(), holder=args.holder or _default_holder(),
        test_cmd=test_cmd or None, project_dir=project_dir, labforge=args.labforge, ttl=args.ttl,
    )
    print(report.summary())
    meta = report.meta
    device = (meta.get("device") or {}).get("device") or "-"
    print(f"device: {device}  firmware {meta['firmware']['version']} (sha256 {meta['firmware']['sha256'][:12]})"
          f"  result: {meta['result']}")
    return report.exit_code


def _run_triage(args: argparse.Namespace) -> int:
    cfg = config.load(Path.cwd())
    log_dir = (args.log_dir or cfg.log_dir).resolve()
    try:
        report = compare.resolve_run(args.run, log_dir)
    except FileNotFoundError as exc:
        print(f"buildpulse: {exc}", file=sys.stderr)
        return 2
    project_dir = (args.project_dir or cfg.project_dir).resolve()
    result = triage.build(report, project_dir, context=args.context)
    print(result.to_json() if args.json else result.to_markdown())
    return 0


def _resolve_log(ref: str, log_dir: Path) -> Path | None:
    path = Path(ref)
    if path.is_file():
        return path
    run_dir = latest_run(log_dir) if ref == "latest" else (
        path if path.is_dir() else log_dir / ref)
    full_log = run_dir / "full.log" if run_dir else None
    return full_log if full_log and full_log.is_file() else None


def _run_analyze_log(args: argparse.Namespace) -> int:
    log_dir = (args.log_dir or config.load(Path.cwd()).log_dir).resolve()
    logfile = _resolve_log(args.logfile, log_dir)
    if logfile is None:
        print(f"buildpulse: no log '{args.logfile}' (looked in {log_dir})", file=sys.stderr)
        return 2
    issues = analyze_log.parse(logfile.read_text(errors="replace"))
    print(analyze_log.render(issues, as_json=args.json))
    return 1 if any(i.severity == "error" for i in issues) else 0


def _run_explain(args: argparse.Namespace) -> int:
    cfg = config.load(Path.cwd())
    log_dir = (args.log_dir or cfg.log_dir).resolve()
    logfile = _resolve_log(args.log, log_dir)
    if logfile is None:
        print(f"buildpulse: no log '{args.log}' (looked in {log_dir})", file=sys.stderr)
        return 2
    environment: dict = {}
    report = logfile.parent / "report.json"
    if report.is_file():
        meta = json.loads(report.read_text()).get("meta", {})
        environment = {k: meta.get(k) for k in ("preset", "build_type", "docker_image")}
    patterns = args.patterns or cfg.root / explain.DEFAULT_PATTERNS
    result = explain.explain(logfile.read_text(errors="replace"), patterns, backend=args.llm,
                             model=args.model, timeout=args.timeout, before=args.before,
                             environment=environment)
    body = result.to_markdown(args.run_url)
    print(result.to_json() if args.json else body)
    if args.post != "none":
        print(f"comment: {explain.post_comment(args.post, body)}", file=sys.stderr)
    if report.is_file():
        (logfile.parent / "explain.json").write_text(result.to_json())
    return 0


def _run_codecheck(args: argparse.Namespace) -> int:
    if args.list_rules:
        print("\n".join(codecheck.rule_names()))
        return 0
    root = Path.cwd()
    paths = [p.resolve() for p in args.paths] or [config.load(root).project_dir]
    files, findings = codecheck.check(paths)
    for finding in findings:
        print(finding.render(root))
    if args.junit:
        args.junit.parent.mkdir(parents=True, exist_ok=True)
        args.junit.write_text(codecheck.to_junit(files, findings, root))
    rules = len({f.rule for f in findings})
    print(f"codecheck: {len(files)} file(s), {len(findings)} finding(s) in {rules} rule(s)",
          file=sys.stderr)
    return 1 if findings else 0


def _run_eval_list(args: argparse.Namespace) -> int:
    from buildpulse.evaluation import cases as eval_cases

    for case in eval_cases.load_cases(args.cases_dir):
        print(f"{case.id:34} {case.category:8} {case.expect:8} {','.join(case.presets):28} "
              f"{case.title}")
    return 0


def _run_eval_run(args: argparse.Namespace) -> int:
    import tempfile
    from datetime import datetime

    from buildpulse.evaluation import agents, report, runner
    from buildpulse.evaluation import cases as eval_cases

    repo = Path.cwd()
    selected = eval_cases.load_cases(args.cases_dir, args.cases)
    agent = agents.make_agent(args.agent, model=args.model, defines=args.defines)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = f"{stamp}-{args.agent}" + ("-raw" if args.context == "raw" else "") + (
        "-noexp" if args.no_experience else "")
    out_dir = args.out / label
    workdir = args.workdir or Path(tempfile.mkdtemp(prefix="buildpulse-eval-"))
    opts = runner.EvalOptions(
        repo=repo, workdir=workdir.resolve(),
        hidden_tests=args.hidden_tests if args.hidden_tests.is_dir() else None,
        context=args.context, experience=not args.no_experience, deps=args.deps,
        defines=args.defines, keep=args.keep)
    results = runner.run(selected, agent, opts,
                         progress=lambda msg: print(msg, file=sys.stderr, flush=True))
    # Scores travel with the cases, so dashboards (LabForge /autofix) need not recompute them.
    results["summary"] = report.summarize(results["cases"])
    results["categories"] = report.by_category(results["cases"])
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    text = report.render(results)
    (out_dir / "report.md").write_text(text)
    print(text)
    print(f"results: {out_dir}/results.json  workspaces: {workdir}", file=sys.stderr)
    invalid = sum(c["verdict"] == "invalid-case" for c in results["cases"])
    return 2 if invalid else 0


def _run_eval_report(args: argparse.Namespace) -> int:
    from buildpulse.evaluation import report

    print(report.render(json.loads(args.results.read_text())))
    return 0


def _run_eval_compare(args: argparse.Namespace) -> int:
    from buildpulse.evaluation import report

    print(report.compare(json.loads(args.a.read_text()), json.loads(args.b.read_text())))
    return 0


def _run_guardrails(args: argparse.Namespace) -> int:
    import subprocess
    from dataclasses import asdict

    from buildpulse.evaluation import guardrails

    try:
        found = guardrails.check_git(args.repo, args.base, args.head)
    except subprocess.CalledProcessError as err:
        print(f"buildpulse guardrails: git failed: {err.stderr.strip()}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([asdict(v) for v in found], indent=2))
    else:
        for v in found:
            print(f"{v.rule:20} {v.detail}")
        print(f"{len(found)} guardrail violation(s) in {args.base}...{args.head}"
              if found else f"guardrails: clean ({args.base}...{args.head})", file=sys.stderr)
    return 1 if found else 0


def _run_policy_show(args: argparse.Namespace) -> int:
    from buildpulse import policy
    from buildpulse.evaluation.cases import CATEGORIES

    pol = policy.load(args.file)
    print(f"{args.file}: {pol.source or 'no benchmark source'}"
          + (f", updated {pol.updated}" if pol.updated else ""))
    for cat in CATEGORIES:
        note = pol.notes.get(cat, "")
        print(f"  {cat:8} {pol.level(cat)}  {note}")
    return 0


def _run_policy_level(args: argparse.Namespace) -> int:
    from buildpulse import policy

    print(policy.load(args.file).level(args.category))
    return 0


def _run_policy_update(args: argparse.Namespace) -> int:
    from buildpulse import policy

    old = policy.load(args.file)
    try:
        new = policy.from_results(json.loads(args.results.read_text()), args.results.as_posix())
    except ValueError as err:
        print(f"buildpulse policy: {err}", file=sys.stderr)
        return 2
    text = policy.dump(new)
    if args.write:
        args.file.write_text(text)
        from buildpulse.evaluation.cases import CATEGORIES
        for cat in CATEGORIES:
            if old.level(cat) != new.level(cat):
                print(f"{cat}: {old.level(cat)} -> {new.level(cat)}", file=sys.stderr)
    else:
        print(text, end="")
    return 0


def _run_policy_set(args: argparse.Namespace) -> int:
    from buildpulse import policy

    try:
        pol = policy.set_level(policy.load(args.file), args.category, args.level, args.reason)
    except ValueError as err:
        print(f"buildpulse policy: {err}", file=sys.stderr)
        return 2
    args.file.write_text(policy.dump(pol))
    print(f"{args.category} = {pol.level(args.category)}")
    return 0


def _run_learn(args: argparse.Namespace) -> int:
    from buildpulse import learn
    from buildpulse.commands.explain import Pattern

    if args.results:
        candidates = learn.from_results(json.loads(args.results.read_text()))
    elif args.symptom and args.where and args.root_cause and args.fix:
        candidates = [Pattern(args.symptom, args.where, args.root_cause, args.fix)]
    else:
        print("buildpulse learn: give --from results.json, or all of --symptom --where "
              "--root-cause --fix", file=sys.stderr)
        return 2
    added = 0
    pending: list = []
    for cand in candidates:
        out = learn.add(args.patterns, cand, write=not args.dry_run, pending=pending)
        if out.added:
            added += 1
            print(f"+ {cand.symptom[:90]}")
        else:
            print(f"= {cand.symptom[:90]}\n    already known: {out.duplicate_of.symptom[:80]}")
    print(f"{added} new, {len(candidates) - added} already known"
          + (" (dry run)" if args.dry_run else f" -> {args.patterns}"), file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
