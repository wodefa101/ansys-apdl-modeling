# ansys-apdl-modeling

> v2.7.0 · MIT · Agent Skills 规范（`SKILL.md` + 按需加载的 `references/` + 可执行 `scripts/`）
> 变更见 `CHANGELOG.md`；安装见 `INSTALL.md`；打包 `python3 scripts/build_package.py`

一个给 AI Agent 用的 ANSYS APDL 建模 Skill：**取证 → 规格 → 生成 → 静力 → 动力 → 交付**，六道门，每道门都有可执行的检查脚本。

两条生成链：**索体系**（导线、绝缘子串、覆冰集中质量、分段/继发卸载，含平面与空间折线线路）与**通用杆系**（梁、刚架、桁架、支架、塔架）。

重点不在"会写 APDL"，而在**不让猜测混进模型**：图上读到的、算出来的、由图形推得的、经验假设的、读不出的，五类信息分开管理并逐条落台账；读不出的字段会被生成器直接拒绝，而不是给个默认值硬上。

## 它解决什么

手写 APDL 命令流的常见事故是"能跑通、结果错"：截面积被静默取默认值、`EKILL` 后质量没减、`OUTRES` 默认只存最后一步、初张力与几何垂度不自洽、多跨垂度比违反连续索条件。这些都不报错。本 skill 把这些判据做成脚本，在生成前、求解后各卡一遍。

## 通用杆系（2.6.0 新增）

梁、杆、刚架、桁架用节点-单元表驱动，不必先判定“这算桁架还是刚架”，那是 `kind` 一个字段的事：

```bash
python3 scripts/frame_solve.py assets/structures/beam_simple.json --node 6      # 独立刚度法先算量级
python3 scripts/gen_frame.py assets/structures/beam_simple.json -o run/f1 --check
python3 scripts/run_ansys.py run/f1/run.mac -np 4
python3 scripts/frame_check.py run/f1 --ref run/f1/ref.json                      # 验收门
```

字段、截面与 `SECDATA` 的对应、算例与能力边界见 `references/general-structures.md`。
现成算例：`beam_simple.json`（简支梁）、`truss_triangle.json`（三角桁架）、`cantilever_y.json`（竖向悬臂柱）。

## 快速开始

需要 Python 3.8+（无第三方依赖）。Windows 上把命令里的 `python3` 换成 `python` 或 `py -3`。ANSYS 只在第 4、5 道门需要。

```bash
# 0 有导线参数表时：参数卡 → 规格 + 推导台账（控制条件/状态方程/垂度/等效降温）
python3 scripts/derive_spec.py assets/cards/liupanshui_n1n4.json -o run/n1n4

# 1 规格自检（不需要 ANSYS）
python3 scripts/model_check.py assets/specs/single_span_ice.json

# 2 生成成套宏 + 静态检查（--strict 要求每个数都标出处）
python3 scripts/gen_apdl.py assets/specs/single_span_ice.json -o run/case1 --strict --check

# 2b（可选）参数化规格 → 规范模型 model.json，按 JSON Schema 校验
python3 scripts/spec2model.py assets/specs/single_span_ice.json -o run/case1 --validate
# 2c L1（model.json）与 L3（生成的宏）逐节点/单元/质量/材料对拍，必须一致
python3 scripts/crosscheck_l1l2.py run/case1

# 3 跑（先 --dry-run 看命令）
python3 scripts/run_ansys.py run/case1/run.mac --dry-run
python3 scripts/run_ansys.py run/case1/run.mac -np 4 -m 8192

# 4 门 4/门 5 机器判据（首帧质量对账、帧数、垂度、NaN）→ accept.txt
python3 scripts/check_results.py run/case1

# 5 动力特征指标（J_s/J_d/K_d/T_d/ζ/H_min，逐项标 RAW/CALC/FIT）
python3 scripts/post_metrics.py run/case1/out_time.csv --alpha 0.05

# 4 结果自检
python3 scripts/csv_selfcheck.py run/case1/out_time.csv --time TIME_s --field UY_MID_m

# 改动脚本后：全链路回归（不需要 ANSYS）
python3 tests/run_regression.py

# 打包分发 + 安装后校验
python3 scripts/build_package.py
python3 scripts/build_package.py --verify ~/.claude/skills/ansys-apdl-modeling
```

