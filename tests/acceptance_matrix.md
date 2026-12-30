# V2.0 acceptance matrix

## Multimodal
- [ ] Different views are classified and reconciled.
- [ ] Dimensions retain source traceability.
- [ ] Unknowns are null, not fabricated.
- [ ] Crossings and joints are distinguished.
- [ ] Conflicting dimensions are surfaced.
- [ ] Pixel measurements disclose calibration and uncertainty.

## Canonical model
- [ ] Schema validates.
- [ ] IDs stable through edits.
- [ ] Topology references resolve.
- [ ] Supports/connections have explicit DOF semantics.
- [ ] Every critical parameter has evidence status.

## APDL
- [ ] Deck is deterministic and modular.
- [ ] Release-specific features are verified.
- [ ] Expected entity counts checked.
- [ ] Preflight passes before solve.

## Runtime
- [ ] Actual release detected.
- [ ] Execution status truthful.
- [ ] Logs and results retained.
- [ ] Required outputs parse successfully.

## Engineering
- [ ] Equilibrium checked.
- [ ] Mesh/time-step sensitivity assessed where relevant.
- [ ] Analytical/benchmark comparison performed where possible.
- [ ] Validation claims match evidence level.

## Regression cases
R01 beam; R02 spatial truss; R03 cable static; R04 iced cable; R05 prestressed modal; R06 transient cable; R07 prescribed shedding update; R08 multi-span topology; R09 release smoke test; R10 lint 反例（MASS21 缺 KEYOPT(3)）; R11 打包结构; R12 三维折线（转角线路）。

自动可判：R00/R03/R04/R06/R08/R10/R11/R12；显式 SKIP：R01/R02（生成器只出索体系）、R09（需 MAPDL）。
