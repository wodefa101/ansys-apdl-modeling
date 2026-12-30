# 单元级事实核对表（Element Reference）

命令手册（`ansys-command-reference-r12.pdf`）不含单元的 KEYOPT、实常数顺序与 SMISC 项号。
本文件只收录**逐条抄自 Element Reference 原文**的条目，每条带出处；没有出处的一律不写。

> **来源与版本**：下列内容抄自 Ansys Help **Release 18.2** 的 `ans_elem` / `ans_cmd` 帮助页
> （公开镜像 `https://www.mm.bme.hu/~gyebro/files/ans_help_v182/`，正文为官方帮助的转载）。
> 核对日期 2026-12-30。**2022R1 未逐条复核**：官方在线帮助
> （`ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/ans_elem/Hlp_E_LINK180.html`）是脚本渲染页，
> 抓不到正文。用在新版本上之前，按本节末尾的"核对方法"再走一遍，别默认版本不变。

---

## 1. LINK180（3-D Spar / Truss）

出处：`ans_elem/Hlp_E_LINK180.html`

| 项目 | 原文结论 |
|---|---|
| 描述 | 3-D 桁架/索单元，单轴拉压，无弯曲；支持 tension-only（索）与 compression-only（间隙） |
| 自由度 | UX, UY, UZ |
| 截面积 `A` | **由 `SECTYPE` 与 `SECDATA` 输入**，不走 `R,AREA` |
| 附加质量 `ADDMAS` | 由 `SECCONTROL` 输入 |
| Input Summary 中的 Real Constants 项 | **该页 Input Summary 没有 Real Constants 栏**（只有 Nodes / DOF / Material Properties / Surface Loads / Body Loads / Special Features / KEYOPT） |
| 只受拉 / 只受压 | 由 `SECCONTROL` 的 TENSKEY 指定；需非线性迭代求解 |
| 应力刚化 | `NLGEOM,ON` 时自动包含；`PSTRES` 可激活预应力效应 |
| 初始应力 | `INISTATE` 命令 |

### KEYOPT

| KEYOPT | 取值 | 含义 |
|---|---|---|
| KEYOPT(2) | 0（默认） | 强制不可压缩：截面积随轴向拉伸缩放（体积不变），适合弹塑性 |
| KEYOPT(2) | 1 | 截面按刚性处理 |
| KEYOPT(12) | 0（默认） | 无水动力附加输出 |
| KEYOPT(12) | 1 | 附加水动力打印输出（谐波+波浪分析中不可用） |

KEYOPT(2) 只在 `NLGEOM,ON` 时起作用。

### 输出项（ETABLE / ESOL）

出处同上，表 180.1、180.2。

| 量 | Item | E | I | J |
|---|---|---|---|---|
| 轴向应力 Sxx | `LS` | – | 1 | 2 |
| 截面积 AREA | `SMISC` | 2 | – | – |

脚注：`LS` 项不能通过 `ESOL` 取（只能 `ETABLE`）。

### 假设与限制（择要）

- 单元长度必须 > 0（节点 I、J 不重合），截面积必须 > 0。
- 位移形函数意味着单元内应力均匀。
- tension-only / compression-only 必须用非线性迭代，线性静力一次解不出来。

---

## 2. MASS21（Structural Mass）

出处：`ans_elem/Hlp_E_MASS21.html`

质量单位：Force·Time²/Length（SI 下即 kg）。

### 自由度与实常数随 KEYOPT(3) 变

| KEYOPT(3) | 含义 | 自由度 | 实常数（个数） |
|---|---|---|---|
| 0（默认） | 3-D 质量，含转动惯量 | UX, UY, UZ, ROTX, ROTY, ROTZ | MASSX, MASSY, MASSZ, IXX, IYY, IZZ（6） |
| 2 | 3-D 质量，不含转动惯量 | UX, UY, UZ | MASS（1） |
| 3 | 2-D 质量，含转动惯量 | UX, UY, ROTZ | MASS, IZZ（2） |
| 4 | 2-D 质量，不含转动惯量 | UX, UY | MASS（1） |

**这是本仓库最容易踩的坑**：不写 `KEYOPT` 时默认 0，需要 6 个实常数；只写 `R,1,m` 则
MASSX=m、MASSY=MASSZ=0、转动惯量全 0——质量只在一个方向生效，**不报错**。
`apdl_lint.py` 对"缺 KEYOPT(3)"与"实常数个数不符"直接判 ERROR。

### 其他 KEYOPT

| KEYOPT | 取值 | 含义 |
|---|---|---|
| KEYOPT(1) | 0（默认） | 实常数按质量/转动惯量解释 |
| KEYOPT(1) | 1 | 实常数按体积解释，质量由 `DENS` 算出（可用 `/ESHAPE` 显示） |
| KEYOPT(2) | 0（默认） | 单元坐标系初始平行于全局笛卡尔系 |
| KEYOPT(2) | 1 | 单元坐标系初始平行于节点坐标系 |

### 其他事实

- 只有一个实常数需求时，该值作用于所有适用方向。
- 单元本身不产生单元解输出（除非请求支反力/能量）。
- 无加速度、无转动、且未开惯性释放时，MASS21 对静力解无影响——**静力对账不能拿它当质量证据**。

---

## 3. SECCONTROL（LINK 段）

出处：`ans_cmd/Hlp_C_SECCONTROL.html`

数据对应**最近一条 `SECTYPE`**。LINK 类型只吃两个字段：

| 字段 | 含义 |
|---|---|
| VAL1 = `ADDMAS` | 单位长度附加质量 |
| VAL2 = `TENSKEY` | 0 = 拉压（默认）；1 = 只受拉；-1 = 只受压 |

因此 `SECTYPE,1,LINK` → `SECCONTROL,,1` 表示"只受拉"，字段位置是对的（VAL1 空、VAL2=1）。
BEAM 段是 TXZ、–、TXY、ADDMAS 四个字段；SHELL 段是 E11、E22、E12、ADDMAS、MEMSCF、BENSCF、DRLSTIF。
**不要跨类型照抄字段位置。**

---

## 4. 尚未核对的（禁止凭记忆补）

以下内容本仓库**还没有**逐条抄原文，文档与模板里也不写具体数字：

- BEAM188 的 KEYOPT(3)（一次/二次形函数）、KEYOPT(6)/(7) 输出控制、截面偏置与 SMISC 项号。
- COMBIN14 的 KEYOPT(1)/(2)/(3) 与实常数 K、CV 顺序。
- SHELL181 / SOLID185 的 KEYOPT 与分层/积分点输出项。
- LINK180 以外的 `SMISC`/`NMISC` 项号。
- 各单元在 2022R1 与 18.2 之间是否有差异。

要用到时按下一节走一遍，抄完再写进本文件。

---

## 5. 核对方法（新增条目一律照此办）

1. 打开对应 `ans_elem/Hlp_E_<单元名>.html`（或在线帮助的同一页）。
2. 抄三块内容，逐字对：**Input Summary**（自由度 / 实常数 / KEYOPT）、**Item and Sequence Numbers**（ETABLE 项号）、**Assumptions and Restrictions**。
3. 在本文件加一节，表头写清"出处 + 版本 + 核对日期"。
4. 若该事实会写进生成器或 lint，同步加一条回归用例（`tests/run_regression.py` 或 lint 反例），证明规则真的会触发。
5. 抄不到就写"未核对"，**不要用社区帖子、培训 PPT、二手教程顶替**。
