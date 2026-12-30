# 命令手册索引与已核对条文

## 这本手册是什么

`ansys-command-reference-r12.pdf` —— **ANSYS Command Reference, Release 12.0**（2009），1928 页。
逐条给命令的**参数位、默认值、Notes**，是本 skill 里每条命令行文的依据。

两条边界：

- **只收命令，不收单元细节**。单元 KEYOPT 选项、实常数顺序、`SMISC` 项编号在 **Element Reference** 里，这本查不到。凡涉及这些，正文已标注"查 Element Reference"，不要在这本里硬找、也不要凭记忆写编号。
- Release 12.0 之后的命令（如 `ELBOW290`、`PIPE289` 的新选项、部分 R19+ 语法）不在其中；新版特性以本机 ANSYS 安装目录的 Help 为准。

**页码换算：PDF 页 = 手册印刷页 + 8。**（已对 84 个条目逐一验证，偏移一致）

## 检索方式

```bash
pdftotext -layout ansys-command-reference-r12.pdf /tmp/m.txt
grep -n "^OUTRES, Item" /tmp/m.txt      # 命令条目的首行形如 "CMD, Arg, Arg"
sed -n '<行号>,+45p' /tmp/m.txt         # 参数说明 + Command Default + Notes
```

或直接跳到下表页码。条目结构固定：语法行 → 参数 → **Command Default** → Notes → Menu Paths。**先读 Command Default**，多数坑都在那一节。

## 页码表（PDF 页）

**会话与文件**

| 命令 | 页 | 命令 | 页 |
|---|---|---|---|
| `/CLEAR` | 273 | `RESUME` | 1421 |
| `/FILNAME` | 606 | `SAVE` | 1475 |
| `/CONFIG` | 307 | `*USE` | 1786 |
| `/OUTPUT` | 1176 | `*STATUS` | 1641 |
| `/NOPR` | 1103 | `/GOPR` | 781 |

**前处理与网格**

| 命令 | 页 | 命令 | 页 |
|---|---|---|---|
| `/PREP7` | 1330 | `LESIZE` | 920 |
| `ET` | 565 | `LMESH` | 934 |
| `KEYOPT` | 873 | `CM` / `CMSEL` | 277 / 291 |
| `R` | 1399 | `ESEL` / `NSEL` | 546 / 1113 |
| `MP` | 1034 | `ALLSEL` | 121 |
| `SECTYPE` / `SECDATA` | 1515 / 1481 | `N` | 1077 |
| `SECNUM` | 1505 | `E` | 429 |

**约束与加载**

| 命令 | 页 | 命令 | 页 |
|---|---|---|---|
| `D` | 353 | `BF` | 195 |
| `CP` / `CE` | 315 / 252 | `ACEL` | 105 |
| `SFBEAM` | 1549 | `TREF` | 1748 |
| `FDELE` | 597 | `IC` / `INISTATE` | 831 / 846 |

**求解控制**

| 命令 | 页 | 命令 | 页 |
|---|---|---|---|
| `/SOLU` | 1607 | `NEQIT` | 1083 |
| `ANTYPE` | 151 | `CNVTOL` | 300 |
| `NLGEOM` | 1091 | `LNSRCH` | 937 |
| `SSTIF` | 1635 | `PRED` | 1329 |
| `PSTRES` | 1384 | `TRNOPT` | 1751 |
| `NSUBST` | 1129 | `TIMINT` | 1727 |
| `DELTIM` | 374 | `ALPHAD` / `BETAD` | 122 / 195 |
| `TIME` | 1726 | `EQSLV` | 535 |
| `KBC` | 864 | `ARCLEN` | 159 |
| `AUTOTS` | 185 | `STABILIZE` | 1636 |
| `OUTRES` | 1177 | `NCNV` | 1079 |
| `SOLVE` | 1608 | `LSCLEAR` | 949 |

**单元生死**：`EKILL` 513 · `EALIVE` 429 · `ESTIF` 561

**后处理与参数化**

| 命令 | 页 | 命令 | 页 |
|---|---|---|---|
| `/POST1` / `/POST26` | 1319 | `*VWRITE` | 1887 |
| `SET` | 1534 | `*CFOPEN` | 263 |
| `*GET` | 719 | `*CFCLOS` | 262 |
| `ETABLE` | 566 | `*DO` | 409 |
| `PRETAB` | 1336 | `*ENDDO` | 527 |
| `PRNSOL` / `PRRSOL` | 1345 / 1353 | `*IF` | 837 |
| `FSUM` | 705 | `*DIM` | 387 |
| `NSOL` | 1123 | | |

## 已核对条文（原文与你原以为的可能不一样）

以下六条是逐字核对过的，**与本 skill 正文一致**；写报告引用默认值时应以此为据。

**1. `OUTRES` 的默认频率是 `LAST`**
> For static (ANTYPE,STATIC) or transient (ANTYPE,TRANS) analyses, the default is to write the specified solution results item for the last substep of each load step.

