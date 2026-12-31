## 2.7.0 — 2026-12-31

第三次自审（我自己提的三条"会静默算错"的项）全部落地，通用链从现在起有定向节点、单位闸门和验收门。

**1. 三维梁的截面方位（缺第三节点 K）**
`gen_frame.py` 原来只写 `E,i,j`。手册（PDF 429）`E, I, J, K, …` 的 K 是第三节点；BEAM188 的 K 决定截面方位——
不写就交给默认规则：杆件接近全局 Z 会退化，斜杆可能绕错轴受弯且不报错。现在：
- 每根 `beam` 自动生成一个定向节点（沿 `frame_solve` 用的 ey、距中点 0.1L），写 `E,i,j,k`；`members[].k` 可显式指定；
- `structures/frame3d.json`（柱沿 +Z → 悬臂 +X）作为专用算例；**R35** 守着"每根 beam 都有 K、K 在 ey 一侧且 =0.1L、求解收敛"。
- 仍未验证的部分写进冒烟表：K 的语义是否与 ANSYS 一致，只能在真 MAPDL 上对（第 4 例，期望 5.89 mm，差 >5% 就说明方位约定不同）。

**2. 单位制（mm 当 m 会静默差 1000 倍）**
`units` 字段以前没人读。现在 `frame_model.apply_units()` 真换算：`length: m|mm`、`force: N|kN`、
`stress: Pa|MPa|GPa`，密度按 `length³` 换算（kg/mm³→kg/m³ 是 ÷1e-9），并打印换算清单。
新增 `check_scale()` 量级自检：跨度 >2000 m、截面 >10 m² 或 <0.1 mm²、E 不在 1 MPa~10 TPa、
整体跨度/截面高 <10（Timoshenko 剪切不可忽略）都会告警。**R37** 用 mm/N/MPa 写的简支梁与 SI 版比位移（差 <1e-9）、
宏观质量保持 3768 kg；**R38** 守"坐标按 mm 写但没声明 units 会被提示"。
开发中又抓到一个真 bug：线荷载的换算被写在 `if ff != 1.0` 里，所以"只换长度不换力"时（N/mm→N/m）
w 不换算、位移差 1000 倍——R37 就是为它写的。

**3. 通用链验收门（对齐索链的门 4）**
- `02_static.mac` 改为硬判据：`ΣFY` 与 `FY_EXPECT = 自重 − Σ外载FY` 差 >1% 直接 `*MSG,ERROR`，
  不再只是 `*STATUS` 打印（`FY_APPLIED`/`FY_EXPECT` 进 `params.mac`）。
- `04_post.mac` 的 `out_nodes.csv` 补 `TIME_s` 列（静态恒 0），现在也能过 `csv_selfcheck`。
- 新增 `scripts/frame_check.py`：C1 数据完整（行数=结构节点数、无 NaN/Inf）、C2 竖向反力对账 <1%、
  C3 最大合位移与 `frame_solve` 差 <3%（无 `--ref` 时退化为量级检查），输出 `accept.json`/`accept.txt`。
  **R36** 守正例通过 + 反力×0.7、位移×1.05、只有表头三种反例必须 BLOCK。

基线：`FAIL 0 / PASS 34 / SKIP 1`。

**仍未做**：真 MAPDL 端到端（R09 SKIP）；L1/L3 双源；`frame_solve` 无剪切变形与几何非线性；
通用链仍只静力（无模态/屈曲/时程、无 `OUTRES`）。

## 2.6.1 — 2026-12-31

第二轮外部审查（真跑 + 读源码）的处置。审查确认的"ANSYS 实际验证层为空、Windows 回归崩、
输入矛盾不阻断"三类问题全部按建议顺序处理，第 1 类（真 MAPDL）只能由有 ANSYS 的机器完成，
其余都改完并有回归守着。

**Windows 三件套（审查第 2 条）**
- `run_ansys.py` 只接 `TimeoutExpired`、不接 `OSError`：给错 exe 时 Python 直接打栈退出，
  一份 `run_manifest.json` 都不写——看起来像"跑过了"。现在捕获 `OSError`，记 `FAILED` 并把
  `WinError/errno`、exe 路径、常见原因写进清单。Linux 的 `Exec format error` 与 Windows 的
  `WinError 193` 是同一条分支，回归 **R30** 用一个垃圾二进制复现并守住。
- 回归 **R23** 的假求解器是 `#!/bin/sh` 脚本，Windows 上无法执行 → 整个回归崩掉，官方基线在 Windows
  永远拿不到。现在非 POSIX 平台显式 SKIP（判定路径由 R30 覆盖）。
- 所有 JSON/文本读取改 `utf-8-sig`（记事本另存 UTF-8 带 BOM 不再 traceback，回归 **R31**），
  JSON 语法错误给"第几行第几列 + 常见原因"，不再抛 Python 栈。

