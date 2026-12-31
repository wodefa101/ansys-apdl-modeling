# 规格文件（spec.json）字段说明

`gen_apdl.py` 的唯一输入。原则：**能写成数的都进规格，写不进规格的才进宏**。
规格即留档，`spec_used.json` 会原样复制到算例目录，事后能复现出同样的模型；`provenance.json` 记录每个数的出处与状态。

## 出处写法（硬要求）

每个数可以写成裸值，也可以写成带出处的对象。**带出处的写法才追究责任。**

```json
{"value": 235.0, "unit": "m", "state": "GIVEN",
 "source": "图1 标注", "locator": "图1 尺寸链①", "confirmed": true}
```

| state | 含义 | 生成器行为 |
|---|---|---|
| `GIVEN` | 图上明确标注 | 直接用 |
| `DERIVED` | 由 GIVEN 算出 | 直接用，`source` 里写算式 |
| `ASSUMED` | 工程推断/文献取值 | 未写 `"confirmed": true` 时告警；`--strict` 下拒绝 |
| `UNKNOWN` | 读不出也推不出 | **一律拒绝生成**，列出缺哪些字段 |

裸值记为 `UNMARKED`：能生成，但 `--strict` 下拒绝。缺 `state` 的对象按 `ASSUMED` 处理（保守默认）。

## 完整示例

```json
{
  "name": "cable_2span",
  "geometry": {
    "spans": [{"value": 235.0, "unit": "m", "state": "GIVEN", "source": "图1", "locator": "尺寸链①"},
              {"value": 300.0, "unit": "m", "state": "GIVEN", "source": "图1", "locator": "尺寸链②"}],
    "dx":    {"value": 0.5, "unit": "m", "state": "ASSUMED", "source": "1/470 档距", "confirmed": true},
    "sag":   [{"value": 7.0,  "unit": "m", "state": "GIVEN", "source": "图1"},
              {"value": 11.4, "unit": "m", "state": "DERIVED", "source": "f₂=f₁(L₂/L₁)²"}],
    "supports_y": [40.0, {"value": 52.0, "unit": "m", "state": "GIVEN", "source": "图1 高程"}],
    "bearings": [{"value": 0.0,  "unit": "deg", "state": "GIVEN", "source": "图1 平面图"},
                 {"value": 28.0, "unit": "deg", "state": "GIVEN", "source": "图1 转角塔标注"}]
  },
  "material": {"E": {"value": 6.6e10, "state": "ASSUMED", "source": "同型导线常用值", "confirmed": true}},
  "initial_tension": {"method": "temperature", "dT": {"value": 122.4, "state": "DERIVED", "source": "H/(EAα)"}},
  "insulators": [{"support": 1, "length": 4.0, "area": 1.2e-3}],
  "ice": {"enabled": true, "kg_per_m": 4.10},
  "damping": {"alpha": 0.06},
  "analysis": {"type": "transient", "t_end": 3.0, "dt": 0.001,
               "unload": {"target": "ice", "s_from": 225.0, "s_to": 245.0}}
}
```

裸值与对象可以混用（上面 `supports_y` 就是这样）；统一写法更省事。

## 字段表

