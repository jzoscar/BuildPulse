"""`buildpulse eval`: a seeded-breakage benchmark for build auto-fix agents.

Each case breaks a known-good tree in one realistic way (a compile, link, CMake, warning,
cross-compile or test failure) or replays a recorded infrastructure failure that must be
escalated, not "fixed". An agent gets the failing build's log and the broken tree; the harness
then rebuilds every affected preset, runs the unit tests plus hidden tests the agent never saw,
and checks the agent's diff against guardrails (no edited tests, no weakened warnings, ...).

The scores answer "is the auto-fix flow any good?" with numbers: fix rate, false-fix rate,
escalation accuracy, triage accuracy, time to green and cost, per category and per autonomy level.
"""
