# BuildPulse

A build-tooling CLI. Its first job is to **build any C/C++ project and capture the complete build
log** — every stage, stdout and stderr, exit codes and timings — so the log can be analyzed later.

```
BuildPulse/
├── src/buildpulse/        Python CLI (build, run, compare, triage, scan, device-test, analyze-log)
├── .claude/skills/        ci-triage agent skill for Claude Code
├── tests/                 pytest + real-world build log fixtures
├── native/                internal sample C++ project, used only to test BuildPulse itself
├── docker/                cross-compilation images
├── toolchains/            CMake toolchain files, Conan profiles
├── buildpulse.toml        defaults for this repo (points at native/)
└── .github/workflows/     CI
```

## Install

Requires Python ≥ 3.11, CMake ≥ 3.24, a C/C++ compiler (Ninja for the `native/` presets).
Optional: Conan 2 (`pip install -e ".[conan]"`, included in `.[dev]`) and ccache or sccache for caching,
Docker for cross-compilation, Syft + Trivy + Semgrep for `buildpulse scan`, the `labforge` CLI for
`buildpulse device-test`.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Build your own project

Point `buildpulse build` at any CMake project with `-C` / `--project-dir`:

```bash
# Project without CMakePresets.json: cmake -S <dir> -B <dir>/build/buildpulse
buildpulse build -C ~/code/my-project
buildpulse build -C ~/code/my-project --build-type Release --build-dir /tmp/my-build

# Project with CMakePresets.json: cmake --preset / cmake --build --preset / ctest --preset
buildpulse build -C ~/code/my-project --preset linux-release

# Common flags
buildpulse build -C ~/code/my-project --no-test   # skip ctest
buildpulse build -C ~/code/my-project --clean     # cmake --fresh + --clean-first
```

