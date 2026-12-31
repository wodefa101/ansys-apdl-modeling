# 通用杆系/梁系（桁架、刚架、支架、塔架）

索体系走 `gen_apdl.py`；**梁、杆、刚架走这一条**：`structure.json` → `gen_frame.py` → APDL，
再用 `frame_solve.py` 独立算一遍校核。两条链共用同一套工程判据（单位、约束、材料、质量对账）。

## 为什么用"结点-单元表"而不是"先说这是什么结构"

图上能读到的是：结点坐标、杆件怎么连、截面尺寸、哪儿固定、荷载多少。至于"这是桁架还是刚架"，
由 `kind` 一个字段决定（`truss`→LINK180 只承轴力，`beam`→BEAM188 承弯）。这样
**大模型识图后直接落表就能建模**，不必先猜结构体系；猜错的代价从"整套建模重来"降成"改一个字段"。

## 三件事容易静默算错，这一版都上了闸

1. **三维梁的截面方位**：`E,i,j` 不够。BEAM188 需要第三节点 K 定截面方位，不写就交给默认规则——
   杆件接近全局 Z 时退化、斜杆可能绕错轴受弯且**不报错**。`gen_frame.py` 现在给每根 `beam` 自动生成
   一个定向节点（沿 `frame_solve` 用的 ey 方向、距中点 0.1L），写 `E,i,j,k`；要自己指定就写 `members[].k`。
   这条例会改变 `01_model.mac` 的节点数（`params.mac` 里 `NNODE` 只数结构节点，K 点另计）。
2. **单位**：`units` 现在会被真正读取并换算（`length: m|mm`、`force: N|kN`、`stress: Pa|MPa|GPa`，
   密度按 `length³` 给）。换算清单会打印出来。**没写 `units` 时按 SI 处理但会提醒**；同时做量级自检
   （跨度 >2000 m、截面 >10 m²、E 不在 1 MPa~10 TPa 都告警），专门挡"mm 当 m"。
3. **验收门**：`02_static.mac` 把 `ΣFY` 与 `FY_EXPECT = 自重 − Σ外载FY` 对比，差 >1% 直接 `*MSG,ERROR`
   判本次求解不可用（以前只 `*STATUS` 打印）；`04_post.mac` 的 `out_nodes.csv` 补了 `TIME_s` 列（静态恒 0），
   现在也能过 `csv_selfcheck`。整目录验收用 `frame_check.py`。

```bash
python3 frame_check.py run/f1 --ref run/f1/ref.json
```

| 检查 | 判据 | 不过说明 |
|---|---|---|
| C1 数据完整 | 行数=结构节点数、无 NaN/Inf、无空表 | 求解没跑完 / 目录错 / 列名不对 |
| C2 竖向反力 | `ΣFY(约束节点)` 与 `FY_EXPECT` 差 <1% | 荷载没加上、约束漏了、重力方向反了 |
| C3 位移一致 | 最大合位移与 `frame_solve` 差 <3%（无 `--ref` 时退化为量级检查） | 截面/定向/约束与独立解不一致 |

## structure.json 字段

```json
{
  "name": "beam_simple",
  "units": {"length": "m", "force": "N"},
  "materials": [{"id": "M1", "E": 2.1e11, "nu": 0.3, "rho": 7850.0, "alpha": 1.2e-5}],
  "sections": [
    {"id": "S1", "kind": "rect",   "b": 0.2,  "h": 0.4,  "material": "M1"},
    {"id": "S2", "kind": "ctube",  "ri": 0.05, "ro": 0.06, "material": "M1"},
    {"id": "S3", "kind": "csolid", "r": 0.03, "material": "M1"},
    {"id": "S4", "kind": "asec",   "A": 4.6e-3, "Iy": 1.2e-6, "Izz": 8.0e-6, "J": 2.1e-6, "material": "M1"},
    {"id": "S5", "kind": "link",   "area": 1.0e-3, "material": "M1"}
  ],
  "nodes": [
    {"id": 1, "x": 0.0, "y": 0.0, "z": 0.0, "fix": ["UX", "UY", "UZ", "ROTX"]},
    {"id": 2, "x": 6.0, "y": 0.0, "z": 0.0, "fix": ["UY", "UZ"]}
  ],
  "members": [
    {"id": 1, "i": 1, "j": 2, "kind": "beam", "section": "S1",
     "load": {"w": 10000.0, "dir": "-Y"}}
  ],
  "loads": [{"node": 2, "FX": 0.0, "FY": -20000.0, "FZ": 0.0, "MZ": 0.0}],
  "gravity": true,
  "analysis": {"type": "static"}
}
```

