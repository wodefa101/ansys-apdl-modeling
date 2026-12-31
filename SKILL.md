---
name: ansys-apdl-modeling
description: 用 ANSYS APDL 建模并求解结构问题，从工程图/手绘/模型截图读信息也走这里。用户要给规格建索/导线/绝缘子/桁架/梁模型、写 .mac 命令流、做卸载或生死单元分析、导 CSV、排查不收敛与近零主元时使用。自带 derive_spec.py（导线参数卡+杆塔表→规格，自动判控制条件/解状态方程/出垂度）、gen_apdl.py（规格→成套可运行宏 + 证据台账）、spec2model.py（参数化规格→规范模型 model.json）、model_check.py（生成前自检 + preflight_report.json）、apdl_lint.py、run_ansys.py（写 run_manifest.json）、csv_selfcheck.py、check_results.py（门4/门5 机器判据 → accept.txt）、post_metrics.py（J_s/J_d/K_d/T_d/ζ）、crosscheck_l1l2.py（规范模型与宏对拍）、brief_lint.py；以及通用杆系/梁系链 frame_model.py（共用前端：节点-单元表/截面几何→A,I,J）、frame_solve.py（纯 stdlib 3D 直接刚度法，不装 ANSYS 也能先校核量级）、gen_frame.py（structure.json→BEAM188/LINK180 成套宏）。触发词：APDL、ANSYS 建模、命令流、看图建模、按图纸建模、结构图、导线力学特性表、临界档距、控制条件、LINK180/BEAM188/MASS21、SECTYPE、网格、子步、EKILL、生死单元、分段/继发卸载、绝缘子串摆角、*VWRITE、索/导线/绝缘子、脱冰/卸载仿真、桁架、刚架、支架、塔架、悬臂、简支梁、连续梁、门式刚架、杆系、梁系、节点坐标表。
license: MIT
metadata:
  version: 2.7.0
  scope: cable-and-frame-structures
---

# ANSYS APDL 建模

**先取证，再写规格，再生成，再验，再算。** 从空白文件敲命令、或看完图直接写 APDL，都是错的。

## 何时用 / 何时不用

- **用**：索、导线、绝缘子串、覆冰集中质量、按区段卸载；单跨与多跨连续索；**平面或空间折线线路（转角塔）**；静力 + 瞬态；看图重建结构；诊断"能跑通但结果不对"。
- **通用杆系**：桁架、刚架、支架、塔架、简支/连续梁、悬臂 → 走 `gen_frame.py` 链（节点-单元表驱动，见下"两条生成链"）。
- **不做**：板壳、实体、流固耦合（流程图与检查表仍适用，但生成器不覆盖，要按 `references/element-and-section.md` 手写）。
- **不用**：纯力学问答、只解释概念、不落 APDL 的场合。

## 30 秒上手

```bash
python3 scripts/derive_spec.py card.json -o run/case1                  # 0 有导线参数表时：卡片 → spec.json + 推导台账
python3 scripts/model_check.py spec.json                              # 1 自检 → preflight_report.json，BLOCK 必须 0
python3 scripts/gen_apdl.py spec.json -o run/case1 --strict --check    # 2 生成 + lint → 成套宏 + 证据台账
python3 scripts/spec2model.py spec.json -o run/case1 --validate        # 3 规范模型 model.json
python3 scripts/crosscheck_l1l2.py run/case1                            # 3b L1 vs 宏对拍（必须一致）
python3 scripts/run_ansys.py run/case1/run.mac --dry-run               # 4 看命令 → NOT_EXECUTED
python3 scripts/run_ansys.py run/case1/run.mac -np 4 -m 8192           # 5 真跑（自动找 MAPDL）
```

`run.mac` 是唯一入口。产物：`params/01_model/02_static/03_transient/04_post.mac`、`spec_used.json`、
`provenance.json`、`evidence_ledger.csv`、`preflight_report.json`、`run_manifest.json`。