| 字段 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `name` | 否 | `apdl_case` | jobname，同时是 `.db` 前缀。只用字母数字下划线 |
| `geometry.spans` | 是 | — | 各跨水平档距 m，列表 |
| `geometry.dx` | 否 | 0.5 | 单元长度 m；实际每跨按 `NINT(L/dx)` 等分，避免末尾残段 |
| `geometry.sag` | 否 | `sag_ratio`×跨长 | 各跨垂度 m；标量表示每跨同值 |
| `geometry.sag_ratio` | 否 | 0.03 | 只在没给 `sag` 时用 |
| `geometry.supports_y` | 否 | 全 0 | **横担挂点**（串挂点）高程 m，长度必须 = 跨数 + 1。用来做不等高挂点。<br>注意语义：给的是**横担/串顶挂点**，不是导线线夹点；有串时生成器内部算 `y_eff = supports_y - insulators[].length` 作为导线挂点，垂度是相对**导线挂点连线**量的，不是相对横担连线 |
| `geometry.bearings` | 否 | 全 0（平面） | 每档水平方位角 deg，长度必须 = 跨数。<br>定义：节点水平坐标由第 i 档方位角 θ_i 走弦，`x=x₀+Lcosθ, z=z₀+Lsinθ`，竖向仍为 −Y 重力方向。<br>θ=0 时与旧版平面模型**完全相同**；给非零值即空间折线（转角线路）。标量表示每档同角 |
| `material.E/rho/alpha/area/nu` | 否 | 见下 | 导线材料；SI 单位（Pa、kg/m³、1/K、m²） |
| `material.link_tension_only` | 否 | false | true → 输出 `SECCONTROL,,1`（LINK180 只受拉）；导线下垂可能碰地/松弛时开 |
| `initial_tension.dT` | 否 | 0 | 降温量 K，产生初张力。**不是真实温差，是等效预应变的载体**：`ΔT = H/(E·A·alpha)`，`H` 由 `wL²/(8f)` 算。给 0 表示不施加初张力 |
| `initial_tension.tref` | 否 | 0 | 参考温度 K |
| `ice.enabled` | 否 | false | 是否加覆冰集中质量 |
| `ice.kg_per_m` | 否 | 0 | 覆冰线质量 kg/m，按**节点控制体**（相邻单元实长/2 之和）分配到节点，Σm = μ·L_cable 严格守恒；支点节点自然得到相邻单元的半份，中间支点得到左右两份之和 |
| `insulators[].support` | — | — | 悬垂串挂第几个支点（0 起）。三维折线上**推荐用它**，不受坐标影响 |
| `insulators[].x` / `.s` | — | — | 或在旧写法里给沿线弧长坐标 m（平面模型下等于 x），必须落在某支点上；两者取其一 |
| `insulators[].length` | 否 | 3.0 | 串长 m；该支点导线节点按此下移 |
| `insulators[].area` | 否 | 1.0e-3 | 串等效截面积 m²（写入 `SECTYPE,2,LINK`） |
| `insulators[].mass_kg` | 否 | 按钢密度反算 | 整串质量 kg。给了就反算等效密度 `ρ = m/(A·L)` 写进 `MP,DENS,2`，使串自重可核算；不给按 7850 记账为 ASSUMED。串自重**已计入** `W_TOTAL` |
| `output.fields` | 否 | 全出 | 只导出点名的列，`TIME_s` 永远保留。可选 `UY_MID_m` `RF_X1_N` `RF_SY_N`（三维另有 `RF_H_N`；有串另有 `SWAY_deg`）。写错列名直接报错；去掉 `UY_MID_m`/`RF_SY_N` 会让门 4/门 5 无数据可判（WARN） |
| `output.support` | 否 | 1 | 导出步数间隔 |
| `damping.alpha` | 否 | 0.05 | 质量比例阻尼 1/s |
| `analysis.type` | 否 | `static` | `static` 或 `transient` |
| `analysis.t_end` / `dt` | 否 | 2.0 / 1e-3 | 观察时长 s / 积分步长 s |
| `analysis.unload.target` | 否 | `ice` | 只允许 `ice`（杀冰质量单元）或 `cable`（杀导线单元=断线）。**拼错直接报错**，不再静默落到 cable |
| `analysis.unload.s_from/s_to` | 否 | 全跨 | 卸载区间用**沿线弧长 s**（自首个支点起累计档距）m；`x_from/x_to` 是旧名，等价。三维折线上必须用 s，否则区间会串档 |
| `analysis.unload.stages` | 否 | — | 多段卸载（继发/连锁脱冰）：`[{"t":0.0,"s_from":225,"s_to":245}, {"t":1.2,"s_from":245.5,"s_to":260.5}]`。`t` 必须严格递增、是 `dt` 整数倍、且 `< t_end`；每段各自落成一段连续单元区间。给了 `stages` 就忽略 `s_from/s_to`。示例 `assets/specs/multistage_release.json` |

编号约定（生成器固定，不要在生成的宏里手工重排）：

- `SECTYPE,1` = 导线、`SECTYPE,2` = 悬垂串；单元靠 `SECNUM` 引用。
- 覆冰用 `MASS21` + 实常数 `R,1..n`（每种质量一份，三个方向同值）；与截面编号互不干扰。
材料默认值：`E=7.0e10`、`rho=3200`、`alpha=1.2e-5`、`area=6.0e-4`、`nu=0.3`。

## 默认值策略（2.5.0 起，硬规则）

规格里没给的字段，生成器仍有一套默认值，但**不再静默补**：

