# 门 2：任务书 → 规格

**输入**：已通过的 `<case>_brief.md`
**输出**：`spec.json`（每个数带 state / source）+ `gen_apdl.py --strict` 通过

## 映射

| brief | spec 字段 | 注意 |
|---|---|---|
| 档距 | `geometry.spans` | 连续索按跨依次列，单位 m |
| 垂度 | `geometry.sag` | 是**相对弦线**的垂度；多跨必须满足 f∝L²（同 H 同 w） |
| 挂点高程 | `geometry.supports_y` | 个数 = 跨数 + 1 |
| 单元长 | `geometry.dx` | 取档距的 1/400～1/600，且能整除档距 |
| 材料 | `material.*` | SI：Pa、kg/m³、1/K、m² |
| 初张力 | `initial_tension.dT` | 由 H=wL²/(8f) 反算 ΔT=H/(EAα)，`model_check.py` 会打印该值 |
| 覆冰 | `ice.kg_per_m` | 等效线质量，不是冰厚 |
| 卸载带 | `analysis.unload.x_from/x_to` | 按 X 坐标切，覆盖整个带内所有冰质量单元 |
| 串 | `insulators[]` | `x` 必须在支点；`length` 是串长 |

## 写法（出处是硬要求）

```json
"spans": [{"value": 235.0, "unit": "m", "state": "GIVEN",
           "source": "图1 标注", "locator": "图1 尺寸链①"}]
```

- `GIVEN` 图上明确；`DERIVED` 由 GIVEN 算出（`source` 写算式）；`ASSUMED` 必须 `"confirmed": true` 才算过门；`UNKNOWN` 一律拒绝。
- 裸数字能跑，但会被记成 `UNMARKED`，`--strict` 下拒绝。

## 检查点

```bash
python3 scripts/model_check.py spec.json           # FAIL 必须为 0
python3 scripts/gen_apdl.py spec.json -o run/<case> --strict --check
```

`model_check` 的重点不是"能不能跑"，是它替你抓到的四类矛盾：
1. 量级哨兵（E/rho/area 单位混用）
2. 多跨垂度比不等于跨长比平方（连续索不成立）
3. `ΔT` 与几何垂度不自洽（静力会偏离目标垂度）
4. 串位不在支点

## 卡住转哪

- FAIL "多跨垂度比" → 要么改 f，要么把中间支点改成"断开的两根索"（生成器不支持断开，需手改 01）
- WARN "初始张力不自洽" → 用打印的 `需 ΔT≈` 值，或改 `INISTATE` 直接给应变（超规格）
- 需要斜拉/横担/塔身 → `references/spec-schema.md` §"规格外怎么手改"