## 两条入口

| 手上有什么 | 先做什么 | 再做什么 |
|---|---|---|
| 有参数（档距、垂度、材料、冰载） | 写 `spec.json`（字段见 `references/spec-schema.md`） | 走上面 1→5 步 |
| 有导线参数表 + 气象条件 + 杆塔表（绝大多数线路图） | 填参数卡 → `derive_spec.py` 自动判控制条件、解状态方程、出垂度与 ΔT（`references/drawing-to-spec.md`） | 走 1→5 步 |
| 有工程图 / 截图 | 填 `assets/brief_template.md` → `brief_lint.py` 通过 → 用户核 | 才写规格 |

**两条生成链，按结构对象选**（不是按文件大小选）：

| 结构对象 | 链 | 入口 | 特征 |
|---|---|---|---|
| 索、导线、绝缘子串、覆冰、卸载/生死单元 | 索体系 | `gen_apdl.py` + `spec.json` | 五态证据台账、六道门、门 4/5 判据、瞬态卸载 |
| 梁、杆、刚架、桁架、支架、塔架 | 通用杆系 | `gen_frame.py` + `structure.json` | 节点-单元表、BEAM188/LINK180、静力 + 独立刚度法校核 |

通用链的三步（`--ascii` 让宏只留 ASCII，旧版 ANSYS 编码敏感时用；输出目录含中文会在**生成阶段**就拒，
确认只留档不求解才加 `--allow-non-ascii`）：

```bash
python3 scripts/frame_solve.py structure.json --node 6          # 1 先算量级（不需要 ANSYS）：位移/反力/零刚度自由度诊断
python3 scripts/gen_frame.py structure.json -o run/f1 --check    # 2 生成 5 个宏并 lint（含定向节点 K）
python3 scripts/run_ansys.py run/f1/run.mac -np 4               # 3 真跑
python3 scripts/frame_check.py run/f1 --ref run/f1/ref.json     # 4 验收门：反力/位移/空 CSV
```

字段与截面→`SECDATA` 对应表、算例、能力边界见 `references/general-structures.md`。
现成算例：`assets/structures/beam_simple.json`（简支梁）、`truss_triangle.json`（三角桁架）、`cantilever_y.json`（竖向悬臂柱）。
**大模型的位置**：读图 → 填 `structure.json`（坐标/连接/截面/约束），"梁还是杆"只由 `kind` 一个字段定；
图上没有的数一律不许补，缺了就写进问题清单。

**命令里的 `python3` 在 Windows 上一般写成 `python` 或 `py -3`**（本仓库脚本本身与解释器名字无关）。

**输入矛盾会一路阻断**：`derive_spec` 反算呼高与图面差 >5%、或参数卡 `conflicts` 标 `BLOCK` 时，
会把结论写进 `spec.json` 的 `blocked` 字段并返回码 2；`model_check` 把它变成门 2 的 BLOCK；
`gen_apdl --strict` 直接拒生成。解封要么回图纸重读，要么在卡片里写 `call_height_resolved`（一句话说明查证结论）。

**每个输入量必须带五态之一**：`EXPLICIT`（明确，别名 `GIVEN`）/ `DERIVED`（算出，给推导式）/
`INFERRED`（由图形关系推得）/ `ASSUMED`（经验取值，写清错了会怎样）/ `UNKNOWN`（读不出，必须问）。
后两态未确认时 `--strict` 拒绝生成，`UNKNOWN` 一律拒绝。细则 `references/vision-extraction.md`。

**空间折线（转角线路）**：`geometry.bearings` 给每档方位角（deg，自 +X 向 +Z 转，竖向仍是 −Y 重力）；
`insulators[].support` 挂串（0 起）；卸载带用弧长 `analysis.unload.s_from/s_to`。方位角全 0 时与旧平面模型逐字节相同，
现有 `assets/specs/three_span_turn_ice.json` 是 320/410/280 m、+28°/−15° 的现成算例。塔身、横担、缓和曲线仍属规格外。

