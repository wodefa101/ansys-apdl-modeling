---
name: ansys-apdl-modeling
description: 用 ANSYS APDL 建模并求解结构问题，从工程图/手绘/模型截图读信息也走这里。用户要给规格建索/导线/绝缘子/桁架/梁模型、写 .mac 命令流、做卸载或生死单元分析、导 CSV、排查不收敛与近零主元时使用。自带 gen_apdl.py（规格→成套可运行宏）、model_check.py（生成前几何/单位/初张力自检）、apdl_lint.py、run_ansys.py、csv_selfcheck.py、brief_lint.py。触发词：APDL、ANSYS 建模、命令流、看图建模、结构图、LINK180/BEAM188/MASS21、SECTYPE、网格、子步、EKILL、生死单元、*VWRITE、索/导线/绝缘子、脱冰/卸载仿真。
---
# ANSYS APDL 建模

**先取证，再写规格，再生成，再验，再算。** 从空白文件敲命令、或看完图直接写 APDL，都是错的。

## 30 秒上手（有规格的情况）

```bash
python3 scripts/model_check.py spec.json                      # 1 查矛盾，FAIL 必须为 0
python3 scripts/gen_apdl.py spec.json -o run/case1 --strict --check   # 2 生成 + lint
python3 scripts/run_ansys.py run/case1/run.mac --dry-run      # 3 看命令
python3 scripts/run_ansys.py run/case1/run.mac -np 4 -m 8192  # 4 真跑
python3 scripts/csv_selfcheck.py run/case1/out_time.csv --time TIME_s --field UY_MID_m
```

产物：`params.mac` / `01_model.mac` / `02_static.mac` / `03_transient.mac` / `04_post.mac` / `run.mac` / `provenance.json`。

## 有图的情况：先做任务书

图 → `assets/brief_template.md` → `python3 scripts/brief_lint.py <case>_brief.md` → 用户核 → 才写 `spec.json`。

**每个量必须带状态**：`GIVEN`（图上明确）/ `DERIVED`（由 GIVEN 算出）/ `ASSUMED`（工程推断，须确认）/ `UNKNOWN`（读不出，必须问）。`UNKNOWN` 会被生成器直接拒绝。细则见 `references/vision-extraction.md`。

## 六道门（每道不过不进下一道）

| # | 门 | 过关判据 | 不过查这里 |
|---|---|---|---|
| 1 | 取证 | `brief_lint` 通过；`UNKNOWN` 全转成问题 | `workflows/01_image_to_brief.md` |
| 2 | 规格 | `model_check` FAIL=0；`gen --strict` 通过 | `workflows/02_brief_to_spec.md` |
| 3 | 生成 | lint 0 ERROR；四段人工抽看（截面/约束/覆冰/卸载） | `workflows/03_generate_and_lint.md` |
| 4 | 静力 | `ERR_W < 1%`；垂度差 <2%；位移量级合理 | `workflows/04_static_gate.md` |
| 5 | 动力 | t=0 = 静力终态；卸载质量守恒；CSV 行数=子步数 | `workflows/05_dynamic_gate.md` |
| 6 | 交付 | 指标带 RAW/CALC；已知问题与待验证单列 | `workflows/06_diagnose_and_fix.md` |

第 4 道最关键：**静力没过就上瞬态，后面所有动力结果都不可信。**

## 遇到问题先查这三处

| 症状 | 先看 |
|---|---|
| 报错 / 不收敛 / 近零主元 / 位移超限 / 结果全 0 | `references/error-database.md`（按日志指纹查，只许用"允许的修法"） |
| 垂度/张力对不上、卸载后不下沉 | `references/cable-structure.md` §7 错误对照 |
| 图上信息读不准 / 该不该问用户 | `references/vision-extraction.md` §5、§8 |

命令确切语法与默认值：`references/manual-index.md`（配 1928 页 Command Reference，PDF 页 = 印刷页 + 8）。

## 硬纪律