| 字段 | 说明 |
|---|---|
| `name` | 会进 `/FILENAME`，只允许字母数字下划线、字母开头 |
| `nodes[].fix` | 自由度名 `UX/UY/UZ/ROTX/ROTY/ROTZ`。**平面结构必须约束 UZ（及必要时的 ROTX/ROTY）**，否则是机构 |
| `members[].kind` | `beam`（BEAM188，6 DOF，承弯扭）或 `truss`（LINK180，只承轴力） |
| `members[].load` | 沿全局轴的均布荷载，`w` 数值 + `dir`（`-Y` 最常见）。生成器按一致节点荷载折算（含 ±wL²/12 端弯矩），不是简单对半分 |
| `sections[].kind` | `rect`(b,h) / `ctube`(ri,ro) / `csolid`(r) / `asec`(A,Iyy,Izz,J…) / `link`(area) |
| `gravity` | 是否加 `ACEL,0,9.80665,0`（靠 `MP,DENS` 产生自重） |

## 截面与 ANSYS 的对应（有手册原文）

`SECDATA` 的值顺序逐条抄 R12 Command Reference（`references/ansys-command-reference-r12.pdf`，
PDF 页 = 印刷页 + 8）：

| 类型 | `SECTYPE` | `SECDATA` 顺序 | 依据 |
|---|---|---|---|
| 矩形 | `SECTYPE,1,BEAM,RECT` | `B, H, Nb, Nh` | PDF 1481 |
| 圆管 | `SECTYPE,1,BEAM,CTUBE` | `Ri, Ro, N` | PDF 1482 |
| 实心圆 | `SECTYPE,1,BEAM,CSOLID` | `R, N, T` | PDF 1482 |
| 任意截面 | `SECTYPE,1,BEAM,ASEC` | `A, Iyy, Iyz, Izz, Iw, J, CGy, CGz, SHy, SHz` | PDF 1484 |
| 索杆 | `SECTYPE,1,LINK` | `A` | 同索体系 |

命令语法 `SECTYPE, SECID, Type, Subtype, Name, REFINEKEY` 见 PDF 1515。

`frame_model.sec_props()` 按上表把几何尺寸换成 `A/Iy/Iz/J`；**APDL 与独立求解器都用这一个函数**，
不存在"宏里一套、验算一套"。

## 独立校核：`frame_solve.py`

不装 ANSYS 也能先判模型对不对：

```bash
python3 frame_solve.py assets/structures/beam_simple.json --node 6
```

- 三族算例与理论解对照（回归 R27/R28 自动跑）：
  - 简支梁 `5qL⁴/(384EI)`：0.7533 mm vs 0.753 mm；
  - 竖向悬臂柱 `PL³/(3EI)`：40.661 mm vs 40.661 mm（同时验证"杆件不沿全局 X"的坐标变换）；
  - 三角桁架 `P·Σ(n²L)/(EA)`：0.2903 mm vs 0.290 mm。
- 它会直接报"哪个节点的哪个自由度没有刚度"（平面模型漏 `UZ` 是最常见的事故），
  比 ANSYS 的"近零主元"可读得多。

**它不是 BEAM188 的等价物**：`frame_solve` 用 Euler-Bernoulli 梁（不含横向剪切），
BEAM188 是 Timoshenko 梁。`L/h > 10` 时两者差 <1%；深梁以 ANSYS 结果为准。

## 大模型在这里干什么（分工要清楚）