**输入矛盾提级（审查第 3 条）**
- `derive_spec` 反算呼高与图面差 >5%（`assets/cards/liupanshui_n1n4.json` 实测 N2 −8.60%、N3 −6.47%）
  由 `INFO` 提为 `BLOCK`；参数卡 `conflicts` 里 `severity: BLOCK` 的条目同样计入。
  结论写进 `spec.json` 的 `blocked` 字段，**返回码 2**。
- `model_check` 读 `blocked` → 门 2 出 `BLOCK`（退出码 1）；`gen_apdl --strict` 见 `blocked` 直接拒生成。
  三处联动，回归 **R33** 守着（derive rc=2 → 门2 rc=1 → gen rc=1、不落盘）。
- 解封路径是有意设计的：卡片里写 `call_height_resolved`（一句话说明查证结论）才降级为 WARN。
  只把 `call_height_confirmed` 置 true 不算——那个旗子只表示"我用了这个值"，不表示"我查过它为什么对不上"。
- 生成阶段的 ASCII 目录门禁（审查第 5 条顺带）：`gen_apdl`/`gen_frame`/`derive_spec` 输出目录含非 ASCII
  直接拒（`--allow-non-ascii` 可显式放行），不再等到 `run_ansys` 才拦。回归 **R32**。

**中等缺陷**
- `--validate` 在没装 `jsonschema` 时只打一行提示就 rc=0，门 3 却写"schema 通过"：现在退回内置
  `mini_validate`（必填键/类型/枚举/节点引用），**明确打印"未用 jsonschema"**并把 `_validated_by`
  写进 `model.json`；负例（单元引用不存在的节点）会被抓。回归 **R34**。
- 新增 `--ascii`（`gen_apdl`/`gen_frame`）：丢弃宏里的中文注释、数据行一字不动，
  一键消掉 lint 的编码 WARN（实测 6 个宏非 ASCII 行数为 0，lint 由 1 WARN 变 0 WARN 0 ERROR）。
- 文档补 Windows 写法：`python3` → `python` / `py -3`。

**没做（如实）**
- **真 MAPDL 端到端仍为空**（R09 SKIP）：本机无 ANSYS。`references/general-structures.md` 新增
  "真 MAPDL 冒烟"一节，给出三个算例的期望值与判据，装好 ANSYS 后照抄即可补上这一层。
- L1/L3 双源（`gen_apdl` 直接读 spec、`model.json` 是旁路）未改，仍是 `crosscheck_l1l2` 事后对拍。
- `apdl_lint`/`brief_lint` 仍只是文本规则；`frame_solve` 仍不含剪切变形与几何非线性。

基线：`FAIL 0 / PASS 30 / SKIP 1`。

## 2.6.0 — 2026-12-31

从"索体系专项"扩成**两条生成链**：索/导线/卸载仍走 `gen_apdl.py`（未改动），梁/杆/刚架/桁架走新的
`structure.json` + `gen_frame.py`。目的不是把所有结构硬塞进一个生成器，而是让"从图上读出来的东西"
有一个能直接落地的公共形式：**节点坐标 + 连接关系 + 截面 + 约束 + 荷载**。

- **`frame_model.py`（新）**：通用链共用前端。`sec_props()` 把 `rect/ctube/csolid/asec/link`
  换算成 `A/Iy/Iz/J` 并同时产出 `SECDATA` 值串；`elem_axes()` 定局部坐标系（ex = i→j，ey 取全局 Y 投影，
  竖杆退化为全局 X）；`consistent_loads()` 把沿全局轴的杆件均布荷载折成一致节点荷载（含 ±wL²/12 端弯矩，
  不是简单对半分）。截面到 `SECDATA` 的顺序逐条抄 R12 手册（RECT/CTUBE/CSOLID/ASEC 见 PDF 1481–1484，
  `SECTYPE` 见 PDF 1515），APDL 与独立求解器共用这一个函数，不存在"宏里一套、验算另一套"。
- **`frame_solve.py`（新）**：纯 stdlib 的 3D 直接刚度法（Euler-Bernoulli 梁 + 轴向杆，truss 的转动自由度用
  1e-6·EA/L 正则化）。不装 ANSYS 就能先看位移/反力量级，并直接报"哪个节点的哪个自由度没有刚度"——
  平面模型漏 `UZ` 这类机构事故，比 ANSYS 的近零主元好读得多。
- **`gen_frame.py`（新）**：`structure.json` → `params/01_model/02_static/04_post/run.mac`。
  `kind: beam` 出 BEAM188 + `SECTYPE,<n>,BEAM,<subtype>`；`kind: truss` 出 LINK180 + `SECTYPE,<n>,LINK`。
  逐单元显式给 `TYPE/SECNUM/MAT`，不靠活动属性继承；静力宏自带 ΣRF_Y 对 `W_TOTAL`（ΣρAL·g）的差率出参。