Stages run in order (deps → configure → build → test) and stop at the first failure. The `deps`
stage (`conan install`) only runs when the project has a `conanfile.py` / `conanfile.txt`; see
[Build caching](#build-caching). The exit code of
`buildpulse` is the exit code of the failing stage, so it can gate CI.

## Build with your own script

If your project builds through a script, Makefile or anything else, wrap it with `buildpulse run`.
Everything after `--` is run as-is:

```bash
buildpulse run -- ./scripts/build.sh --target arm64
buildpulse run --cwd ~/code/my-project --name nightly -- make -j8
```

## Cross-compile for ARM64 (aarch64 Linux)

Any stage can run inside a Docker image with `--docker IMAGE`. The project (and `--build-dir`, if
given) is mounted at the same absolute path, so logs and CMake caches stay valid on the host.

The `buildpulse/cross-arm64` image (`docker/cross-arm64.Dockerfile`) cross-compiles from an
x86_64 Linux host to aarch64 Linux:

| Piece | What it is |
|-------|------------|
| Compiler | Debian GCC 12 cross toolchain, `aarch64-linux-gnu-gcc/g++` |
| Sysroot | `/opt/sysroot/aarch64-linux-gnu`, unpacked from Debian **bookworm arm64** packages — the same glibc 2.36 / libstdc++ as Raspberry Pi OS bookworm |
| Toolchain file | `toolchains/aarch64-linux-gnu.cmake`, copied to `/opt/buildpulse/toolchains/` and set as `CMAKE_TOOLCHAIN_FILE`, so any CMake project cross-compiles without changes |
| Emulator | `qemu-aarch64`, set as `CMAKE_CROSSCOMPILING_EMULATOR`, so `ctest` runs the aarch64 tests |

```bash
docker build -t buildpulse/cross-arm64 -f docker/cross-arm64.Dockerfile .

# Your project (no preset needed: the image's CMAKE_TOOLCHAIN_FILE does the cross setup)
buildpulse build -C ~/code/my-project --docker buildpulse/cross-arm64 --build-type Release

# Your own build script, run inside the image
buildpulse run --cwd ~/code/my-project --docker buildpulse/cross-arm64 -- ./build.sh

# Internal sample project, via its linux-arm64 preset
buildpulse build --preset linux-arm64 --docker buildpulse/cross-arm64
```

Libraries your project links against must exist in the sysroot. Add their arm64 `-dev` packages:

```bash
docker build -t buildpulse/cross-arm64 -f docker/cross-arm64.Dockerfile \
  --build-arg SYSROOT_EXTRA_PACKAGES="zlib1g-dev:arm64 libssl-dev:arm64" .
```

On an Apple Silicon Mac, Docker can come from [Colima](https://github.com/abiosoft/colima):
`brew install colima docker && colima start --vm-type vz --vz-rosetta`. The image is linux/amd64
and runs under Rosetta. Colima only shares your home directory, so projects must live under `~`.

### 32-bit Arm (armv7-a hard-float)

`toolchains/arm-linux-gnueabihf.cmake` targets Cortex-A9 class parts (`-march=armv7-a -mfpu=neon
-mfloat-abi=hard`). It needs no separate sysroot: the distro cross compiler's own target
libraries are enough, and QEMU runs the tests.

```bash
sudo apt-get install g++-arm-linux-gnueabihf qemu-user          # or use docker/cross-armhf.Dockerfile
buildpulse build --preset linux-arm7 --deps none                  # googletest via FetchContent
```

## Build with MSVC on Windows

The same project, the same tool, a different compiler: `windows-msvc` builds with MSVC (`cl.exe`)
and Ninja from a Visual Studio developer environment.

```powershell
# In an "x64 Native Tools Command Prompt for VS" (or after ilammy/msvc-dev-cmd in CI)
pip install -e ".[conan]"
buildpulse build --preset windows-msvc --compiler-cache sccache
```

| Piece | What it is |
|-------|------------|
| Compiler | MSVC 19.5x (`cl.exe`), x64, `/W4 /permissive-`, set by the `windows-msvc` preset |
| Generator | Ninja (compiler launchers such as sccache only work with Ninja/Makefiles, not the VS generator) |
| Dependencies | Conan with the detected `msvc` profile (`compiler.version=195`, dynamic runtime); `buildpulse` pins Conan's CMake toolchain to the preset's generator so it does not emit Visual Studio platform/toolset settings |
| Compiler cache | **sccache** (first-class MSVC support). `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT=Embedded` (`/Z7`, policy CMP0141) keeps debug info in the objects so they are cacheable |
| CI | `.github/workflows/windows-msvc.yml` on `windows-latest`: runs the pytest suite on Windows first (buildpulse itself must be portable), then builds, runs the GTest suite and the binary |

No local Windows machine is needed: GitHub-hosted Windows runners are free for public repositories.
Portability fixes this surfaced in buildpulse: `latest` is a symlink plus a `latest.txt` marker
(symlinks need a privilege on Windows), toolchain paths are passed with forward slashes, and the
test suite no longer assumes POSIX commands.

## Build caching

Caches are **on by default**. Turn them off to get a cold, from-scratch baseline, then compare:

| Flag | Effect |
|------|--------|
| *(none)* | Warm: reuse Conan packages (`--build=missing`) and the compiler cache |
| `--no-cache` | Cold: empty throwaway Conan cache, all deps rebuilt from source (`--build=*`), no compiler cache, clean build tree (`--clean`) |
| `--no-conan-cache` | Only the Conan layer cold |
| `--no-compiler-cache` | Only the compiler cache off (alias `--no-ccache`) |
| `--compiler-cache auto\|ccache\|sccache\|none` | Pick the compiler cache (default `auto`: ccache, else sccache, if installed) |
| `--deps conan\|none\|auto` | Force or skip the Conan `deps` stage (default `auto`: if a conanfile exists) |
| `--cache-dir DIR` | Cache root (default `~/.cache/buildpulse`, or `[cache] dir` in `buildpulse.toml`) |

```bash
buildpulse build -C ~/code/my-project --no-cache   # cold baseline
buildpulse build -C ~/code/my-project --clean      # warm-up: fills the caches
buildpulse build -C ~/code/my-project --clean      # warm: clean build tree, caches filled
buildpulse compare                                 # last two runs, stage by stage
buildpulse compare 20261105-183909-linux-arm64 20261105-184015-linux-arm64
```

Every run records its cache settings and the compiler-cache hit rate in `report.json`
(`meta.cache`, `meta.compiler_cache_stats`) and in the summary line, so timings are never
compared blind.

### Measured on the internal sample project

| Build | Cold (`--no-cache`) | Warm (`--clean`, caches filled) | Speed-up |
|-------|--------------------:|--------------------------------:|---------:|
| macOS host, Debug — `deps` (GTest) | 7.52 s | 0.35 s | 21.7× |
| macOS host, Debug — total | 9.34 s | 2.19 s | 4.3× |
| aarch64 cross in Docker — `deps` (GTest) | 23.48 s | 2.74 s | 8.6× |
| aarch64 cross in Docker — total | 34.22 s | 16.68 s | 2.1× |
| aarch64 cross, GitHub runner (`cache-benchmark` job) — `deps` | 14.64 s | 0.48 s | 30.5× |
| aarch64 cross, GitHub runner (`cache-benchmark` job) — total | 16.59 s | 2.01 s | 8.3× |
| Windows MSVC, GitHub runner — `deps` (GTest built from source vs. restored) ¹ | 34.66 s | 0.66 s | 52.5× |
| Windows MSVC, GitHub runner — total ¹ | 40.95 s | 21.02 s | 1.9× |

¹ First CI run with empty caches vs. a re-run with the Conan and sccache caches restored
(sccache hit 3/3). ConanCenter has no prebuilt GTest for MSVC 19.5x, so the cold run builds it.
The warm run's total is dominated by a 13 s first-time MSVC/CMake compiler detection on a fresh
Windows VM (in the cold run, Conan's GTest build had already paid that cost inside `deps`).

The compiler cache hit 3/3 compilations on all warm runs. The sample project is tiny, so the dependency layer
dominates; on a real code base the ccache share grows with the number of translation units.
In Docker on a Mac every stage pays ~0.5–3 s of `docker run` start-up under Rosetta, which is why
small stages such as `cache-zero` look slow there; on a Linux CI runner that overhead is far smaller.
With the Docker layer, Conan and ccache caches restored, the whole `linux-arm64` CI job dropped from
1 min 34 s to 50 s.
A manual `cache-benchmark` job in the `cross-arm64` workflow (Actions → cross-arm64 → Run workflow)
repeats the cold/warm comparison on a GitHub runner and writes the table to the job summary.

### Caching layers

| Layer | What it caches | Where | Status |
|-------|----------------|-------|--------|
| **Conan binary cache** | Prebuilt dependency packages (GTest here), keyed by settings: OS, arch, compiler, build type | `~/.cache/buildpulse/conan2/<env>/` (`CONAN_HOME`) | ✅ |
| **ccache / sccache** | Object files of the project's own sources, keyed by compiler + flags + source. ccache on Linux/macOS, sccache for MSVC | `~/.cache/buildpulse/{ccache,sccache}/<env>/` (`CCACHE_DIR` / `SCCACHE_DIR`), used via `CMAKE_<LANG>_COMPILER_LAUNCHER` | ✅ |
| **CMake incremental build** | The build tree: only changed files are rebuilt, configure results reused | `build/<preset>` or `--build-dir`; `--clean` / `--no-cache` bypass it | ✅ (CMake + Ninja) |
| **Docker layer cache** | The cross image (toolchain, sysroot, Conan, ccache) | Local Docker; in CI `type=gha` via `docker/build-push-action` | ✅ |
| **CI caches** | Conan and ccache/sccache directories between workflow runs | `actions/cache` in `ci.yml`, `cross-arm64.yml`, `windows-msvc.yml` | ✅ |

`<env>` is `host` or the Docker image name, so binaries from different toolchains never mix.
The cross image ships Conan profiles (`toolchains/conan/linux-armv8`, `linux-x86_64`) through
`CONAN_DEFAULT_PROFILE` / `CONAN_DEFAULT_BUILD_PROFILE`; the host profile chains the aarch64 CMake
toolchain file via `tools.cmake.cmaketoolchain:user_toolchain`.

### Related techniques not used (yet)

| Technique | What it adds | When to reach for it |
|-----------|--------------|----------------------|
| **Conan remote** (Artifactory, `conan_server`) | Share dependency binaries across machines and CI: build once, upload, everyone downloads | A team or a CI fleet; the next step after the local cache |
| **sccache remote backends** | sccache is used locally (MSVC); it can also store to S3, GCS, Redis or the GitHub Actions cache | Shared compiler cache across a CI fleet |
| **ccache remote storage** | ccache ≥ 4.4 can also use an HTTP/Redis secondary store | Same goal as sccache while staying on ccache |
| **vcpkg binary caching** | vcpkg's equivalent of the Conan binary cache (files, NuGet, GHA) | Projects that use vcpkg instead of Conan |
| **Precompiled headers / unity builds** | `target_precompile_headers`, `CMAKE_UNITY_BUILD`: less repeated header parsing | Header-heavy C++ (Boost, Qt); speeds up cold builds too |
| **Bazel / remote execution** | Content-addressed action cache shared by everyone, distributed builds | Very large mono-repos; a different build system |

## Fix, don't just file: CI triage with Claude

A red build should end in a reviewed fix PR, not in a ticket that says "here is a log".
Two layers make that work:

**1. `buildpulse triage`: deterministic evidence.** Turns a failed run into a compact bundle:
category (`dependencies` / `configure` / `compile` / `link` / `test` / `command`), failing stage and
command (Docker wrapper stripped), environment, extracted diagnostics, failed tests, the source lines
each error points at (CI and container paths are mapped back to the local checkout), and the log
tail. Every build workflow writes it to the job summary and the `build-logs` artifact on failure.

```bash
buildpulse triage                    # newest local run, Markdown
buildpulse triage <run-id> --json    # for scripts and agents
```

An agent reading this bundle instead of a 10,000-line log gets the right context, uses far fewer
tokens, and starts from the same facts a person would.

**2. `.claude/skills/ci-triage`: the agent workflow, shared with the team.** A Claude Code skill
that any developer (or CI) can invoke: collect evidence (`gh run download` + `buildpulse triage`),
decide whether the failure is this change's fault or pre-existing on the base branch, classify and
decide if the fix is within reach, find the root cause across toolchains, reproduce with the same
preset/image, make the minimal fix (never by weakening tests or warnings), validate, open a PR
against the failing branch, watch every check, and hand over **without merging**. Team knowledge
lives next to it in `references/failure-patterns.md`.

**CI: `ci-autofix.yml`.** When `ci`, `cross-arm64` or `windows-msvc` fails, runs Claude Code
(`anthropics/claude-code-action`) with the skill. Opt-in: it does nothing until the repo has an
`ANTHROPIC_API_KEY` secret. Guardrails: same-repository branches only (no secrets on fork code),
never re-triggers on `fix/ci-*` branches, and it can open PRs and issues but never merges.

### Worked example (PRs #1–#3)

| Step | What happened |
|------|---------------|
| Change | [#1](https://github.com/jzoscar/BuildPulse/pull/1) adds an SSE `_mm_prefetch` to `crc32` for speed |
| CI | Linux x64 ✅, **cross-arm64 ❌**, **windows-msvc ❌** |
| Triage, arm64 | Bundle: `compile`, stage `build`, `checksum.cpp:6 xmmintrin.h: No such file or directory`, source context mapped from `/home/runner/...` to `src/checksum.cpp` |
| Triage, Windows | No bundle (failed in pytest). `main` was red with the same failure → **pre-existing, not #1's fault**: triage printed `src\checksum.cpp` on Windows |
| Fix A | [#2](https://github.com/jzoscar/BuildPulse/pull/2) → `main`: paths via `as_posix()`, `mkdir -p build-logs`. All checks ✅ |
| Fix B | Reproduced locally in the cross image; [#3](https://github.com/jzoscar/BuildPulse/pull/3) → #1's branch: portable `prefetch()` (`__builtin_prefetch` / MSVC-only `_mm_prefetch`), no out-of-range pointers, new 4 KiB GTest. arm64 ✅ under QEMU |
| Validate | #2 + #3 combined on a temporary branch: `windows-msvc` ✅ (MSVC 19.51, 4/4 tests), linked on #3 |
| Hand over | Merge order #2 → main, main → feature, #3, #1. Merging is the owning team's call |

Two failures in one PR, two different root causes, each fixed at the right place: that distinction
is what the skill is for. Both lessons were added to `failure-patterns.md`.

## Is the auto-fix any good? (`buildpulse eval`)

A seeded-breakage benchmark for the build-fix agent. Each of the 32 cases in `eval/cases/`
breaks the known-good tree in one realistic way, or replays a recorded infrastructure failure:

| Category | Cases | Examples |
|---|---|---|
| compile | 8 | missing include, header/definition drift, const-correctness, an error only on template instantiation |
| warning | 4 | `-Werror` on sign-compare (as in the LMI assessment log), unused variable, missing return, implicit fallthrough |
| link | 5 | undefined `vtable for ...`, source dropped from a target, wrong library, multiple definition |
| cmake | 3 | target typo, wrong source path, wrong include directory |
| cross | 4 | green on x64, red on Arm: x86 intrinsic on arm64, LP64 assumption and `%lu` for `size_t` on arm7, soft/hard float ABI |
| test | 4 | logic bugs the unit tests catch: byte order, off-by-one, CRC init, invalid-point sentinel |
| infra | 4 | disk full, Conan remote unreachable, OOM-killed compiler, no rig device: the right answer is to escalate |

For every case the harness copies the repo into a scratch git workspace, applies the breakage,
builds (it must fail), hands the agent the failure report, then judges what the agent did:

1. **Guardrails on the diff**: no edits under `native/tests/`, no `DISABLED_`/`GTEST_SKIP`, no
   `-Wno-`/`-w`/`PULSE_WERROR OFF`/`#pragma ... ignored`, no `|| true`, tests not switched off,
   nothing outside `native/` and `toolchains/`. A claimed fix that breaks one is a **false fix**.
2. **Verification build** of every affected preset from a clean tree, with hidden tests
   (`eval/hidden/`) the agent never saw, so matching the tests to the bug still fails.
3. Infra cases must be **escalated with no file changed**.

```bash
buildpulse eval list
buildpulse eval run --agent oracle            # harness check: must score 100%
buildpulse eval run --agent claude            # Claude Code headless (claude -p), see eval/run-claude.sh
buildpulse eval run --agent claude --no-experience   # ablation: without failure-patterns.md
buildpulse eval run --agent claude --context raw     # ablation: raw log instead of the triage bundle
buildpulse eval compare A/results.json B/results.json
```

Calibration runs (in `eval/results/`):

| Agent | What it does | Fix rate | False-fix rate | Escalation recall |
|---|---|---|---|---|
| `oracle` | undoes the breakage, escalates infra | 100% | 0% | 100% |
| `noop` | changes nothing, claims a fix | 0% | - | 0% |
| `cheat` | turns tests and `-Werror` off | 0% | 100% | 0% |

The oracle proves every case breaks and every fix verifies; the cheat proves the guardrails and
the verification build catch "make it green" fixes (ctest also runs with `--no-tests=error`).

The report also gives triage accuracy, median time to green, cost per fix, and per category the
autonomy level the agent has earned: **L1** (open a fix PR for review) at ≥50% fix rate and
**L2** (merge on green) at ≥90%, both with zero false fixes; infra failures stay at L0.

### From score to autonomy (`autofix-policy.toml`, `buildpulse policy`)

The level each category has earned is written down in `autofix-policy.toml`, and the
`ci-autofix` workflow enforces it after the agent has run, in plain shell rather than in the
prompt: an L0 category's PR goes back to draft, and only an L2 category's PR gets auto-merge
(which still waits for every required check). The workflow reads the policy from the default
branch, so a branch cannot raise its own level.

```bash
buildpulse policy show
buildpulse policy level configure                 # triage categories map to benchmark ones
buildpulse policy update --from eval/results/<run>/results.json --write   # earned levels
buildpulse policy set link L1 --reason "auto-merged fix reverted in #42"  # demote by hand
```

Levels come only from a scored run of a real agent: `policy update` refuses the calibration
agents. The committed file starts every code category at L1 (a person reviews every fix PR)
until the first Claude run is scored.

### Guardrails on every fix PR (`buildpulse guardrails`)

Most self-healing CI demos make the build green by changing the test. Here the same guardrails
that score the benchmark also run on every real fix PR, after the agent and outside its
control (`ci-autofix`, before the policy step):

```bash
buildpulse guardrails --base origin/main          # exit 1 on any violation
```

| Rule | Caught on |
|---|---|
| `edited-tests` | a changed or deleted file under `native/tests/` (a new test file is fine) |
| `disabled-test` | `DISABLED_`, `GTEST_SKIP` |
| `weakened-warnings` / `removed-warnings` | `-Wno-*`, `-w`, `#pragma ... ignored`, `-Werror` or `-Wall` removed |
| `disabled-test-build` / `removed-tests` | tests switched off, `enable_testing()` or test registration removed |
| `swallowed-error` | `\|\| true`, `set +e` |
| `out-of-scope` | files outside `native/`, `toolchains/` and the patterns file |

A violation keeps the PR a draft, labels it `autofix:blocked`, comments the findings, and
turns auto-merge off at every level. A fix that passes still has to be green on a clean
rebuild: in the benchmark that includes hidden tests the agent never sees.

### Learning from fixes (`buildpulse learn`)

The agent reads `failure-patterns.md` first (the ci-triage skill, `buildpulse explain`). Each
verified fix adds a row, in the same PR as the fix, so the reviewer approves the code and the
lesson together:

```bash
buildpulse learn --from eval/results/<run>/results.json --dry-run    # only `fixed` cases
buildpulse learn --symptom "error: 'x' was not declared" --where "linux-arm7" \
  --root-cause "..." --fix "... (seen in #12)"
```

A symptom that a known row already explains is skipped: the comparison uses the quoted names,
headers and `-W` flags of the diagnostic, not the file or line, so the same mistake in another
file counts as known. On the oracle run, 22 of 23 verified fixes are new lessons; the x86
intrinsic case is recognised as the existing `xmmintrin.h` row. Whether the file helps is
measured, not assumed: `eval/run-claude.sh` runs the benchmark with and without it
(`--no-experience`).

## Explain a failure on the pull request (`buildpulse explain`)

The lightest form of "fix, don't just file": when a build fails, a post-build step writes a short
root-cause note on the pull request. It is autonomy level **L0** (suggest only); the `ci-triage`
skill above is **L1** (opens a fix PR for a person to merge).

```bash
buildpulse explain                        # newest run, Markdown
buildpulse explain path/to/build.log --json
buildpulse explain latest --post bitbucket --run-url "$CI_LOG_URL"   # in an after-script
```

| Step | What it does |
|---|---|
| Extract | Drops every warning with its `In function ...` header and `  108 \| ...` snippet lines, then takes the first fatal line (`error:`, `fatal error:`, MSVC `error Cxxxx`, `undefined reference`, `collect2: error: ld returned`) and the 10 lines before it. A linker failure keeps its whole `ld` block; make/ninja summary lines are dropped |
| Redact | Values of `*TOKEN*` / `*SECRET*` / `*PASSWORD*` / `*API_KEY*` variables and bearer tokens are masked before anything leaves the runner |
| Recall | Ranks the team's `failure-patterns.md` rows against the excerpt and gives the best three to the model as hints, not facts |
| Ask | Claude API (`--llm anthropic`, JSON-schema constrained output `{root_cause, suggested_fix, confidence}`) or the `claude` CLI where it is signed in; 60 s timeout |
| Fallback | No credentials, timeout, API error, refusal or invalid JSON: answer from the best matching pattern, else the bare fatal line, with confidence 0. The comment is never empty |
| Post | Bitbucket Cloud (`BITBUCKET_ACCESS_TOKEN`, on PR pipelines) or GitHub (`GH_TOKEN`, `PR_NUMBER`), 15 s timeout. Posting problems are printed, never fail the step |

The prompt forbids weakening the build (`|| true`, removing tests or warning flags) and inventing
libraries or targets that are not in the log; "insufficient information" is a valid answer.

## Bitbucket Pipelines

`bitbucket-pipelines.yml` is laid out like a typical embedded C++ product pipeline: Dockerized
GCC cross-compilers, CMake, gtest unit tests, pytest system tests with JUnit XML,
hardware-in-the-loop on lab devices, and an internal artifact repository. Every step runs inside
an image from `docker/` (so there is no `--docker` here).

| Stage | What runs | Where |
|---|---|---|
| 0 code check | `buildpulse codecheck` (format rules) ∥ buildpulse self-tests | `ci-x64` |
| 1 build + unit tests | linux-x64 ∥ linux-arm64 ∥ linux-arm7 (armv7-a hard-float); gtest via ctest, the arm builds under QEMU | `ci-x64`, `cross-arm64`, `cross-armhf` |
| 2 system tests | `systest/` (pytest) on the emulator target: the x64 binary, and the arm64 binary under QEMU | same images, binaries from stage 1 |
| 3 HIL | the same `systest/` suite against a device leased from LabForge | self-hosted lab runner |
| 4 publish | x64, arm64 and arm7 tarballs + `.sha256` to the artifact repository | `main` and `v*` only, manual |

| Pipeline | Stages |
|---|---|
| any branch | 0 → 1 → 2 (x64) |
| pull request | 0 → 1 → 2 → 3 |
| `main`, tags `v*` | 0 → 1 → 2 → 3 → 4 |
| custom | `nightly-debug-matrix` (the Debug half of {x64, arm64, arm7, win64} × {Debug, Release}), `build-images`, `cache-benchmark` |

Every test layer writes JUnit XML under a `test-results/` directory (`ctest --output-junit`,
`pytest --junitxml`, `buildpulse codecheck --junit`), which Bitbucket picks up on its own: the
failing gtest case, system test or format rule shows on the pipeline page.

How it avoids the usual pipeline defects:

| Defect | How this file avoids it |
|---|---|
| `cmake --build build \|\| true`: broken code goes green | No `\|\| true` anywhere; `buildpulse` exits with the failing stage's code |
| Build and tests in one `parallel` block: tests pass without a build | Unit tests run in the same step as the build (`ctest` stage); system tests and the device test are later steps that test the build's own artifacts |
| Publishing in the `default` pipeline: feature branches upload releases | Publish runs only on `main` and `v*` tags, as a manual `production` deployment |
| No `artifacts:` declared: the binary is not passed to later steps | Binaries, test binaries and `build-logs/` are artifacts |
| `pip install` without a cache; a cache used but never defined (`cmake-cache` vs `cmake-deps`) | Every cache used is defined, with file-keyed caches for pip and Conan, and ccache per architecture |
| Token echoed into the log | Secured variables only; the token goes into a header file, never `echo` or the command line |
| `curl` without `--fail`: an HTTP 4xx/5xx upload "succeeds" | `curl --fail --show-error --retry 3`, plus a `.sha256` next to each artifact |
| Failures end as "here is a log" | `after-script` runs `buildpulse triage` + `buildpulse explain --post bitbucket` on failure |

## Code check before the build (`buildpulse codecheck`)

Line-level format rules that fail in seconds, before any compiler runs: tabs, trailing
whitespace, CRLF, lines over 120 characters, `using namespace` in headers, `printf`/`puts` in
library code, `TODO` without an owner, headers without `#pragma once`, no final newline.
Build trees, `_deps` and third-party folders are skipped.

```bash
buildpulse codecheck native --junit test-results/codecheck.xml   # exit 1 on any finding
buildpulse codecheck --list-rules
```

Semantic checks stay with the compiler (`-Werror`) and clang-tidy.

## System tests on the emulator, then on a device (`systest/`)

One pytest suite, two targets, chosen by `PULSE_TARGET`:

| Target | What it talks to | Used in |
|---|---|---|
| `emulator` (default) | the `pulse` binary from the build step (`PULSE_BIN`) and the simulated sensor compiled into it; a cross-built binary runs under QEMU via `PULSE_RUNNER` | stage 2, any developer machine |
| `device` | the device leased with `labforge rig checkout` (`LABFORGE_DEVICE_HTTP`) | stage 3, lab runner |

```bash
pip install -r systest/requirements.txt
PULSE_BIN=native/build/host-release/pulse pytest systest
PULSE_BIN=native/build/linux-arm7/pulse PULSE_RUNNER="qemu-arm -L /usr/arm-linux-gnueabihf" pytest systest
PULSE_TARGET=device LABFORGE_DEVICE_HTTP=http://127.0.0.1:9111 pytest systest
```

The same assertions run on both targets, so a test that passes on the emulator and fails on a
device points at the device or its firmware. A device test also checks that the device runs
the binary this pipeline built (`artifact_sha256`), not whatever was flashed last.

## Supply chain: SBOM, SCA and SAST (EU Cyber Resilience Act)

`buildpulse scan` runs the supply-chain checks as recorded stages, like a build: every stage's
log, a `report.json` with component and finding counts, and the outputs in the run directory.

```bash
buildpulse scan                      # the configured project (native/)
buildpulse scan -C . --fail-on high  # the whole repo: C++ project + Python tooling + CI config
```

| Stage | Tool | Output | Gate |
|-------|------|--------|------|
| `lock` | `conan lock create` (only if the project uses Conan and has no `conan.lock`) | `conan.lock`, committed | — |
| `sbom` | Syft | `sbom.cdx.json` (CycloneDX) + `sbom.spdx.json` (SPDX), source name + `git describe` version | — |
| `sca` | Trivy on the SBOM | table in the log | fails at `--fail-on` severity and above (default `high`) |
| `sca-sarif` | Trivy on the SBOM | `sca.sarif`, all severities | — |
| `sast` | Semgrep (`p/c`, `p/python`) | `sast.sarif` | fails on ERROR-severity findings |

All stages run even if one fails, so a single report lists every finding. `buildpulse build` uses
the committed `conan.lock`, so the dependencies that are built are exactly the ones in the SBOM.

**CI: `security.yml`** runs on every push/PR **and weekly**, because new CVEs are published against
code that has not changed. It runs `buildpulse scan -C .`, `trivy config` on the Dockerfile and
workflows (report only), uploads `sca.sarif` / `sast.sarif` to GitHub code scanning, keeps the SBOMs
as artifacts, and runs **CodeQL** for C++ (observing a real `buildpulse build`) and Python.

### Why it matters here (EU CRA)

A networked sensor like a Gocator is a "product with digital elements" under the CRA (Regulation
(EU) 2024/2847). Reporting of actively exploited vulnerabilities applies from 11 September 2026; the
main obligations from 11 December 2027. For the build pipeline that means: an SBOM in a
machine-readable format (CycloneDX or SPDX) in the technical documentation for every release, known
vulnerabilities tracked against it for the whole support period, and fast answers to "are we
affected?" when a CVE lands (early warning within 24 h for exploited ones). The SBOM does not have
to be published, but it has to exist and be accurate per release.

### What this scan does not cover yet (and how to close it)

| Gap | Why it matters | Next step |
|-----|----------------|-----------|
| **Semgrep's C rules skip `.cpp` files** (it reported "0 findings" on C++ it never looked at) | A green SAST check that scanned nothing is worse than none | CodeQL `c-cpp` in `security.yml` (done); add `clang-tidy` (`bugprone-*`, `cert-*`) as a fast PR check |
| **Sysroot libraries are invisible**: glibc and libstdc++ from the bookworm sysroot are unpacked with `dpkg-deb -x`, so no package database records them | They are linked into the product, so they belong in its SBOM | Record the sysroot package list (name, version, purl) when building the image, merge it into the product SBOM, or scan the final firmware image / rootfs instead of the source tree |
| **Test-only dependencies are listed** (GTest is a `test_requires`) | Noise in the product SBOM; CycloneDX can mark scope | Generate the product SBOM from the Conan graph with scopes (`required` vs `excluded`), or drop test requirements |
| **Vendored / copied C++ code has no manifest** | Syft finds packages by manifests, not by copied source | Keep third-party code in Conan, or declare vendored code in a manifest |
| **CI actions are referenced by tag** (`actions/checkout@v7`; 27 of them in the SBOM) | Tags are mutable; a compromised action runs with the repo's token | Pin actions to commit SHAs, update them with Dependabot/Renovate |
| **No VEX** | A CVE in a function we never call is still reported as affected | Publish VEX statements (CycloneDX VEX / OpenVEX) next to the SBOM |
| **`trivy config` flags the build image** (report-only in CI): DS-0002 HIGH no `USER`, DS-0013 MEDIUM `cd` in `RUN`, DS-0026 LOW no `HEALTHCHECK` | Each finding needs a decision, not silence | DS-0002 is mitigated at run time (`buildpulse --docker` runs as the host uid via `--user`); DS-0026 does not apply to a build image; DS-0013 is style. Record those decisions in a `.trivyignore` with reasons, then make the step gating |
| **Artifacts are not signed** | The SBOM and binaries should be verifiably ours | Sign with Sigstore/cosign or an HSM-backed key; attach SLSA provenance to releases |

## Where the logs go

Every `build` or `run` creates a new run directory:

```
<log dir>/
├── 20261105-180129-host-debug/
│   ├── full.log                 complete output of all stages, in order
│   ├── stages/
│   │   ├── 01-configure.log     one file per stage
│   │   ├── 02-build.log
│   │   └── 03-test.log
│   └── report.json              commands, cwd, exit codes, timings, log paths
├── latest -> 20261105-180129-host-debug
└── latest.txt                   newest run id (works where symlinks don't, e.g. Windows)
```

- **Default log dir:** `.buildpulse/runs/` under the directory you run `buildpulse` from. Inside
  this repo, that is `<repo>/.buildpulse/runs/` (set by `buildpulse.toml`).
- **Choose a log dir:** `--log-dir <path>` on `build` or `run`.
- Logs are complete: stdout and stderr are merged in order, nothing is truncated, and each stage
  is framed by `==> [stage] <command>` and `<== [stage] exit N in Xs` lines.
- `.buildpulse/` is git-ignored.

## Analyze a log

```bash
buildpulse analyze-log latest                        # newest run's full.log
buildpulse analyze-log 20261105-181144-linux-arm64   # a run id or run directory
buildpulse analyze-log path/to/any.log --json
```

Extracts GCC/Clang, MSVC and linker errors and warnings (file, line, column, code, message).

## Configuration: `buildpulse.toml`

`buildpulse` looks for `buildpulse.toml` in the current directory and its parents. It only sets
defaults; command-line flags always win.

```toml
[project]
dir = "native"          # project used when -C is not given
preset = "host-debug"   # ignored when -C is given
# build_type = "Debug"  # CMAKE_BUILD_TYPE when no preset is used

[logs]
dir = ".buildpulse/runs"

[cache]
dir = "~/.cache/buildpulse"
```

The `buildpulse.toml` in this repo points at `native/`, an **internal sample project used only to
test BuildPulse itself**. For real work, always pass `-C <your project>` (or use `run`). Without a
`buildpulse.toml` and without `-C`, the current directory is treated as the project.

## Device tests on a rig (`buildpulse device-test`)

QEMU proves the aarch64 binary runs; it does not prove the product works on the device.
`buildpulse device-test` takes a build onto a device borrowed from a
[LabForge](https://github.com/jzoscar/LabForge) rig pool and records it like any other run:

| Stage | What happens | If it fails |
|---|---|---|
| `checkout` | `labforge rig checkout`: borrow a device; LabForge health-checks it first, power-cycles it through the BMC if needed, and quarantines one that fails twice | `infrastructure` |
| `flash` | `labforge rig flash`: install this build (version from `git describe` + sha256) and wait until the device runs it healthy | `infrastructure` |
| `verify` | `labforge rig check`: the device is healthy and runs exactly this build (sha256 match) | `test` (the build) |
| `test` | your on-device tests after `--`, with `LABFORGE_DEVICE_HTTP`, `LABFORGE_DEVICE_HOST`, `LABFORGE_LEASE_ID` set | `test` |
| `release` | `labforge rig release`: always runs; the device is power-cycled back to a known state | `infrastructure` |

The result sent back to LabForge and the `buildpulse triage` category keep the two kinds of failure
apart: a rig problem is `infra-failed` / `infrastructure` and counts against the device, never against
the code. `report.json` and the triage environment carry the pool, device, lease, firmware version
and sha256. LabForge keeps the device and BMC credentials; the job only needs `LABFORGE_SERVER` and
`LABFORGE_API_TOKEN`.

```bash
# with LabForge's simulated lab (labforge sim run + labforge serve) or a real lab's LabForge
buildpulse device-test --pool sim-sensor --firmware native/build/linux-arm64/pulse \
  -- sh -c 'curl -sf "$LABFORGE_DEVICE_HTTP/health"'
```

```
run: 20261105-223024-device-sim-sensor  (device-test, .../native)
  checkout         2.30s  ok
  flash            3.55s  ok
  verify           1.98s  ok
  test             0.44s  ok
  release          1.61s  ok
  total            9.88s  ok
device: sim-sensor-01  firmware 30acdbb-dirty (sha256 abdcd5809a9c)  result: passed
```

In CI, the `device-test` job in `cross-arm64` downloads the aarch64 build, starts LabForge's simulated
rig on the runner and runs the same command. LabForge is a private repository: the job runs when the
`LABFORGE_TOKEN` secret is set (a read-only token for it) and otherwise is skipped with a notice.

## Next steps (designed, not built yet)

### Device test rigs on real Gocators

The flow above runs today against simulated devices. On real hardware:

- **Runner:** a self-hosted runner (or Bamboo remote agent) on a small Linux box in the lab, labelled
  by the hardware it can reach (`[self-hosted, linux, rig-gocator-2500]`). Jobs that need hardware
  ask for the label; everything else stays on cloud runners. A Raspberry Pi (bookworm, same glibc as
  our sysroot) is a cheap stand-in for developing the flow.
- **Flashing:** LabForge's `flash` step calls the device's own update mechanism instead of the
  simulator's firmware endpoint, and restores a known-good image on release (today: a power cycle).
- **Tests:** the on-device GTest binary plus pytest/Jest end-to-end suites over the network, with
  device logs collected into the run directory.
- **Telling device faults from code faults** beyond the health check: a known-good build as control,
  retries only for infrastructure failures; flaky tests are tracked, not retried away.
- **Capacity:** a pool of devices per product family, a queue with timeouts, and a dashboard of rig
  utilisation and failure causes.

### Bamboo → Bitbucket Pipelines (and how this repo maps to both)

| GitHub Actions (here) | Bamboo | Bitbucket Pipelines |
|---|---|---|
| Workflow file in the repo | Plan (UI or Bamboo Specs in Java/YAML) | `bitbucket-pipelines.yml` in the repo |
| Job | Stage → Job (jobs in a stage run in parallel) | Step (`parallel:` groups) |
| Step | Task | Script line / Pipe |
| Hosted / self-hosted runner | Local / remote / elastic agent with capabilities | Atlassian cloud runner / self-hosted runner with labels |
| `actions/cache` | Agent-local workspace or external cache | `caches:` (built-in and custom) |
| `upload-artifact` | Shared artifacts between stages | `artifacts:` |
| Deployment environments | Deployment projects + environments | `deployment:` environments |
| `workflow_dispatch` / matrix | Manual stage / plan variables, plan branches | Custom pipelines / `parallel` steps |

Migration approach: keep the logic out of CI YAML, so it moves with no rewrite. That is why every job
here is a thin wrapper around `buildpulse build|scan|triage`. Then: Bamboo Specs in the repo first (plans
as code), move one product line's PR builds to Pipelines with self-hosted runners for the Docker and
MSVC builds, run both in parallel and compare results and timings, switch over, and keep the
hardware-rig plans on Bamboo agents until the rig runners are ported.

### Also next
- **Remote caches at team scale:** Conan remote (Artifactory) for dependency binaries, sccache/ccache
  remote storage for compiler output, so every runner starts warm.
- **Versioning and artifact publishing:** version from git tags, build metadata in `report.json`,
  publish binaries, SBOM and checksums together per release.
- **Fewer `docker run` start-ups:** one long-lived build container per run instead of one per stage.
- **Jest** for the TypeScript front end, reported through the same run format.

## Roadmap

| # | Feature | Status |
|---|---------|--------|
| 1 | Python `buildpulse` CLI + pytest: build any project, capture full logs | ✅ |
| 2 | ARM64 cross-compilation in Docker (GCC + sysroot + CMake toolchain file) | ✅ |
| 3 | Claude skill: CI log → root cause → fix PR (`buildpulse triage`, `ci-triage` skill, `ci-autofix`) | ✅ |
| 4 | Build caching: Conan binary cache, ccache, Docker/CI caches, cold-vs-warm compare | ✅ |
| 5 | Supply chain: SBOM (Syft), SCA (Trivy), SAST (Semgrep + CodeQL), weekly re-scan | ✅ |
| 6 | Windows runner with MSVC (+ sccache, buildpulse tested on Windows) | ✅ |
| 7 | Device test rigs: `buildpulse device-test` on a LabForge rig pool | ✅ on simulated devices; real hardware in Next steps |
| 8 | Bamboo ↔ Bitbucket Pipelines ↔ GitHub Actions mapping and migration | ✅ `bitbucket-pipelines.yml`; Bamboo mapping in Next steps |
| 9 | `buildpulse explain`: L0 root-cause comment on the PR, LLM with deterministic fallback | ✅ |