即：静力和瞬态默认**只存每个载荷步最后一个子步**。所以做瞬态必须显式 `OUTRES,ALL,ALL`，否则事后没有时程。（p.1171）

**2. `EKILL` 同时移出刚度、载荷和质量**
> A deactivated element remains in the model but contributes a near-zero stiffness (or conductivity, etc.) value (ESTIF) to the overall matrix. Any solution-dependent state variables (such as stress, plastic strain, creep strain, etc.) are set to zero. **Deactivated elements contribute nothing to the overall mass (or capacitance, etc.) matrix.**

同页还写：
> ANSYS recommends using element deactivation/reactivation (EKILL/EALIVE) for linear elastic materials only.

推论：杀单元后，若重量是用节点力施加的，节点力不会自动消失——必须手动删；若用 `MASS21`，必须连质量单元一起杀。质量不会"残留一半"，但**你的计重方式决定了它会不会重复计**。（p.505）

**3. `ESTIF` 默认 1.0E-6**
> Stiffness matrix multiplier for deactivated elements (defaults to 1.0E-6).

不要设 0：残留刚度正是避免孤立节点零主元的原因。（p.553）

**4. `KBC` 在瞬态里默认就是阶跃**
> When SOLCONTROL is ON, ... It performs stepped loading if ANTYPE,TRANS and TIMINT,ON. (In a transient analysis, TIMINT,ON is the default.)

所以卸载场景的默认行为已经是阶跃；风险来自**显式写 `KBC,0`** 或 **`SOLCONTROL,OFF`**（后者对所有瞬态/非线性都用斜坡）。另有两句要注意：
> Irrespective of the KBC setting, loads are usually step-removed.

即"删载荷"本身是阶跃的，只有"把值改小"才受 `KBC` 控制；还有：
> If you run an analysis with SOLCONTROL,ON, but do not issue the KBC command, ... The program-chosen option will be recorded on the load step files as KBC,-1.

所以事后在 load step 文件里看到 `KBC=-1` 不是错误，是"程序自选"。（p.856）

**5. `*DO` 允许非整数（但会害你）**
> Negative increments and non-integer numbers are allowed.

所以"上限写浮点会被静默截断"这句话是错的——手册允许，循环停在不超过上限的值。真正的坑是**增量非整数**：循环变量取 1、1.5、2……拿它当节点号/单元号时编号被截断、实体重复覆盖，且不报错。另有一条实用提醒：
> Printout is automatically suppressed on all loops after the first (include a /GOPR command to restore the printout).

循环体内默认不回显，调试时加 `/GOPR`，否则看到的是第一轮的结果。（p.401）

**6. `*VWRITE` 的字符段最长 8 个字符**
> Alphanumeric strings are limited to a maximum of 8 characters for any field (A8) using the Fortran format. Use the "C" format for string arrays larger than 8 characters.

同一节还有：最多 19 个参数；格式串必须紧跟命令的下一行、以 `(` 开头、不超过 80 字符；输出行不超过 128 字符；`I` 与表控格式不可用。表头字段名控制在 8 字符内（`TIME_s`、`UY_MID_m`），或用 C 格式 `%C`。（p.1879）

**7. `/CLEAR` 会删掉全部参数**
> The command deletes all parameters including the looping parameter for do-loops.

`NOSTART` 只表示"不重读 start120.ans"，**不代表保留参数**。要在 `/CLEAR` 前后保住参数，应先 `PARSAV` 再 `PARRES`；`/CLEAR` 也不能出现在 `*DO` 里，循环变量会被清掉。同理 `/CLEAR` 只允许在 Begin 层使用，且不能用 `$` 与其他命令堆在同一行。（p.265）

**附：`*CFOPEN` 不给扩展名不会自动变 `.csv`**
> The extension defaults to CMD if Fname is blank.

只有 `Fname` 为空时才默认 `CMD`；给了文件名但不给扩展名，得到的是一个无后缀文件。必须写 `*CFOPEN,fname,CSV`。（p.255）

**8. `RESUME` 只保证恢复标量参数**
> NOPAR = 0: All data in the database, including the scalar parameters, are replaced with the data saved on File.DB (default).

数组参数不在保证范围内（手册另注：设 NOPAR=1 时数组参数可能被赋成任意值）。跨宏传数组用 `PARSAV/PARRES`。（p.1413）

## 本手册查不到、要另找依据的内容

| 内容 | 去哪查 |
|---|---|
| LINK180 受拉专用选项的 KEYOPT 编号 | Element Reference: LINK180 |
| BEAM188 形函数阶次的 KEYOPT 编号 | Element Reference: BEAM188 |
| MASS21 是否含转动惯量的 KEYOPT 与实常数个数 | Element Reference: MASS21 |
| `SMISC`/`NMISC` 项编号（如索轴力） | Element Reference 每单元的 "Element Output Definitions" |
| 收敛准则的理论背景、时间积分算法 | Theory Reference |
| 单元公式、剪切修正、锁定 | Element Reference 开头的单元说明 |
