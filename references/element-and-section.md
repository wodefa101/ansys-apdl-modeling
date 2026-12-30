# 单元选型、截面与初应力

## 1. 选型速查

| 构件 | 单元 | 要点 |
|---|---|---|
| 只受拉的索、拉杆 | `LINK180` | 截面积走 `SECTYPE,LINK`+`SECDATA`；只受拉靠 `SECCONTROL` |
| 需传递弯矩的杆、绝缘子串、构架 | `BEAM188` | 必须配 `SECTYPE/SECDATA`；默认 6 自由度/节点 |
| 薄壁板、壳、箱型 | `SHELL181` | 厚度、中面偏置靠截面定义 |
| 实体、局部应力 | `SOLID185/186` | 网格量与计算代价成倍上升 |
| 集中质量（覆冰、金具、配重） | `MASS21` | 实常数个数取决于是否含转动惯量 |
| 弹簧、支座刚度 | `COMBIN14` | 刚度方向由 KEYOPT 决定（编号查 Element Reference） |

选型的第一判据不是精度，而是**这个构件是否需要承载弯矩**。索只承拉，用梁单元去模拟索会人为提供抗弯刚度，静力构形就偏硬。

## 2. LINK180（索/拉杆）

```apdl
ET,1,LINK180
SECTYPE,1,LINK         ! v14.5 起面积改由截面定义
SECDATA,AREA_COND      ! 截面积
! SECCONTROL,ADDMAS,1 ! VAL1=附加质量/单位长度，VAL2=TENSKEY=1 只受拉
SECNUM,1               ! 单元引用截面，漏了会静默用默认截面
```

- **不要用 `R,1,AREA` 给 LINK180 定面积**。v14.5 起该单元的输入是 `SECTYPE`/`SECDATA`（Element Reference, LINK180 Input Data 原文："the cross-sectional area (A) input via the SECTYPE and SECDATA commands"），`R,AREA` 已不是文档接口；即使旧输入文件仍能跑，面积取值也不可依赖 `R` 的写法。`apdl_lint.py` 对"LINK180 + R, 且文件内无 SECTYPE"直接报 ERROR。
- 只受拉/只受压是 `SECCONTROL` 的 **VAL2=TENSKEY**（0 拉压、1 只拉、-1 只压），不是 KEYOPT。这条是 v17 起从 KEYOPT 迁到 `SECCONTROL` 的，老资料里"KEYOPT 开 tension-only"的写法会失效且不报错。
- 只受拉的代价：**必须非线性迭代**（帮助原文："To simulate the tension-/compression-only options, a nonlinear iterative solution approach is necessary"），一次线性静力解不出来。`NLGEOM,ON` 时自动含应力刚化；`NLGEOM,OFF` 时索的几何非线性不会体现，大转动下垂度与张力失真。
- 该单元 Input Summary 里**没有 Real Constants 栏**（18.2）：面积只能走 `SECTYPE`/`SECDATA`，附加质量走 `SECCONTROL` 的 ADDMAS。KEYOPT(2)=0 默认按体积不变缩放截面、=1 截面刚性（仅 `NLGEOM,ON` 时有效）。逐条出处见 `references/element-reference-verified.md`。
- 面积单位随单位制：SI 为 m²，mm-t-s 为 mm²。`AREA=1` 不是"单位面积"，是 1 m²，量级错误会导致巨大自重（若用 `ACEL` 计重）。
- 启用 tension-only 前必须确认初始状态全部受拉；若存在松弛段，首批迭代就出现零刚度，表现为近零主元或位移爆掉。
- 悬垂绝缘子串用单根 LINK180 时，**串自重不会自动出现**（除非给 `SECDATA` 的材料密度并在求解里加 `ACEL`，或用 `SECCONTROL` 的 ADDMAS），要单独核。
- 索的几何必须用**无应力长度**定义，初始垂度另行施加，不要用"弦长 = 无应力长度"。

## 3. BEAM188（杆件）

```apdl
ET,2,BEAM188
SECTYPE,1,BEAM,RECT,,1
SECDATA,WID,HGT
SECOFFSET,CENT
```

- `SECTYPE` 的 id 必须被 `SECNUM` 或 `ESYS`+`SECNUM` 引用；只写 `SECTYPE` 不 `SECNUM`，单元会用默认截面且不报错。
- 形函数阶次由 KEYOPT 控制（线性/二次/三次，编号查 Element Reference）。动力问题用二次或三次能显著改善弯曲精度，代价是计算量。
- 梁与索、梁与壳连接处自由度不匹配（梁有转动自由度，索/实体没有），要么共节点并用约束方程耦合转动，要么插入刚性连接区，否则出现铰接假象。