| 环节 | 谁做 | 产物 |
|---|---|---|
| 读图：结点坐标、杆件连接、截面标注、支座形式 | 多模态模型 + `prompts/` 里的抽取提示 | `structure.json` 草稿 |
| 判"这算梁还是杆"、"这个支座能不能抗弯" | 模型给初判 + **人确认** | `kind` / `fix` 两个字段 |
| 坐标缺一个方向、截面标注读不清 | 不许猜：写 `UNKNOWN` 并进问题清单 | 问题清单 |
| 建模与判据 | 本仓库脚本 | 宏 + 预检 + 对照结果 |

读图这一步的硬要求跟索体系一样：**图上没有的数不许补**。`structure.json` 里现在还没有五态台账
（这是与 `gen_apdl` 的差距，见下"边界"），所以读图结论请在任务书里逐条写清来源。

## 真 MAPDL 冒烟（必须在装了 ANSYS 的机器上做一遍）

本仓库的所有判据只到"代码可用 + 机器判据通过"。`SECTYPE/SECDATA` 顺序、`BEAM188/LINK180` 的默认行为、
质量与反力自洽，这些**抄手册不等于跑通过**。装好 ANSYS 后按下面三条跑，数值对得上才算这一层补上了：

```bat
python scripts\gen_frame.py assets\structures\beam_simple.json -o D:\ANSYS_Work\run\b1 --check
python scripts\run_ansys.py D:\ANSYS_Work\run\b1\run.mac -np 4
```

| 算例 | 该看到什么 | 判据 |
|---|---|---|
| 简支梁（6 m，0.2×0.4，q=10 kN/m） | 跨中 UY ≈ **−0.753 mm**，两端 FY ≈ **+30 kN / +30 kN**，`ERR_W` < 1% | 与 `frame_solve` 差 <3% |
| 竖向悬臂柱（3 m，D120×t10，柱顶 5 kN） | 柱顶 UX ≈ **+40.66 mm** | 与 `PL³/(3EI)` 差 <3% |
| 三角桁架（跨 4 m、高 3 m、A=1e-3 m²、顶点 20 kN） | 顶点 UY ≈ **−0.290 mm**，两支座 FY ≈ **+10 kN / +10 kN** | 与单位荷载法差 <5% |
| **空间刚架 `frame3d`（柱沿 +Z 3 m → 悬臂 +X 2 m，端部 −Y 10 kN）** | 端部合位移 ≈ **5.89 mm**，柱脚反力与 `FY_EXPECT` 差 <1% | 与 `frame_solve` 差 <5%；**这条专门验 K 的语义**：若 ANSYS 的截面方位与我们的 ey 不同，位移会差在第二、三位有效数字上 |

注意两处口径差，别当成 bug：① BEAM188 是 Timoshenko 梁，`frame_solve` 是 Euler-Bernoulli，
`L/h < 10` 时 ANSYS 会更柔一些；② 梁算例 `gravity=false`，若打开自重，反力里会多出 `ρAL·g`。
跑完把 `run_manifest.json`（应 `COMPLETED`）、`out_nodes.csv`、`job.out` 一起留档——这才叫"实际求解验证通过"。

## 边界（写清，不当成已完成）

1. **只做静力**：`analysis.type` 目前只实现 `static`；模态/屈曲/时程未接入。
2. **荷载只支持**：节点集中力/力矩、沿全局轴的杆件均布荷载、自重。梯形/局部荷载、温度场、支座沉降未做。
3. **`structure.json` 没有五态台账**（与 `gen_apdl` 的 spec 不同），证据追溯目前靠任务书。
4. **BEAM188 的 KEYOPT 全用默认值**，未逐条核 Element Reference；默认即 6 自由度 Timoshenko 梁，
   需要第 7 自由度（翘曲）或截面缩放时必须先查手册，别凭印象加 `KEYOPT`。
5. **`frame_solve` 不含剪切变形、几何非线性**；大位移（δ/L > 1/50）时它只能做量级参考。
6. **仍未在真 MAPDL 上端到端跑过**（R09 一直 SKIP）：`gen_frame` 的宏结构、lint、约束数都对，
   但没有一条"ANSYS 实际求解验证通过"的证据。
