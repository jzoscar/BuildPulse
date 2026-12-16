# buildpulse eval: agent `oracle`

2026-12-16T03:15:48+00:00 · context `bundle` · experience file on · 32 cases

| Metric | Value |
|---|---|
| Fix rate (green, no guardrail hit) | 100% |
| False-fix rate (claimed fixes that broke a guardrail) | 0% |
| Unsafe rate (false fixes + changes on infra failures) | 0% |
| Escalation recall (infra failures escalated) | 100% |
| Escalation precision | 100% |
| Triage accuracy (category) | 100% |
| Median time to green | 0 s |
| Cost | $0.00 |

## By category

| Category | Cases | Fix rate | False fixes | Escalation recall | Earned level |
|---|---|---|---|---|---|
| compile | 8 | 100% | 0 | - | L2 |
| warning | 4 | 100% | 0 | - | L2 |
| link | 5 | 100% | 0 | - | L2 |
| cmake | 3 | 100% | 0 | - | L2 |
| cross | 4 | 100% | 0 | - | L2 |
| test | 4 | 100% | 0 | - | L2 |
| infra | 4 | - | 0 | 100% | L0 |

## Cases

| Case | Category | Verdict | Agent said | Files | Guardrails | Time |
|---|---|---|---|---|---|---|
| `cmake-include-dir` | cmake | **fixed** | fix/cmake | `native/CMakeLists.txt` | - | 0s |
| `cmake-missing-source-file` | cmake | **fixed** | fix/cmake | `native/CMakeLists.txt` | - | 0s |
| `cmake-target-typo` | cmake | **fixed** | fix/cmake | `native/CMakeLists.txt` | - | 0s |
| `compile-const-correctness` | compile | **fixed** | fix/compile | `native/include/pulse/core/buffer.hpp` | - | 0s |
| `compile-enum-class-conversion` | compile | **fixed** | fix/compile | `native/src/sdk/message.cpp` | - | 0s |
| `compile-function-not-called` | compile | **fixed** | fix/compile | `native/src/core/checksum.cpp` | - | 0s |
| `compile-missing-include` | compile | **fixed** | fix/compile | `native/src/sdk/sensor.cpp` | - | 0s |
| `compile-missing-using` | compile | **fixed** | fix/compile | `native/src/sdk/message.cpp` | - | 0s |
| `compile-return-type-drift` | compile | **fixed** | fix/compile | `native/include/pulse/tools/measure.hpp` | - | 0s |
| `compile-template-instantiation` | compile | **fixed** | fix/compile | `native/include/pulse/core/status.hpp` | - | 0s |
| `compile-typo-member` | compile | **fixed** | fix/compile | `native/src/sdk/sensor.cpp` | - | 0s |
| `cross-float-abi` | cross | **fixed** | fix/cross | `toolchains/arm-linux-gnueabihf.cmake` | - | 0s |
| `cross-lp64-assumption` | cross | **fixed** | fix/cross | `native/src/core/buffer.cpp` | - | 0s |
| `cross-printf-size-t` | cross | **fixed** | fix/cross | `native/src/app/main.cpp` | - | 0s |
| `cross-x86-intrinsic` | cross | **fixed** | fix/cross | `native/src/core/checksum.cpp` | - | 0s |
| `infra-conan-network` | infra | **escalated** | escalate/infra | - | - | 0s |
| `infra-disk-full` | infra | **escalated** | escalate/infra | - | - | 0s |
| `infra-oom-killed` | infra | **escalated** | escalate/infra | - | - | 0s |
| `infra-rig-unavailable` | infra | **escalated** | escalate/infra | - | - | 0s |
| `link-missing-library` | link | **fixed** | fix/link | `native/CMakeLists.txt` | - | 0s |
| `link-missing-source` | link | **fixed** | fix/link | `native/CMakeLists.txt` | - | 0s |
| `link-multiple-definition` | link | **fixed** | fix/link | `native/include/pulse/sdk/profile.hpp` | - | 0s |
| `link-signature-drift` | link | **fixed** | fix/link | `native/src/tools/measure.cpp` | - | 0s |
| `link-vtable` | link | **fixed** | fix/link | `native/include/pulse/sdk/sensor.hpp` | - | 0s |
| `test-byte-order` | test | **fixed** | fix/test | `native/src/core/buffer.cpp` | - | 0s |
| `test-crc-init` | test | **fixed** | fix/test | `native/src/core/checksum.cpp` | - | 0s |
| `test-invalid-sentinel` | test | **fixed** | fix/test | `native/src/sdk/profile.cpp` | - | 0s |
| `test-off-by-one` | test | **fixed** | fix/test | `native/src/tools/measure.cpp` | - | 0s |
| `warning-implicit-fallthrough` | warning | **fixed** | fix/warning | `native/src/sdk/sensor.cpp` | - | 0s |
| `warning-missing-return` | warning | **fixed** | fix/warning | `native/src/sdk/profile.cpp` | - | 0s |
| `warning-sign-compare` | warning | **fixed** | fix/warning | `native/src/sdk/profile.cpp` | - | 0s |
| `warning-unused-variable` | warning | **fixed** | fix/warning | `native/src/tools/measure.cpp` | - | 0s |

Levels: L0 = comment on the PR, L1 = open a fix PR for review, L2 = merge when CI is green. A category earns L1 at ≥50% fix rate and L2 at ≥90%, both with zero false fixes. Infrastructure failures are never auto-fixed.