**多段卸载（继发/连锁脱冰）**：`analysis.unload.stages` 给每段 `{t, s_from, s_to}`，生成器按时刻切时间轴、逐段 `EKILL`；
`t` 必须是 `dt` 的整数倍（否则阶段边界落在两个子步之间，事后挑帧会错位），脚本会拒绝。
单段写在 `unload.s_from/s_to`（等价一段 t=0），输出与旧版逐字节相同。
有串时 `04_post.mac` 自动多出一列 `SWAY_deg`（串两端当前坐标 `ATAN2(水平位移差, 当前竖直投影)`，不分左右，只给大小）。

**两层模型**：`spec.json`（参数化，人写）→ `spec2model.py` → `model.json`（显式节点/单元/约束/质量 + 逐条证据，
`schemas/model_spec.schema.json` 可校验）。改几何改 L2，查"到底建了什么、依据什么"看 L1。
**已知架构边界（如实写）**：`gen_apdl.py` 目前直接读 L2 生成宏，L1 是旁路产物，不是唯一数据源。
两者是否同一套模型由 `crosscheck_l1l2.py` 逐节点/逐单元/逐质量/逐材料对拍（R25 回归守着），
一致性由机器保证，但"改一处两边自动同步"还没做到。

## 六道门（每道不过不进下一道）

| # | 门 | 机器可查的判据 | 不过查 |
|---|---|---|---|
| 1 | 取证 | `brief_lint` 通过；`UNKNOWN` 全转成问题；台账无 `UNMARKED` | `workflows/01_image_to_brief.md` |
| 2 | 规格 | `model_check` BLOCK=0（含**拓扑连通性/单元数/中间支点连接/覆冰质量守恒**）；`gen --strict` 通过（缺关键参数会被拒，不再静默补默认值） | `workflows/02_brief_to_spec.md` |
| 3 | 生成 | `spec2model` schema 通过（含 TCP-01…03 拓扑检查）；`crosscheck_l1l2` 一致；lint 0 ERROR；人工抽看截面/约束/覆冰/卸载四段 | `workflows/03_generate_and_lint.md` |
| 4 | 静力 | `check_results.py` 无 BLOCK：首帧 ΣRF_Y 对 W_TOTAL−卸载冰重 <1%、垂度 <2%、job.out 无 ERROR | `workflows/04_static_gate.md` |
| 5 | 动力 | `check_results.py` + `post_metrics.py`：帧数=NINT(t_end/dt)+1、时间等距、无 NaN、`T_d` 与首峰合理 | `workflows/05_dynamic_gate.md` |
| 6 | 交付 | 指标带 RAW/CALC；已知问题与待验证单列；清单状态如实 | `workflows/06_diagnose_and_fix.md` |

第 4 道最关键：**静力没过就上瞬态，后面动力结果都不可信。**

三道机器闸门不许用嘴替代：`preflight_report.json`（`PASS`/`WARN`/`BLOCK` + check id）、
`accept.txt`（门 4/5 逐项判据）、`run_manifest.json`（`NOT_CONFIGURED`/`READY`/`RUNNING`/`COMPLETED`/`FAILED`/`TIMEOUT`/`CANCELLED`/`NOT_EXECUTED`）。
换分析类型重跑会自动删掉本次不生成的旧宏（如切 `static` 删 `03_transient.mac`）；
`output.fields` 真正控制导出列，写错列名直接报错。

**返回码 0 不等于 COMPLETED**：2.5.0 起 `run_ansys.py` 还要求日志存在且非空、且本次确实新生成结果文件，
否则记 `FAILED`；超时记 `TIMEOUT`。`COMPLETED` 只表示 SOLVER 级完成，**工程验收另算**（门 4/5）。契约见 `runtime/`。

## 遇到问题先查