生成物：`params.mac` / `01_model.mac` / `02_static.mac` / `03_transient.mac` / `04_post.mac` / `run.mac` /
`spec_used.json` / `provenance.json` / `evidence_ledger.csv` / `preflight_report.json` / `run_manifest.json`。
`run.mac` 是唯一入口，删掉结果文件后一条命令能重跑。

## 2.5.0 修了什么（可靠性）

外部审查提了 18 条，逐条核过：**15 条成立并已修，2 条不成立，1 条属架构改造未做**。
最严重的是多跨拓扑：2.2.0 起每个中间支点后的首个导线单元被漏建，导线被拆成两个连通分量，
而 R08/R12/R13 全 PASS（差 0.5 m 在容差内）。其余：串缺 `MAT,2`、`W_TOTAL` 漏串自重、
覆冰质量用名义 `dx` 且中间支点只给半份、默认值绕过 `--strict`、卸载 target 拼错变杀导线、
模型名可注入 `/EXIT`、假求解器仍标 `COMPLETED`、空 CSV 能过。
逐条结论与复现命令见 `references/reliability-review.md`；**仍未做**的也列在那里（生成器不吃 L1、
无真 MAPDL 端到端、R05/R07 未自动化）。

## 两条机器闸门

不是"我觉得检查过了"，是**有文件可查**：

| 闸门 | 谁写 | 内容 |
|---|---|---|
| `preflight_report.json` | `model_check.py` | `status` = `PASS` / `WARN` / `BLOCK`，逐项 check id、实体、说明（契约 `runtime/preflight_contract.md`） |
| `run_manifest.json` | `run_ansys.py` | 状态机 `NOT_CONFIGURED`/`READY`/`RUNNING`/`COMPLETED`/`FAILED`/`TIMEOUT`/`CANCELLED`/`NOT_EXECUTED`，含 deck 与 spec 的 sha256、结果文件清单（契约 `runtime/adapter_contract.md`）。**返回码 0 不等于 COMPLETED** |

## 两层模型

| 层 | 文件 | 作用 |
|---|---|---|
| L2 参数化 | `spec.json` | 人写：档距、垂度、材料、冰载等可追溯的量，几何由生成器算 |
| L1 规范 | `model.json` | `spec2model.py` 生成：显式节点表 / 单元连接表 / 约束 / 质量 + 每条证据，`schemas/model_spec.schema.json` 可校验 |

改几何改 L2；要查"到底建了哪些节点单元、每个量凭什么"看 L1。

## 有工程图的时候

不许看完图直接写 APDL。先填任务书：

```bash
cp assets/brief_template.md case1_brief.md   # 按 references/vision-extraction.md 填四张表
python3 scripts/brief_lint.py case1_brief.md # 不通过不许写规格
```

每个量带五态之一：

| 状态 | 含义 | 生成器行为 |
|---|---|---|
| `EXPLICIT` | 图上明确标注（`GIVEN` 为别名） | 直接用 |
| `DERIVED` | 由 EXPLICIT 按公式算出 | 直接用，记台账 |
| `INFERRED` | 由图形关系推得（如两端铰符号 → 铰接） | 未 `confirmed` 则告警，`--strict` 拒绝 |
| `ASSUMED` | 工程经验取值，须写 `impact_if_wrong` | 同上 |
| `UNKNOWN` | 读不出 | 报错退出，转成问题问人 |

台账落 `evidence_ledger.csv`，每行能追到"图哪一块 / 哪条规范 / 哪个公式"。

## 六道门

