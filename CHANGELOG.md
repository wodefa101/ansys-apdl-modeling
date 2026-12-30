## 2.4.0 — 2026-12-30

**新增 `scripts/check_results.py`：门 4 / 门 5 的机器判据**
- 之前两道门只能人看 `job.out` 里的 `*STATUS`，看完在报告里写"通过了"。现在读算例目录出 `accept.txt` + `accept.json`：
  帧数=`NINT(t_end/dt)+1`、时间等距、无 NaN、表头字段 ≤8 字符且不重复、
  首帧 `ΣRF_Y` 对 `W_TOTAL−卸载冰重` <1%、跨中 UY 对规格垂度 <2%、末段 `ΣRF_Y` 对理论卸载质量 <2%。
- **关键口径**：首帧已经是卸载后（t=0 处 `EKILL`），所以期望值必须扣掉卸载冰重；写错这一条会把好算例判成 BLOCK。
- 有 `job.out` 才复核 `ERR_W` 与 ERROR 计数；没有就降级为 WARN，不假装看过日志。
- 静力算例（无 `out_time.csv`）不算缺件，门 4 按 `job.out` 的 `ERR_W` 判。

**`04_post.mac` 增 `RF_SY_N` 列**（约束点竖向反力和），门 4/门 5 的质量对账都靠它逐帧可查。

**新增 `scripts/post_metrics.py`：脱冰动力特征指标**
- `J_s=u_post−u_pre`、`J_d=u_max−u_post`、`K_d=J_d/J_s`、`T_d`（过平衡点同向穿越间隔中位数）、
  `ζ=α/√(α²+(4π/T_d)²)`（不用 `αT/4π` 近似）、`H_min` 分"全过程/卸载后半程"两个口径、`t_p1`/`t_p2`。
- 每个字段标 `RAW`/`CALC`/`FIT`，出 `*_metrics.json` 与 `*_metrics.md`；观察窗不足 2 个周期会明确提示。
- 平衡位置取末段均值，窗口比例可变（`--eq-window`），窗口内标准差一并报出，便于判断是否已稳。

**回归**
- R17：合成时程（已知 `T_d=2.4 s`、`S=0.3`）必须复现 `J_s=2.005/2.000`、`K_d=0.698/0.698`、
  `T_d=2.404/2.400`、`ζ=0.00956/0.00955`。
- R18：一致数据判 PASS；把 ΣRF_Y 改成"只扣一半冰重"必须判 BLOCK（且退出码 1）。
- 基线 `FAIL 0 / PASS 14 / SKIP 3`。

## 2.3.0 — 2026-12-30

**新增 `scripts/derive_spec.py`：从导线参数卡推规格（图纸建模的真正缺口）**
- 之前从"导线参数表 + 气象条件 + 杆塔明细表"到 `spec.json` 全靠手推：定控制工况、解状态方程、出张力、
  出各档垂度、换等效降温。每步都可能抄错，抄错在 ANSYS 里不报错。现在这条链是程序。
- 输入 `card.json`（`references/drawing-to-spec.md`，实例 `assets/cards/liupanshui_n1n4.json`）：
  导线 A/d/m/E/α/Tp/n + 全部气象工况 + 档距 + 每基塔地面高程与呼高 + 串长 + 分析参数。
- 控制条件用**穷举 + 状态方程**判（设某工况达许用应力，解其余工况应力，全都 ≤ 许用者才控制），
  等价于临界档距法但不用先给工况排序；`σ_max=Tp/(nA)`，`H=σA`，`f=wL²/(8Hcosβ)`，`ΔT=H/(EAα)`。
- 输出 `spec.json`（每个派生量带 `DERIVED` 与算式）+ `derivation.md`（单位荷载表、控制条件判定表、各档几何、派生量、对账）。
- 图纸对账：代表档距（1%）、垂直档距（8%，并反算"该多高才对"作诊断）、百米弧垂 vs 架线表（8%，超差多半是初伸长口径）。
- `--with-creep 20`：按架线表口径把初伸长折成额外降温写进规格（默认不加，动力分析用满应力几何）。

**新增多段卸载（继发/连锁脱冰）**
- `analysis.unload.stages: [{t, s_from, s_to}]`：按时刻切时间轴、逐段 `EKILL`，`*DO` 块按段编号（`IS1/IS2/…`）。
- 校验并拒绝：`t` 非 `dt` 整数倍（阶段边界落不到输出时间轴）、不严格递增、`t ≥ t_end`、区间越界。
  单段写法（`s_from/s_to`）输出与 2.2.1 **逐字节相同**（已用 diff 对拍）。
- `model_check` 增"多段卸载"与"卸载阶段区间"：时刻合法性 + 区间互相重叠（重复 EKILL 会少算冰质量）。

**新增绝缘子串摆角输出**
- 有串时 `04_post.mac` 自动多一列 `SWAY_deg`：`ATAN2(串两端水平位移差, 串当前竖直投影)`，
  用当前坐标而不是 `arctan(UX/L)`（后者假设串端只平动）；只给大小，不分左右。
- 相应 `params.mac` 增 `OUT_ST_TOP/OUT_ST_END/OUT_ST_LEN`。

**`apdl_lint` 增 `*VWRITE` 格式串字段数校验**
- 字段数与格式串里的 `,',',` 个数必须一致（差一个就整列串位，ANSYS 不报错）。
  本次就是先写出 `(A8','A8)` 这种错格式才补的规则。

**示例与回归**
- 新增 `assets/cards/liupanshui_n1n4.json`（六盘水 Q07551S 图纸 N1–N4，含呼高来源与对账基准）、
  `assets/specs/multistage_release.json`（三段卸载 + 转角）。
- 新增 `references/drawing-to-spec.md`。
- 回归新增 R14（图纸→规格：H=85.78 kN、ΔT=120.84 K、f=4.809/21.703/7.249 m 与手算一致，且过严格闸门）、
  R15（三段分块 + 非 dt 整数倍被拒）、R16（摆角列 + 漏分隔符被 lint 拦住）。基线 `FAIL 0 / PASS 12 / SKIP 3`。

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