- **三族解析解校核（新增回归 R27/R28/R29）**：简支梁 0.7533 mm vs `5qL⁴/(384EI)`=0.7533 mm；
  三角桁架顶点 UY 0.2903 mm vs `P·Σ(n²L)/(EA)`=0.2903 mm；竖向悬臂柱 40.661 mm vs `PL³/(3EI)`=40.661 mm
  （第三条专门验证"杆件不沿全局 X"的坐标变换分支）。无约束模型两条链都必拒。基线 `FAIL 0 / PASS 25 / SKIP 1`。
- 新文档 `references/general-structures.md`：字段表、截面↔`SECDATA` 对照、算例、大模型分工、**能力边界**。
- `SKILL.md` 新增"两条生成链"路由表与通用链三步；`何时用` 里原来的"桁架/刚架只用一半"改为"走通用链"；
  版本 2.6.0，`scope` 改为 `cable-and-frame-structures`。
- 开发中抓到并修掉两个真 bug：① 刚度矩阵组装一度写成 `Tᵀ·(T·kl)`，因 T 正交而退化成 `kl`，等于完全没转坐标系
  （只用轴对齐算例测不出来，R29 的竖杆算例就是为它加的）；② 简支梁示例误把节点 1 的 `ROTZ` 也约束了，
  变成一端固结，挠度算出 0.3124 mm 而非 0.753 mm。

**未做（如实记录）**：通用链只有静力，无模态/屈曲/时程；荷载只有节点集中力、沿全局轴的杆件均布荷载、自重；
`structure.json` 还没有五态证据台账（这是它与 `spec.json` 的主要差距，证据目前靠任务书）；
BEAM188 的 KEYOPT 全用默认值、未逐条核 Element Reference；`frame_solve` 不含剪切变形与几何非线性，
深梁以 ANSYS 结果为准；通用链仍未在真 MAPDL 上端到端跑过。

## 2.5.1 — 2026-12-31

把 2.5.0 里"仍未修"的两个低危项补上，其余未修项不变。

- **换分析类型时的旧宏清理**：切到 `static` 重跑后，上一轮的 `03_transient.mac` 会留在目录里，
  `run.mac` 虽然不引用它，人却容易拿错文件、或误以为这次也做了卸载。现在生成器维护一份受管文件名单，
  本次不生成的直接删除（只碰 `params/01/02/03/04/run` 六个文件，目录里其它文件一律不动），并打印删了什么。
- **`output.fields` 真正生效**：以前 spec 里写了也不起作用，`04_post.mac` 永远导出固定几列。
  现在按点名筛列，`TIME_s` 必留；列名写错直接报错（不再静默忽略）；`*VWRITE` 格式串随列数同步生成。
  去掉 `UY_MID_m`/`RF_SY_N` 会 WARN——门 4/门 5 的垂度与质量对账就没数据了。
- 示例 `single_span_ice.json` 的 `output.fields` 原来写的是 `["UY"]`（不存在的列名，旧版被静默忽略），
  改为 `UY_MID_m/RF_X1_N/RF_SY_N`。这条正好说明旧行为有多安静。
- 回归新增 **R26**：切 static 必须删掉 `03_transient.mac`；`output.fields` 只给两列时 `*VWRITE` 必须正好三列
  （含 TIME_s）、格式串三个 `A8`；未知列名必须报错。
- 基线 `FAIL 0 / PASS 22 / SKIP 3`。

## 2.5.0 — 2026-12-31

**主题：建模可靠性修复版（对照外部审查报告，逐条核过再改）**

修的是"程序能生成、但生成的不是你要的那个有限元模型"这一层问题。逐条结论见
`references/reliability-review.md`（18 条，含 2 条判为不成立）。

**P0 多跨拓扑（最严重，2.2.0 起一直存在）**
- `build_geometry()` 第二跨起 `own = nodes[first_new:]` 不含上一跨末端的公共支点节点，
  **每个中间支点后的首个导线单元被漏建**：235+300 m 算例实得 1069 个单元（应 1070）、
  导线被拆成两个连通分量 [471, 600]、中间支点导线单元数=1（应 2）。
  回归 R08/R12/R13 都看不出——它们查的是节点数、弧长、垂度，差 0.5 m 全在容差内。
- 修法：`own = [nodes[first_new-1]] + nodes[first_new:]`。三跨/三维/多段三个算例均恢复为 1 个连通分量。

**P0 悬垂串材料号 + 质量账**
- 串单元只写 `SECNUM,2` 不写 `MAT,2`，串沿用材料 1（导线 E/ρ/α 全错）。现在串前 `MAT,2`、串后 `MAT,1`。
- 补 `MP,ALPX,2`（原来材料 2 的 ALPX 为 0，串不随温度收缩）。
- `W_TOTAL` 原来只含导线+冰，而串按 `MP,DENS,2`+`ACEL` 有自重 —— 支反力对账系统性偏差。
  现在 `W_TOTAL = W_CABLE + W_ICE + W_STRING`，四项各自出参。
