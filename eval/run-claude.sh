#!/usr/bin/env bash
# Score Claude Code on the benchmark, plus the ablations, on a machine where `claude -p` works.
#
#   eval/run-claude.sh                 # baseline + 2 ablations, all 32 cases (~1-2 h, ~$10-30)
#   eval/run-claude.sh link test       # only some categories or case ids
#   MODEL=claude-sonnet-5-5 eval/run-claude.sh
#
# Needs: the build tools of the presets (g++, cmake, ninja, ccache, g++-aarch64-linux-gnu,
# g++-arm-linux-gnueabihf, qemu-user), and either network access for googletest or
# EXTRA="-D FETCHCONTENT_SOURCE_DIR_GOOGLETEST=/usr/src/googletest" (Debian/Ubuntu libgtest-dev).
set -euo pipefail
cd "$(dirname "$0")/.."

claude -p "reply with ok" --max-turns 1 >/dev/null || {
  echo "claude -p does not work here: run 'claude' once to sign in" >&2; exit 1; }

cases=("$@")
model=(${MODEL:+--model "$MODEL"})
extra=(${EXTRA:-})
run() { buildpulse eval run --agent claude "${model[@]}" "${extra[@]}" ${cases:+--cases "${cases[@]}"} "$@"; }

run                       # A: triage bundle + experience file
run --no-experience       # B: same, without failure-patterns.md
run --context raw         # C: raw log tail instead of the triage bundle

ls -1d eval/results/*-claude* | tail -3
echo "compare: buildpulse eval compare <A>/results.json <B>/results.json"
