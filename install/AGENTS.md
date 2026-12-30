# AGENTS.md（给 Codex CLI / Cursor / Cline / 通用 agent）

本仓库是一个 ANSYS APDL 建模技能。**动手前先读 `SKILL.md`**，它给的是流程与门的判据，
本文件只说明"在 agent 里怎么用"。

## 允许与禁止

- 允许：读 `references/`、跑 `scripts/`、按 `workflows/` 逐步走、写 `spec.json`、跑 ANSYS。
- 禁止：凭记忆写单元 KEYOPT 编号、实常数顺序、SMISC 项号。只许引用
  `references/element-reference-verified.md`；表里没有的写"查 Element Reference"。
- 禁止：为凑结果改 E、密度、初张力、判据阈值。修正只限结构性（补约束、改单元/截面、改求解设置、改映射）。
- 禁止：看图直接写 APDL。必须先出任务书（`assets/brief_template.md` + `scripts/brief_lint.py`）。

## 标准动作（按顺序，不许跳）

```bash
# 1 有图：先填任务书，再校验
cp assets/brief_template.md <case>_brief.md      # 填四张表 + 待确认
python3 scripts/brief_lint.py <case>_brief.md    # 不通过不许写规格

# 2 写规格 → 自检 → 生成 → 出规范模型
python3 scripts/model_check.py <case>/spec.json                  # BLOCK 必须 0
python3 scripts/gen_apdl.py <case>/spec.json -o <case>/run --strict --check
python3 scripts/spec2model.py <case>/spec.json -o <case>/run --validate

# 3 求解（先 dry-run 看命令）
python3 scripts/run_ansys.py <case>/run/run.mac --dry-run
python3 scripts/run_ansys.py <case>/run/run.mac -np 4 -m 8192

# 4 后处理与自检
python3 scripts/csv_selfcheck.py <case>/run/out_time.csv --time TIME_s --field UY_MID_m

# 改过脚本后
python3 tests/run_regression.py
```

## 输出的机器闸门

- `preflight_report.json`：`status` ∈ PASS / WARN / BLOCK，逐项 check id。BLOCK 不为 0 不许求解。
- `run_manifest.json`：状态机，**返回码 0 不等于 COMPLETED**；必须日志无 ERROR 且结果文件非空。
- `evidence_ledger.csv`：每个输入量的五态（EXPLICIT / DERIVED / INFERRED / ASSUMED / UNKNOWN）与出处。

## 交付话术

结论分三层写：数值事实（求解器输出了什么）/ 物理含义 / 待验证（受离散与算法影响）。
二次计算的指标不许写成"模型算出来的"。