- **路径纯 ASCII 无空格**。中文路径在 2022R1 及更早版本静默失败。
- **单位制全套统一**：SI（m-kg-s-N-Pa）或 mm-t-s（密度 7.85e-9），密度与 `ACEL` 必须配套。
- **LINK180 的截面积用 `SECTYPE,LINK`+`SECDATA`+`SECNUM`**，不要 `R,AREA`；"只受拉"是 `SECCONTROL,,1`，不是 KEYOPT。两处写错都不报错、只错结果。
- **参数不用单字母**（`I/N/E/L/P/X`）；`*DO` 的增量必须是整数。
- **瞬态必须 `OUTRES,ALL,ALL`**：静力/瞬态默认只存最后子步。
- **`EKILL` 同时移出刚度、载荷、质量**：重量若用节点力施加须手动 `FDELE`；用 `MASS21` 须一并杀质量单元。
- **`ALLSEL` 成对出现**：`ESEL/NSEL` 后漏掉，`SOLVE` 只算子集。
- **"收敛"≠"对"**：报过 ERROR 却收敛的解，必须核支反力与刚体位移。
- **`/CLEAR` 会删掉全部参数**（含循环变量）；跨宏靠 `RESUME` 的 `.db` 恢复标量参数，数组不保证。
- **不许为凑结果改 E、密度、初张力、判据阈值**。修正只限结构性：补约束、改单元/截面、改求解设置、改映射。

## 交付

- 一个算例一个文件夹，`run.mac` 唯一入口；删掉 `out_time.csv` 后一条命令能重跑。
- 留 `spec_used.json` + `provenance.json` + `job.out` + `out_time.csv` + `accept.txt`（模板 `assets/report_template.md`）。
- 结论分三层写：数值事实（求解器输出了什么）/ 物理含义 / 待验证（受离散与算法影响）。二次计算的指标不许写成"模型算出来的"。

## 文件地图

| 文件 | 用途 |
|---|---|
| `scripts/gen_apdl.py` | 规格 → 成套宏；`--strict` 卡出处，`UNKNOWN` 一律拒绝 |
| `scripts/model_check.py` | 生成前自检：量级、网格、垂度比、H 与 ΔT 自洽、质量、串位 |
| `scripts/brief_lint.py` | 任务书完整性（六小节、无占位符、UNKNOWN 已转问题） |
| `scripts/apdl_lint.py` | 静态检查：路径、参数、`*DO`、浮点增量、A8 超宽、LINK180 面积、`/CLEAR` 在循环内 |
| `scripts/run_ansys.py` | 生成批处理命令、拒非 ASCII 目录、扫日志 |
| `scripts/csv_selfcheck.py` | CSV 结构自检 + 极值与时标 |
| `assets/brief_template.md` | 建模任务书模板（图 → 四张表 + 待确认） |
| `assets/specs/*.json` | 三份带出处的示例规格：单跨带冰、双跨带串、纯静力 |
| `assets/report_template.md` | 算例交付说明（RAW-CALC-FIT-THEORY-INPUT 标记） |
| `workflows/01…06` | 六道门的逐步操作 |
| `references/vision-extraction.md` | 图怎么读、能读什么、何时必须问 |
| `references/spec-schema.md` | 规格全字段 + 出处写法 + 内置约定 + 超范围怎么手改 |
| `references/error-database.md` | 症状 → 指纹 → 成因 → 先查 → 允许/禁止修法 |
| `references/modeling-conventions.md` | 单位制、命名、宏骨架、批处理、静默失败表 |
| `references/element-and-section.md` | 单元选型、截面实常数、初应力三条路线 |
| `references/mesh-bc-loads.md` | 节点生成 vs 网格划分、约束耦合、加载对账 |
| `references/solution-control.md` | 静力/瞬态设置、收敛排查、生死单元、求解器资源 |
| `references/postprocess-export.md` | POST1/POST26 取量、`*VWRITE` 导 CSV、符号口径 |
| `references/cable-structure.md` | 索—绝缘子体系：找形、多跨、卸载工况、指标定义 |
| `references/verification-checklist.md` | 交付前自检、网格/步长对照、误差三层表述 |
| `references/manual-index.md` | 命令页码 + 已核对的手册结论 |
| `references/ansys-command-reference-r12.pdf` | 命令手册本体（1928 页） |