- 新增 `insulators[].mass_kg`：给整串质量就反算等效密度，串重可核算；不给按 7850 记账为 ASSUMED。

**P1 覆冰质量分配**
- 原来 `m_ice·dx·(支点 0.5 / 其余 1.0)`：用名义 `dx`（`NINT(L/dx)` 后实长不等）、中间公共支点只给半份。
- 改为 `node_control_mass()`：`L_i = Σ(相邻单元实长/2)`，`Σm = μ·L_cable` 严格守恒（1e-6 相对）。
  该函数由 `gen_apdl` / `spec2model` / `model_check` **共用**，杜绝三处各写一套。
- `W_ICE` 同步改为按导线弧长 `L_cable` 计（原来按档距之和）。

**P0 证据机制：默认值不再绕过 `--strict`**
- 原来 `flatten()` 之后 `setdefault` 补默认值，**不进台账**：删光 material 与 initial_tension
  后 `--strict` 仍成功，用的却是 E=7e10、面积 6e-4、dT=25 K。
- 现在所有默认值经 `_dflt()` 写 `ASSUMED` 台账：关键项（E/ρ/α/area/sag/dT/冰/瞬态阻尼/分析类型）
  在 strict 下拒收；非受力项（dx/nu/输出间隔/名称/挂点高程/直线段方位）记账放行。
- `initial_tension.dT` 缺省统一为 0（原来 gen=25 K、model_check=0，两处不一致）。

**P0 输入校验与注入**
- `analysis.unload.target` 白名单 `{ice,cable}`：原来拼错会静默变成 `CMSEL,S,E_CABLE`（杀导线）。
- `analysis.unload` 未知字段报错：原来写 `x_from/x_to`（旧名）之外的自造键会被忽略并退化成整跨卸载。
  旧名仍接受但 `WARN` 提示改成 `s_from/s_to`。
- 区间 `0 ≤ s_from < s_to ≤ L_total`；`dt>0`、`t_end>dt`、`spans>0`、`dx>0`、`sag>0`、`E/rho/area>0`。
- `name` 白名单 `^[A-Za-z0-9_]{1,40}$`：原来 `"bad\n/EXIT,NOSAVE"` 会把 `/EXIT` 写进宏。
  注释文本统一走 `cmt()` 去换行。

**P0 执行状态真实性（`run_ansys.py`）**
- 原来只判"返回码 0 + 日志无 ERROR"，假求解器（`exit 0`，无日志无结果）照样标 `COMPLETED`。
- 现在还要：日志存在且非空、本次至少新生成一个 `.rst/.db/.csv`，否则 `FAILED` 并逐条列原因；
  未更新的旧 `out_*.csv` 会被点名。新增 `--timeout`（默认 3600 s），超时记 `TIMEOUT`。
- `COMPLETED` 的语义写死在输出里：**SOLVER 级完成，不等于工程验收通过**（门 4/5 另算）。

**P1 其它机器判据**
- `model_check` 新增：拓扑连通分量、单元数=节点数−1、中间支点连接、覆冰质量守恒、串质量口径；
  质量对账改用实测弧长；check id 重名自动加 `-2/-3`。
- `spec2model` 新增 TCP-01…03（节点引用完整性、单连通、链式一致性），不通过直接 SystemExit。
- 新增 `scripts/crosscheck_l1l2.py`：L1 `model.json` 与 L3 宏逐节点坐标/单元连接/逐节点冰质量/MAT1 参数对拍。
- `csv_selfcheck`：0 数据行、NaN/Inf、时间首值≠0 都是硬错误；新增 `--expect-t-end`。

**回归**
- 新增 R19（拓扑连通性 + "删掉该单元必须变 2 分量"的敏感性反例）、R20（`MAT,2` 位置 + 四项质量自洽）、
  R21（默认值入台账 + strict 拒收）、R22（名称注入/target 拼错/未知字段三拒）、R23（假求解器不许 COMPLETED，真产出才 COMPLETED）、
  R24（空 CSV / Inf 必须报错）、R25（L1/L3 对拍，负例改 1 mm 必须失败）。
- 基线由 `FAIL 0 / PASS 14 / SKIP 3` 变为 `FAIL 0 / PASS 21 / SKIP 3`。

**未修（写清，不当成已完成）**：生成器仍直接读 L2（L1 不是唯一数据源，只做到机器对拍）；
仍无真 MAPDL 端到端（R09 SKIP）；R05/R07 仍未自动化；`gen_apdl` 不清理旧瞬态宏；`output.fields` 未真正控制输出列。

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
