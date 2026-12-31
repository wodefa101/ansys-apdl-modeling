# 外部审查的逐条结论（v2.5.0，2026-12-31）

对象：一份针对 `ansys-apdl-modeling.bundle`（早期交付物）的 14 节审查报告。
原则：**文档设计合理 / 代码实现可用 / ANSYS 实际求解验证通过**是三个独立结论，不互相替代。
下表每条都对着 2.5.0 的源码与实跑结果核过；标"成立"的都给复现命令。

## 一、结论汇总

| # | 审查指控 | 复核结论 | 2.5.0 处置 |
|---|---|---|---|
| 1 | 多跨生成器漏建"支点→第二跨首节点"单元，导线被拆成 2 个连通分量 | **成立，且是最严重缺陷**。实测 235+300 m、dx=0.5：节点 1071、单元 1069（应 1070）、分量 [471, 600]，中间支点导线单元数=1 | 已修：`own = [nodes[first_new-1]] + nodes[first_new:]`；回归 R19 守着（含"删掉该单元必须变成 2 分量"的敏感性反例） |
| 2 | 悬垂串缺 `MAT,2`，串沿用材料 1 | **成立**。`SECNUM,2` 只换截面不换材料 | 已修：串单元前显式 `MAT,2`、后 `MAT,1`；回归 R20 检查两者的相对位置 |
| 3 | `W_TOTAL` 未计串自重，与 `MP,DENS,2`+`ACEL` 矛盾 | **成立** | 已修：新增 `W_STRING`，`W_TOTAL = W_CABLE + W_ICE + W_STRING`；R20 核对四项自洽。串质量可用 `insulators[].mass_kg` 反算等效密度，未给时按 7850 记账为 ASSUMED |
| 4 | 覆冰质量：中间支点只给半份、用名义 `dx` 而非实长 | **成立**（两跨算例理论 2193.5 kg vs 实得 2192.475 kg） | 已修：`node_control_mass()` 按"相邻单元实长/2"分配，Σm=μ·L_cable 严格守恒（R19/R20 双查，误差阈 1e-6 相对） |
| 5 | `--strict` 不拦缺材料/缺初张力，默认值不进台账 | **成立**。删光 material 与 initial_tension 后 `--strict` 仍 rc=0，台账只有 1 行 | 已修：默认值一律经 `_dflt()` 写 ASSUMED 台账；关键项（E/ρ/α/area/sag/dT/冰/阻尼/分析类型）在 strict 下拒收，非受力项（dx/nu/输出间隔/名称/直线段方位）仅记账放行（R21） |
| 6 | `model_check` 缺省 dT=0 与 `gen_apdl` 缺省 25 K 不一致 | **成立** | 已统一为 0（不预张），并写进台账 |
| 7 | `unload.target="typo"` 静默落到 `E_CABLE` | **成立，且危险** | 已修：`assert_target()` 白名单 + `check_unload()` 拒未知字段（`x_from/x_to` 仍接受但告警）+ 区间 `0≤s_from<s_to≤Ltotal`（R22） |
| 8 | 模型名可注入 APDL（`bad\n/EXIT,NOSAVE`） | **成立** | 已修：`^[A-Za-z0-9_]{1,40}$` 白名单；注释类文本走 `cmt()` 去换行。R22 验证注入规格不落盘任何宏 |
| 9 | `run_ansys.py` 无日志、无结果仍标 `COMPLETED` | **成立**。用一个只 `exit 0` 的假求解器复现 | 已修：要求日志存在且非空 + 本次至少新生成一个 `.rst/.db/.csv`，否则 `FAILED` 并列出原因；旧 CSV 未更新也点名；新增 `--timeout`（超时记 `TIMEOUT`）。R23 双测（假求解器→FAILED、真产出→COMPLETED） |
| 10 | 空 CSV（只有表头）能通过 `csv_selfcheck` | **成立** | 已修：0 数据行硬错误；另加 NaN/Inf、时间列首值必须为 0、`--expect-t-end`（R24） |
| 11 | `model_check` 不查拓扑/NaN/重复 check id | **成立**（拓扑部分） | 已修：新增拓扑三项（连通分量、单元数=节点数−1、中间支点连接）、覆冰质量守恒、串质量口径；check id 重名自动加 `-2/-3` |
| 12 | `spec2model` 与生成器两套口径 | **成立** | 已修：`spec2model` 改用同一个 `node_control_mass()`，并加 TCP-01…03 拓扑/引用检查；新增 `crosscheck_l1l2.py` 逐节点/单元/质量/材料对拍（R25，负例改 1 mm 必须失败） |
| 13 | `model.json` 不是唯一数据源，`gen_apdl` 直接读 spec | **成立**（架构问题） | **未做重写**。2.5.0 只做到"两套数据由机器对拍证明一致"；把生成器改成只吃 L1 属结构改造，见下"未修项" |
| 14 | `ansys222` 是 2022 R2、2022 R1 应为 221，默认值写死 ansys222 | 版本编码事实**正确**；"默认值写死"**不成立**。2.1.0 起 `find_mapdl()` 跨平台探测、取最大版本、`-p` 透传，manifest 记 `mapdl_exe`/`mapdl_version_token`，代码里没有 `default="ansys222"`（只有 docstring 的示例命令行出现过该字符串） | 无需改；README 已写明"不猜版本号含义，只回报原始 token" |
| 15 | `brief_lint.py` 标题正则灾难性回溯，单模板 2.4 s | **不成立**（报告自己在第二节撤回了） | 实测 0.057 s（同一模板）。不改代码，避免为不存在的缺陷引入风险 |
| 16 | `brief_lint` 统计全文 GIVEN、UNKNOWN 只数文字 | **部分成立**（属"检查强度不足"，非错误结论） | 未改，登记为已知局限 |
| 17 | `apdl_lint` 只是文本规则、不能验语义 | **成立**（性质如此） | 文档已声明；语义验证靠真 MAPDL + 门 4/5，不做假的"语义检查" |
| 18 | `gen_apdl` 不清理旧瞬态宏、`output.fields`/`initial_tension.method` 未真正分支 | **基本成立**：`initial_tension.method` 早已参与分支；换类型时旧 `03_transient.mac` 确实残留；`output.fields` 写了也不起作用 | 2.5.1 已修：受管文件名之外不动，本次不生成的旧宏删除；`output.fields` 按点名筛列、错名报错（R26） |

