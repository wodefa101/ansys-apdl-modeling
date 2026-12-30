# 门 5：动力门

**输入**：静力通过的模型
**输出**：`out_time.csv`（时间列单调、行数=子步数）+ 卸载质量对账

## 步骤

1. `03_transient.mac` 已含：`ANTYPE,4` + `TRNOPT,FULL` + 第 0 步只传初始条件 + 卸载 + `OUTRES,ALL,ALL` + 等步长循环。
2. 跑完先看 CSV，再看曲线：

```bash
python3 scripts/csv_selfcheck.py run/<case>/out_time.csv --time TIME_s \
        --field UY_MID_m --field RF_X1_N --field RF_SY_N
python3 scripts/check_results.py run/<case>                 # 帧数/质量守恒/垂度/NaN
python3 scripts/post_metrics.py run/<case>/out_time.csv --alpha 0.05   # J_s/J_d/K_d/T_d/ζ/H_min
```

`post_metrics` 的口径写死在脚本里：`J_s=u_post−u_pre`、`J_d=u_max−u_post`、`K_d=J_d/J_s`、
`T_d` 取卸载后过平衡点同向穿越间隔中位数、`ζ=α/√(α²+(4π/T_d)²)`，每个字段标 `RAW/CALC/FIT`，
二次分析不写成"模型算出来的"。

## 判据

| 项 | 判据 | 不过说明什么 |
|---|---|---|
| 初始态 | t=0 位移 = 静力终态（差 <1e-6） | 初始条件没继承，或第 0 步 `TIMINT` 没关 |
| 质量守恒 | 静力总重 − 被杀单元重量 = 瞬态首步总重 | `EKILL` 杀的不是你以为的单元，或节点力没清 |
| CSV 行数 | = `SOL_NST` + 1 | `OUTRES` 没开、`SET,NEXT` 提前到底 |
| 时间列 | 严格递增、等间距 | 开了 `AUTOTS` 或 `DT` 被自动调整 |
| 首峰时刻 | 与理论周期同量级（单跨 1/4 周期左右） | 阻尼或边界错 |

## 卡住转哪

- 只有最后一行 → `OUTRES` 丢了，回门 3 重新生成
- 首峰前有异常尖峰 → 大概率是卸载映射（区段与节点重叠）问题，看被杀的单元坐标范围
- 振幅随时间衰减过快/过慢 → `ALPHAD` 与阻尼比口径，见 `references/cable-structure.md`
