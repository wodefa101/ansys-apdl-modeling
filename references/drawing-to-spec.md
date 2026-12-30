# 图纸 → 规格：`derive_spec.py` 与参数卡

图纸给的是**导线参数表 + 气象条件 + 杆塔明细表**，不是垂度和初张力。从前者到 `spec.json` 中间有一条链：
定控制工况 → 解状态方程 → 出张力 → 出各档垂度 → 换算等效降温。每个环节都能抄错，抄错了在 ANSYS 里不报错。
`derive_spec.py` 把这条链固定成程序，输出 `spec.json` 与推导台账 `derivation.md`。

## 什么时候用它

| 手上有什么 | 走法 |
|---|---|
| 导线型号/截面积/Tp/安全系数/档距/气象条件 | `derive_spec.py`（本页）→ `spec.json` → 五道门 |
| 已经知道垂度或初张力 | 直接写 `spec.json`，看 `spec-schema.md` |
| 只有图，参数要读 | 先 `assets/brief_template.md` + `brief_lint.py`，再回到本页 |

## 参数卡字段（`assets/cards/liupanshui_n1n4.json` 是填好的实例）

```json
{
  "name": "n1n4",
  "conductor": {"area_mm2": 531.37, "d_mm": 29.1, "mass_kg_per_m": 1.857,
                "E_MPa": 65170, "alpha_per_C": 2.05e-5, "Tp_N": 223031.5,
                "safety_factor": 2.6, "source": "导线力学特性表 D01-06"},
  "line": {"air_rho": 1.225, "Cd": 1.2, "ice_rho_kg_m3": 900},
  "conditions": [
    {"name": "最低温", "t_C": -20, "wind_mps": 0,  "ice_mm": 0},
    {"name": "最大风", "t_C": -5,  "wind_mps": 31, "ice_mm": 0},
    {"name": "覆冰",   "t_C": -5,  "wind_mps": 15, "ice_mm": 40},
    {"name": "最高温", "t_C": 40,  "wind_mps": 0,  "ice_mm": 0}
  ],
  "spans_m": [186, 396, 228],
  "towers": [
    {"id": "N1", "ground_m": 2511.9, "call_height_m": 38.0,
     "call_height_state": "INFERRED", "call_height_source": "塔型后缀 38",
     "angle_deg": 0.0, "call_height_confirmed": true}
  ],
  "line_azimuth_deg": 0.0,
  "insulators": [{"support": 1, "length_m": 6.582, "area_m2": 1.2e-3}],
  "dx_m": 0.5, "damping_alpha": 0.05,
  "analysis": {"type": "transient", "t_end": 6.0, "dt": 0.001,
               "unload": {"auto": {"span_index": 1, "length_m": 15.0}}},
  "drawing_checks": {"representative_span_m": 315.0,
                     "vertical_span_m": [-3, 100, 357, 398, 19],
                     "f100": {"t_C": -5, "value_m": 1.047}}
}
```

要点：

- `conditions` 要**全**（最低温、最大风、覆冰、最高温、安装、内外过电压…）。少一个极端工况，控制条件就可能判错。
- `towers` 每基给 `ground_m`（地面/桩位高程）与 `call_height_m`（呼高），挂点 = 两者相加。
  `call_height_state` 如实写：塔型后缀推得就写 `INFERRED`，明细表呼高列读的就写 `EXPLICIT`。
- `insulators[].support` 用支点索引（0 起），比坐标稳。
- `analysis.unload.auto` 只写"哪一跨、多长"，脚本自己算 s 区间；要精确控制就用 `s_from/s_to`。
- `drawing_checks` 全是可选的，但**建议都填**——这是唯一能发现"图读错了"的机械手段。

## 推导链（脚本内部，全部经典公式，无拟合参数）

1. 单位荷载：\(w_1=m g\)，\(w_2=\rho_{ice}g\frac{\pi}{4}[(d+2b)^2-d^2]\)，\(w_w=\frac12\rho_{air}C_d d v^2\)，\(w=\sqrt{(w_1+w_2)^2+w_w^2}\)；比载 \(\gamma=w/A\)。
2. 控制工况：设某工况达到许用应力 \(\sigma_{max}=T_p/(nA)\)，用状态方程
   \(\sigma-\frac{E\gamma^2L^2}{24\sigma^2}=\sigma_0-\frac{E\gamma_0^2L^2}{24\sigma_0^2}-\alpha E(t-t_0)\)
   解出其余工况在代表档距 \(L_r=\sqrt{\sum L^3/\sum L}\) 处的应力；只有"其余全都 ≤ σ_max"的那个工况才是控制工况。
   这等价于临界档距法，但不用先给工况排序，也不会把顺序搞反。
3. 张力与垂度：\(H=\sigma_{max}A\)，斜抛物线竖直弧垂 \(f=wL^2/(8H\cos\beta)\)，\(\cos\beta=L/\sqrt{L^2+\Delta y^2}\)。
4. 等效降温：\(\Delta T=H/(EA\alpha)\)。这是降温法载体的换算，**不是真实温差**。
5. 覆冰线质量：\(m_{ice}=w_2/g\)。

## 对账（`drawing_checks`）

| 项 | 容差 | 超差说明什么 |
|---|---|---|
| 代表档距 \(L_r\) vs 图面 | 1% | 档距读数错（最强的一条，先看这个） |
| 垂直档距 \(l_v\) vs 图面 | 8% | 呼高或地面高程读错；脚本会顺手反算"该多高才对"，只作诊断 |
| 百米弧垂 \(f_{100}\) vs 架线表 | 8% | 多半是初伸长口径：架线表常按降温 20 K 计初伸长，比满应力算的小 ~5% |

垂直档距公式 \(l_v=\frac{l_1+l_2}{2}+\frac{H}{w}\left(\frac{h_k-h_{k-1}}{l_1}+\frac{h_k-h_{k+1}}{l_2}\right)\)，
耐张端只挂一档，口径不同，不参与对账。

## 初伸长

架线表的弧垂是按"降温 20 K 补偿初伸长"算的（比长期蠕变后的松弛量），而结构动力分析要的是**满应力覆冰工况**的几何。
两者差 5% 左右，这是口径差，不是读错。要按架线表口径出图：

```bash
python3 derive_spec.py card.json -o run/x --with-creep 20   # ΔT 里另加 20 K，台账里分开记
```

默认不加（动力分析用）。`derivation.md` 会把两个数都写出来。

## 与五态的关系

脚本自动给每个派生量标 `DERIVED` 并写算式；`dx`、阻尼、`t_end`、串等效截面积标 `ASSUMED` 且 `confirmed:true`（工程惯例）；
`supports_y` 标 `DERIVED`，但 `confirmed` 跟随卡片里 `call_height_confirmed`——**没核过呼高就不要置 true**，否则 `gen --strict` 会放行一个没确认的挂点。
呼高未确认时脚本会在控制台和台账里各列一条"待确认"。

## 常见坑

- 图上同时有"档间距"和"档距"两列且数值不同：先用水平档距列交叉校验（`(l_前+l_后)/2` 应等于水平档距），再定用哪列。
- 图纸是扫描件没有文字层：`pymupdf` 取文本返回 0 字符，必须高 dpi 渲染后目视读；读到的每个数都要有 locator（图号 + 哪一列）。
- 仰角/俯角、转角桩的度分秒：`2°45′52″` = 2.766°，别直接写 2.75。
- 覆冰 40 mm 时冰重常是导线自重的 3~5 倍，`model_check` 会告警——重冰区就是这样，写下理由，别去改冰厚。