## 二、对已交付结果的影响（必须知道）

拓扑缺陷不是"新版本才有"：2.2.0 起的**所有多跨算例**都少建了每个中间支点后的第一个单元。
受影响的历史产物包括六盘水 N1–N4 三跨模型包（2.3.0/2.4.0 生成）。
2.5.0 已用修好的生成器重跑 N1–N4，单元数由 1618 变 1620、W_STRING 进入总重。
**用户自己课题的 ANSYS 程序（`D:\ANSYS_Work\apdl\yanhua\` 下的 V4 主程序）不经过本仓库生成器，不受此缺陷影响。**

## 三、仍未修（如实列出，不当成已完成）

1. **生成器不吃 L1**：`gen_apdl` 仍以 spec 为输入；`crosscheck_l1l2` 只是事后对拍，不是单一数据源。
2. **无真 MAPDL 端到端验证**：R09 仍 SKIP。2.5.0 的全部结论停在"代码实现可用 + 机器判据通过"，
   没有一条是"ANSYS 实际求解验证通过"。
3. **R05（预应力模态）、R07（规定脱冰更新）** 在验收矩阵里登记，仍未自动化执行。
4. ~~`gen_apdl` 不清理旧瞬态宏；`output.fields` 未真正控制输出列~~ → 2.5.1 已修。
5. **`brief_lint` 只做文本级检查**：全文计数 GIVEN，不保证每条未知项都有对应问题。
6. **`APDL_LINT` 不做语义检查**：抓不到"命令合法但力学错"的问题（这类只能靠门 2/4 的物理判据）。
7. **单元能力仍限索体系**：BEAM188/桁架/板壳/实体不在本仓库生成范围内，与 README 的"未支持范围"一致。

## 四、复现命令（核审查结论用）

```bash
# 1 拓扑（修前会得到 components=2 / elems=1069）
python3 -c "import sys;sys.path.insert(0,'scripts');
from gen_apdl import load_spec,build_geometry;n,e,s,t=build_geometry(load_spec('assets/specs/two_span_insulator_ice.json'));
print(len(n),len(e),s)"