| 类别 | 字段 | 行为 |
|---|---|---|
| 关键项（直接决定受力） | `material.E/rho/alpha/area`、`geometry.sag` 或 `sag_ratio`、`initial_tension.dT`、`ice.kg_per_m`、`damping.alpha`（瞬态时）、`analysis.type` | 补值并记一条 `ASSUMED` 台账；**`--strict` 下直接拒绝生成** |
| 非受力项 | `geometry.dx`、`material.nu`、`output.support`、`name`、`geometry.supports_y`、`geometry.bearings` | 补值并记账（`confirmed=true`），不阻断 |
| 不要写 | `analysis.unload` 里除 `target/s_from/s_to/stages/note` 之外的键 | 直接报错（旧版会忽略并退化成整跨卸载） |

要放行关键项，在 spec 里写成 `{"value":..., "state":"ASSUMED", "source":"...", "confirmed": true}`。

## 建模约定（生成器内置，改不了，需知道）

- **几何**：每跨按抛物线 `y = y0 + (y1-y0)·t - 4f·t(1-t)` 生成，`t=x/L`。垂跨比 >1/8 时抛物线偏差大，要换悬链线就得改 `gen_apdl.py` 的 `build_geometry()`，或直接用 `references/cable-structure.md` 的找形流程。
- **节点编号**：沿导线从 1 递增，跨与跨之间共用支点节点。悬垂串的顶部固定节点排在最后。
- **单元编号**：导线在前（1..N），悬垂串居中，集中质量在后。
- **悬垂串**：用 `LINK180`（pin-pin，只承轴力）从顶部固定节点连到导线节点；串单元前显式 `MAT,2`、
  后切回 `MAT,1`（只写 `SECNUM` 不写 `MAT` 会让串沿用导线材料）。串自重经 `MP,DENS,2` + `ACEL` 产生并计入 `W_TOTAL`，
  材料 2 另给 `MP,ALPX,2,1.2E-5`（不给时 ALPX 默认 0，串不随温度收缩）。单根 link 忽略绝缘子片质量分布与串的弯曲刚度，摆动来自几何非线性。
- **初始张力**：降温法。`T ≈ E·A·alpha·dT`，先按这个估一次，再跑 `02_static` 看 `RF_X1` 是否接近目标水平张力。
- **约束**：耐张端三向固定；中间支点无串时约束 `UY/UZ`；有串时只固定串顶，串端自由。
- **摆角输出**：有串时 `04_post.mac` 自动加 `SWAY_deg`，用串顶与线夹两端**当前坐标**的 `ATAN2(水平位移差, 当前竖直投影)` 算，
  不用 `arctan(UX/L)`（后者假设串端只平动，串长比弧垂大时误差大）。只给大小，不分左右。
- **覆冰**：`MASS21` 每节点一份，按节点控制体（相邻单元实长/2）分配：端点自然半份、中间公共支点自然两份之和。卸载落成**连续单元编号区间** + `ESEL,R,ELEM`（平面/三维通用），所以**冰质量必须是单元**，不能塞进密度——否则卸载时无法按区段去掉。

## 写规格前先跑自检

```bash
python3 scripts/model_check.py spec.json       # FAIL 必须为 0
python3 scripts/gen_apdl.py spec.json -o run/<case> --strict --check
```

`model_check.py` 抓的四类矛盾：量级哨兵（单位混用）、`dx` 不能整除档距、多跨垂度比不等于跨长比平方（连续索不成立）、`ΔT` 与几何垂度不自洽（静力会偏离目标垂度）。

## 规格之外要手改的情况

| 需求 | 怎么改 |
|---|---|
| 悬链线几何、不等高且垂度大 | 改 `build_geometry()` 的 `y` 公式 |
| 绝缘子串分片质量、多段串 | 在 `01_model.mac` 串单元后手工加 `MASS21` |
| 塔的纵向刚度 | 支点改 `COMBIN14` 弹簧，不写 `D` |
| 覆冰按实际冰厚换算 | `m_ice = ρ_ice·π/4·(Dout²-D²)`，算好填 `kg_per_m` |
| 多段/逐跨不同卸载时刻 | 用 `analysis.unload.stages`（阶段边界按 dt 切块，无需手改宏） |
| 更多输出列 | 改 `04_post.mac` 的 `*VWRITE`；字段数必须与格式串的 `,',',` 个数一致，`apdl_lint` 会拦 |
| 需要更多输出列 | 改 `04_post.mac` 的 `*VWRITE`，字段名 ≤8 字符 |
