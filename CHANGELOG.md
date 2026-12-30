# 变更记录

版本号写在 `SKILL.md` 的 frontmatter（`metadata.version:`），打包时由 `scripts/build_package.py` 读出来，
所以版本只有一处来源，不要在别处再写一份。

## 2.2.1 — 2026-12-30

**修掉一个几何 bug（只影响有悬垂串的算例）**
- 原实现先按设计挂点拉抛物线，再把该支点的导线节点整体下移串长，结果串端出现折角、
  末段被拉长：两跨 235+300 m 算例自重偏大 **+1.6%**（15071 → 14831 N），弧长 827.4 → 814.1 m。
- 改为先算有效挂点 `y_eff = 挂点 − 串长` 再拉抛物线；串顶节点仍固定在设计挂点，串单元连接串顶与线夹。
  另把支点弧长表前移，`insulators[].support / .x / .s` 在建模前统一解析，重复/越界当场报错。
- 回归新增 **R13**：有串算例的弦长和与抛物线弧长理论值偏差必须 <0.5%（当前 0.07%，修前 1.6% 会判失败）。
- 影响面：无串算例逐字节不变；有串算例的自重、弧长、静力解都会变（这是修正，不是漂移），
  2.2.0 之前用有串算例得到的结果需要重跑。

## 2.2.0 — 2026-12-30

**空间（三维折线）几何**
- `gen_apdl.py` 支持 `geometry.bearings`（每档方位角 deg，自 +X 向 +Z 转）：节点水平坐标沿折线走弦
  `x=x₀+L·cosθ, z=z₀+L·sinθ`，竖向仍为 −Y，弧垂公式不变；每节点带弧长坐标 `s`。
  方位角全 0 时 `01_model.mac` 与 2.1.0 **逐字节相同**（已对拍验证）。
- 卸载带改为按弧长：`analysis.unload.s_from/s_to`（`x_from/x_to` 为等价旧名）。生成时把 s 区间换算成
  **连续单元编号区间** `UNL_E1~UNL_E2`，宏里用 `ESEL,R,ELEM,,…` 选取，取代原来对折线失效的
  `ESEL,R,CENT,X`；并写出 `UNL_N` 期望单元数，运行后与 `*GET,…COUNT` 对账（编号映射错位会立刻不符）。
- `insulators[].support` 按支点序号挂串（三维下推荐），`x`/`s` 仍兼容；`mid_id` 与 `cable_length`
  改用弧长/含 Z 的斜距。
- 三维时端部反力多输出一列 `RF_H_N`（端部反力投影到首档方位角），`params.mac` 给 `OUT_SUP_COS/SIN`。
- `model_check.py` 新增两项：**三维走向**（档向、相邻转角、端点平面位置、水平投影 vs 档距和；
  单档折返 >90° 判 BLOCK，>60° 转角告警）与**卸载带范围**（`s` 是否落在 `[0, ΣL]`、起止是否反）；
  同时修掉一个假通过：`insulators` 用 `support` 写法时，串位检查原先按缺省 `x=0` 误判 PASS。
- `spec2model.py` 节点 `xyz` 写真 Z，evidence 里带 `s`。
- 新算例 `assets/specs/three_span_turn_ice.json`（320+410+280 m、方位 0°/+28°/−15°、4 m 悬垂串、
  4.1 kg/m 覆冰、20 m 卸载带），preflight `PASS 21 项 / BLOCK 0`。
- 回归加 **R12**：z 真非零（192.5 m）、弧长守恒 1010.0/1010.0 m、支点落在折线上、卸载带为连续单元区间、
  二维算例仍严格平面。现为 `FAIL 0 / PASS 8 / SKIP 3`。
- 文档：`spec-schema.md` 补 `bearings`/`support`/`s_from` 三处定义与旧名等价关系；
  `vision-extraction.md` 补"平面图读转角/方位角"；`modeling-conventions.md` 红线加第 14 条
  （三维走向必须来自标注，不许默认 0）。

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