# 2 缺参数 + strict
printf '{"name":"minimal","geometry":{"spans":[{"value":200,"state":"GIVEN","source":"t"}]}}' > /tmp/min.json
python3 scripts/gen_apdl.py /tmp/min.json -o /tmp/minrun --strict   # 必须失败并列出 ASSUMED

# 3 假求解器
printf '#!/bin/sh\nexit 0\n' > /tmp/ansys999 && chmod +x /tmp/ansys999
python3 scripts/run_ansys.py <任何 run.mac> --exe /tmp/ansys999      # 必须 FAILED

# 4 全量回归
python3 tests/run_regression.py                                      # 基线 FAIL 0 / PASS 21 / SKIP 3
```

---

## 第二轮外部审查（2026-12-31，2.6.1）逐条处置

审查方式：审查者在真机跑脚本、读源码，不采信 README 自述。以下每条都给了"是否成立 / 怎么改 / 谁守着"。

| # | 审查结论 | 成立？ | 处置 | 回归 |
|---|---|---|---|---|
| 1 | 至今无一次真 MAPDL 端到端验证，最易错处（SECTYPE/SECDATA、KEYOPT、EKILL 质量）只有抄手册的依据 | **成立** | 本机无 ANSYS，无法补；`references/general-structures.md` 新增"真 MAPDL 冒烟"节，给三个算例的期望值与判据 | R09 仍 SKIP（如实） |
| 2 | Windows 上回归直接崩：R23 用 `#!/bin/sh`，`run_ansys` 不接 `OSError` → 无清单退出 | **成立** | 捕 `OSError` 记 `FAILED` 并写清单；R23 非 POSIX 显式 SKIP；新增 R30 用垃圾二进制复现同一分支 | R30、R23 |
| 3 | 输入矛盾不阻断：反算呼高差 8.60%/6.47% 只是 `[INFO]`，rc=0 照常出 spec | **成立** | `>5%` 提为 `BLOCK`，写 `spec.json.blocked`、rc=2；`model_check` 变门 2 BLOCK；`gen --strict` 拒生成 | R33 |
| 4 | `--validate` 无 `jsonschema` 时静默跳过，门 3 却写"schema 通过" | **成立** | 退回内置 `mini_validate` 并明示"未用 jsonschema"、写 `_validated_by`；负例被抓 | R34 |
| 5 | UTF-8 BOM 直接 traceback | **成立** | 全部读取改 `utf-8-sig`；坏 JSON 给行号列号 | R31 |
| 6 | `.mac` 中文注释不可控，lint 只 WARN，无 `--ascii` 开关 | **成立** | 加 `--ascii`（丢注释、保数据），实测 6 个宏非 ASCII 行 0、lint 0 ERROR 0 WARN | 手工核（`/tmp/ascii1`） |
| 7 | ASCII 路径门禁滞后到求解前 | **成立** | `gen_apdl`/`gen_frame`/`derive_spec` 生成阶段即拒，`--allow-non-ascii` 显式放行 | R32 |
| 8 | 架构双源（`gen_apdl` 读 spec、`model.json` 旁路） | **成立，未改** | 工作量大且会动数据流，仍靠 `crosscheck_l1l2` 对拍 | R25 |
| 9 | `apdl_lint` 只是文本规则、`brief_lint` 全文计数 | 成立，设计如此 | 未改；物理判据靠门 4/5 | — |
| 10 | 通用链证据链更弱（仅静力、荷载 3 类、无五态台账） | **成立** | 未改（属能力范围而非缺陷），已在 `general-structures.md`"边界"逐条写明 | — |
| 11 | 无 CI / 无自更新 | 成立 | 未改；回归脚本可挂 CI，仓库无 workflow | — |
| 12 | 文档全是 `python3`，本机只有 `python` | 成立 | README/SKILL.md 补"Windows 用 `python`/`py -3`" | — |

审查确认做得对的地方（确定性输出、18 条复核与"仍未修"单列、`--strict` 与假求解器判定、异常输入友好、
解析解可复现、防注入）本轮未回退，`FAIL 0 / PASS 30 / SKIP 1` 可复算。
