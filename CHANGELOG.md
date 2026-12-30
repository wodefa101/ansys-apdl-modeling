# 变更记录

版本号写在 `SKILL.md` 的 frontmatter（`metadata.version:`），打包时由 `scripts/build_package.py` 读出来，
所以版本只有一处来源，不要在别处再写一份。

## 2.1.0 — 2026-12-30

**打包与分发**
- 新增 `scripts/build_package.py`：确定性打包（文件排序、时间戳固定，同内容两次打包 sha256 相同），
  出 `dist/<name>-<version>.zip` 与 `dist/manifest.json`（逐文件 sha256 + 包 sha256 + 排除项）。
- 新增 `--verify <已安装目录>`：逐文件比对，报缺失/内容不同/清单外多出，用于确认"装进去的就是包里那个"。
- `SKILL.md` 加 `license:` 与 `metadata.version:`（frontmatter 只允许 name/description/license/metadata/allowed-tools，
  版本放 `metadata` 下才过得去校验器）；正文从 11.4 KB 压到约 6.8 KB，只留门、路由、红线摘要，
  长表移入 `references/`（客户端上下文按需加载，不再一开技能就吃满）。

**跨平台**
- `run_ansys.py`：去掉写死的 `ansys222`，改为自动探测（显式 `--exe` / `ANSYS_EXE` → PATH 里的
  `ansys###` → Windows `Program Files/ANSYS Inc/v*/…`、Linux `/ansys_inc`、`/usr/ansys_inc`、`/opt`），
  取版本号最大的一个；新增 `-p/--product` 透传产品许可标志。
- `run_manifest.json` 字段改为 `mapdl_exe` + `mapdl_version_token` + `command`（原来把可执行文件名塞进
  `mapdl_release`，语义不对）；找不到 MAPDL 时 `--dry-run` 仍出占位命令并标 `NOT_EXECUTED`，
  真跑则 `NOT_CONFIGURED` 并说明三条出路。

**一致性**
- 新增 `references/modeling-conventions.md` §0「红线 13 条」，原来散在 `SKILL.md` 的硬纪律收口到一处。
- `references/vision-extraction.md` 的状态口径从四态改为五态（`EXPLICIT`/`DERIVED`/`INFERRED`/
  `ASSUMED`/`UNKNOWN`，`GIVEN` 记为 `EXPLICIT` 别名），与生成器、台账、契约统一。

## 2.0.1 — 2026-12-30

- 按 Element Reference 18.2 原文核对单元事实，新增 `references/element-reference-verified.md`
  （LINK180 / MASS21 / SECCONTROL(LINK)），未核对项单列并禁止凭记忆填。
- **修正 MASS21 静默错误**：原生成 `ET,2,MASS21` + `R,1,m,m,m` 未写 `KEYOPT(3)`，默认 0 需要 6 个实常数，
  质量只落在 X 向。改为 `KEYOPT,2,3,2` + 单个 `MASS`；`apdl_lint.py` 增加"缺 KEYOPT(3)"与
  "实常数个数不符"两条 ERROR，回归加反例用例 R10。

## 2.0.0

- 并入 V2.0 契约：五态证据体系、`evidence_ledger.csv`、`schemas/model_spec.schema.json`、
  `runtime/preflight_contract.md`、`runtime/adapter_contract.md`、`tests/acceptance_matrix.md`。
- 新增 `spec2model.py`（L2 参数化规格 → L1 规范模型 `model.json`）、`model_check.py` 输出
  `preflight_report.json`、`run_ansys.py` 输出 `run_manifest.json`、`tests/run_regression.py`。

## 1.x

- 规格驱动生成器 `gen_apdl.py`、静态检查 `apdl_lint.py`、任务书检查 `brief_lint.py`、
  CSV 自检 `csv_selfcheck.py`；六道门工作流与 references 知识库；按 Command Reference R12 核对 7 处勘误。
