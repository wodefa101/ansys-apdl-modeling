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
R01 beam; R02 spatial truss; R03 cable static; R04 iced cable; R05 prestressed modal; R06 transient cable; R07 prescribed shedding update; R08 multi-span topology; R09 release smoke test; R10 lint 反例（MASS21 缺 KEYOPT(3)）; R11 打包结构; R12 三维折线（转角线路）; R13 有串弧长守卫; R14 图纸→规格（控制条件/H/垂度）; R15 多段卸载时刻表; R16 摆角输出 + *VWRITE 格式串守门; R17 动力指标口径; R18 门4/门5 质量对账;
R19 多跨拓扑连通性（含敏感性反例）; R20 悬垂串材料号 + 质量账; R21 默认值入台账 / strict 拒收;
R22 输入白名单（名称注入/目标拼错/未知字段）; R23 执行状态真实性; R24 CSV 自检（空数据/Inf）; R25 L1/L3 对拍。

自动可判：R00/R03/R04/R06/R08/R10–R25；显式 SKIP：R01/R02（生成器只出索体系）、R09（需 MAPDL）。
基线：`FAIL 0 / PASS 21 / SKIP 3`。

> 2.5.0 说明：R19–R25 是针对外部审查发现的真缺陷补的。R08/R12/R13 当初全 PASS，但漏建单元这件事
> 它们查不出来——所以"回归通过"只能证明被这些用例覆盖到的性质，不能外推成"模型正确"。