## 4. MASS21（集中质量）

```apdl
ET,3,MASS21
KEYOPT,3,3,2           ! 3-D、不含转动惯量：自由度 UX/UY/UZ，实常数只有 MASS
R,3,MASS_ICE           ! 只有一个值，单位 kg（Force·Time²/Length）
```

实常数个数**由 KEYOPT(3) 决定**（Element Reference 18.2 原文）：

| KEYOPT(3) | 含义 | 自由度 | 实常数 |
|---|---|---|---|
| 0（默认） | 3-D 含转动惯量 | UX…ROTZ（6） | MASSX, MASSY, MASSZ, IXX, IYY, IZZ |
| 2 | 3-D 不含转动惯量 | UX, UY, UZ | MASS（1） |
| 3 | 2-D 含转动惯量 | UX, UY, ROTZ | MASS, IZZ（2） |
| 4 | 2-D 不含转动惯量 | UX, UY | MASS（1） |

- **不写 KEYOPT(3) 就是 0，需要 6 个实常数。**只写 `R,3,m` 时 MASSX=m、MASSY=MASSZ=0、惯量全 0，质量只在一个方向生效且不报错——这是最隐蔽的一类"结果偏小"。`apdl_lint.py` 对"缺 KEYOPT(3)"和"实常数个数不符"都判 ERROR。
- 2-D 选项（3/4）会丢掉 UZ 自由度；三维模型给索节点加质量时不要用。
- KEYOPT(1)=1 时可改成"体积 + 密度"形式（配 `DENS`），便于 `/ESHAPE` 显示；KEYOPT(2) 只影响单元坐标系初始取全局还是节点系。
- 质量单元挂在索节点上时会有附加转动惯量，对细长杆的摆动周期有影响；只关心平动时用不含转动惯量的选项并说明。
- 用 MASS21 叠加覆冰/金具质量时，务必单独核一次"模型总质量 = 结构自重 + 附加质量"，这是最容易漏的一项。

## 5. 初应力的三条路线

索结构必须先有预张力才不自松。三条路线按可控性排序：

**A. 降温法（推荐，物理清晰、易核对）**

```apdl
MP,ALPX,1,1.2E-5       ! 线膨胀系数
TREF,0
! 对索节点施加温度
CMSEL,S,CABLE_NODES
BF,ALL,TEMP,-DT        ! 负温差 → 收缩 → 张拉
ALLSEL
```

初始应变 `ε0 = ALPX·|ΔT|`，张力 `T = E·A·ε0`。优点：张力可反算、可核对；缺点：需要 `TREF` 与温度场一致，别处若也用温度载荷会耦合。

**B. `INISTATE`（直接给初始应力/应变场）**

```apdl
INISTATE,SET,ISTATE,,,SIG0,0,0     ! 视版本与单元支持情况
INISTATE,DEFINE,...
```

灵活但要逐个单元写，且不同单元对 `INISTATE` 的支持程度不同（壳/实体支持较好，索单元需实测）。必须回读校验：`INISTATE,WRITE` 后求解一次静力，看张力是否等于设定值。

**C. 找形/形态分析**

用 `NLGEOM,ON` 从近似几何出发，施加目标张力或目标垂度迭代（`*DO` 外层循环改几何，内层 `SOLVE`），收敛判据用垂度或张力误差。这条路线最贴近真实索网，也最耗时，只在 A/B 无法满足时使用。

**选取原则**：能反算出唯一张力的用 A；张力沿索变化（多跨、不等高）用 C；只做局部预压的用 B。

## 6. 常被忽略的单元级细节

- 壳单元的厚度在截面里，`R` 里再给一次是无效的；实体单元没有实常数。
- 单元坐标系（`ESYS`）影响各向异性材料方向与壳的法向，建完用 `/ESHAPE` 检查一遍法向是否一致。
- 二阶单元（`SOLID186`）在接触与塑性问题里更稳，但节点数翻倍；线性单元在弯曲主导问题里需要更密网格补偿。
- 同一模型中不同单元类型混用，节点自由度取并集：只要有一个梁单元连着，该节点就有转动自由度，必须给够约束。