| # | 门 | 过关判据 |
|---|---|---|
| 1 | 取证 | `brief_lint` 通过，`UNKNOWN` 全转成问题 |
| 2 | 规格 | `model_check` BLOCK=0，`gen --strict` 通过 |
| 3 | 生成 | `spec2model` schema 通过，lint 0 ERROR，人工抽看截面/约束/覆冰/卸载四段 |
| 4 | 静力 | 竖向支反力对账 `ERR_W < 1%`，垂度差 <2% |
| 5 | 动力 | t=0 = 静力终态，卸载质量守恒，CSV 行数=子步数 |
| 6 | 交付 | 指标带 RAW/CALC 标记，已知问题与待验证单列 |

## 目录

```
SKILL.md            指挥层：六道门 ↔ Stage A–K、症状路由、硬纪律
scripts/            gen_apdl / spec2model / model_check / brief_lint / apdl_lint / run_ansys / csv_selfcheck
schemas/            model_spec.schema.json（L1 规范模型 JSON Schema）
runtime/            preflight_contract.md、adapter_contract.md（两道机器闸门的契约）
templates/          evidence_ledger.csv、run_manifest.json（台账与运行清单字段）
tests/              acceptance_matrix.md（R01–R25 用例清单）、run_regression.py（可执行回归）
prompts/            读图抽取 / APDL 生成 / 力学复核 三个提示词
references/         单元与截面、网格与边界、求解控制、后处理导出、索结构、错指纹库、力学理想化、拓扑几何、版本兼容、验证确认、命令页码
workflows/          01 图→任务书 … 06 诊断与修正
assets/             任务书模板、交付报告模板、三份示例规格
examples/           一份填完的任务书示例
```

## 适用范围（说清楚边界）

- **支持**：索/导线/绝缘子串/覆冰集中质量/按区段卸载，单跨与多跨连续索，静力 + 瞬态。
- **未验证**：生成物从未在真实 MAPDL 上端到端跑过（R09 一直 SKIP）。本仓库的"通过"只表示代码实现与机器判据通过，不等于 ANSYS 求解验证通过。
- **未支持**：桁架/刚架/板壳/实体的自动建模（图上读不出厚度、配筋、截面尺寸，硬做等于编参数）；斜拉、横担、塔身需手改生成的宏。
- **识图不是自动识别**：本 skill 做的是"分状态读图 + 逼人确认"，不是训练检测器做图元自动抽取。
- 语法面向 2021R1 及以后（含 2022R1、2024R2）；`run_ansys.py` 自动探测本机 `ansys###`，
  也可 `--exe` 指定。**未在任何真机上端到端跑过**（见"已知待办"）。

## 关于命令手册

`references/manual-index.md` 里有命令页码索引，配 ANSYS Command Reference（Release 12.0，1928 页，PDF 页 = 印刷页 + 8）。**手册版权归 Ansys，不随本仓库分发**；需要时把 PDF 放到 `references/ansys-command-reference-r12.pdf`（已在 `.gitignore` 中）。没有 PDF 也能用，只是查原文时要自己开手册。

## 已知待办

- 单元级事实：LINK180、MASS21、SECCONTROL(LINK) 已逐条抄 Element Reference 18.2 原文并落成 `references/element-reference-verified.md`（带 URL 与核对日期）；BEAM188、COMBIN14、SHELL181、SOLID185 及 LINK180 以外的 SMISC 项号仍未核对，文档里标注"查 Element Reference"。2022R1 与 18.2 的差异未逐条复核。
- 错误指纹库中标注 `COMMUNITY` 的条目需逐条复现后才可当结论。
- 示例规格未在真 ANSYS 上端到端跑过（只过了 lint、规格自检与 schema 校验）。
- 生成器模板内置抛物线找形与"耐张端三向固定 / 中间支点有串只固定串顶"约定，与别的工程习惯不同的要手改。

## 安装到别的模型

装到 Claude Code、claude.ai、Claude API，或没有 skill 机制的 ChatGPT / Codex CLI / Cursor，
步骤、zip 打包方式、验证与常见坑都写在 `INSTALL.md`；无 skill 机制时用
`install/system-prompt-compact.md` 当系统提示、`install/AGENTS.md` 当仓库入口。

## License

MIT，见 `LICENSE`。命令手册与技术文档的版权归 Ansys 及各原作者，不在本许可范围内。