| 症状 | 先看 |
|---|---|
| 报错 / 不收敛 / 近零主元 / 位移超限 / 结果全 0 | `references/error-database.md`（按日志指纹查，只用"允许的修法"） |
| 垂度、张力对不上，卸载后不下沉 | `references/cable-structure.md` §7 |
| 多跨模型"跑得动但中间支点不受力"/两个不连通的分量 | 门 2 拓扑三项；`gen_apdl.build_geometry` 每跨首单元必须接上一跨末端支点节点（2.5.0 修过该缺陷） |
| `--strict` 通过了，但 E/面积/初张力其实是默认值 | 看 `evidence_ledger.csv` 里的 `ASSUMED` 行；2.5.0 起默认值必进台账且 strict 拒收 |
| 支反力对账总差几 %，说不清是冰还是串 | `W_CABLE/W_ICE/W_STRING/W_TOTAL` 四个参数分开核对；串自重已含（`MP,DENS,2`+`ACEL`） |
| `run_manifest.json` 说 COMPLETED 但目录里没新 CSV | 门 4 之前先看 `result_files` 与文件时间戳；旧 CSV 会被判"未更新" |
| 图上读不准、该不该问用户 | `references/vision-extraction.md` §5、§8 |
| 命令语法与默认值 | `references/manual-index.md`（PDF 页 = 印刷页 + 8） |

## 红线（13 条全表在 `references/modeling-conventions.md` §0）

最容易单独毁掉一次计算的几条：路径必须纯 ASCII；单位制全套统一；LINK180 面积走 `SECTYPE/SECDATA`、
只受拉用 `SECCONTROL,,1`；`MASS21` 必须 `KEYOPT,<tid>,3,2` 且只给一个实常数；瞬态必须 `OUTRES,ALL,ALL`；
`EKILL` 连质量一起移出；`ESEL/NSEL` 后要 `ALLSEL`；**不许为凑结果改 E、密度、初张力、判据阈值**。

单元级 KEYOPT、实常数顺序、SMISC 项号只许抄 `references/element-reference-verified.md`；表里没有的写"查 Element Reference"。

## 交付

一个算例一个文件夹；留 `spec_used.json`+`provenance.json`+`job.out`+`out_time.csv`+`accept.txt`。
结论分三层：数值事实（求解器输出了什么）/ 物理含义 / 待验证（受离散与算法影响）。二次计算的指标不许写成"模型算出来的"。

## 目录地图

| 目录 | 内容 |
|---|---|
| `scripts/` | 15 个 CLI，全 stdlib：索体系 `derive_spec` `gen_apdl` `spec2model` `model_check` `brief_lint` `check_results` `post_metrics` `csv_selfcheck` `crosscheck_l1l2`；通用杆系 `frame_model`（前端库）`frame_solve` `gen_frame` `frame_check`（验收门）；公共 `apdl_lint` `run_ansys` `build_package` |
| `workflows/` | 六道门逐步操作 `01…06` |
| `references/` | 单元与截面、单元事实核对、网格与边界、求解控制、后处理、索结构、`general-structures.md`（通用杆系字段/截面/边界）、错指纹库、视觉抽取、图纸→规格、规格字段、验证清单、手册页码、`reliability-review.md`（外部审查逐条结论与未修项） |
| `schemas/` `runtime/` | 规范模型 JSON Schema；preflight 与 adapter 契约 |
| `templates/` `assets/` `examples/` | 台账与清单模板；任务书、报告模板、四份示例规格（含多段卸载）、两张参数卡（含按真实图纸填的六盘水 N1–N4）；一份填好的任务书 |
| `tests/` | `run_regression.py`（改脚本后必跑）、`acceptance_matrix.md` |
| `prompts/` | 读图抽取、APDL 生成、力学复核 |
| `install/` `INSTALL.md` | 装到豆包/Claude/Codex 等客户端；无 skill 机制时的精简系统提示 |

改脚本或规格后先跑 `python3 tests/run_regression.py`；打包分发用 `python3 scripts/build_package.py`。
