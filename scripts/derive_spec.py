#!/usr/bin/env python3
"""derive_spec.py —— 由"导线参数卡 + 杆塔串"推出 spec.json 与推导台账。

为什么要有这一步：图纸给的是导线参数表、气象条件、杆塔明细表，不是垂度和初张力。
人手从"Tp/n"推到"各档垂度"，中间要做控制条件判定、解状态方程、算 1/cosβ 修正，
每跳一步都可能抄错一个数，而且抄错了没人看得出来。这里把这条链固定成程序。

输入：card.json（字段见 references/drawing-to-spec.md）
输出：
    spec.json        可直接喂 gen_apdl.py 的规格（每个数带五态与推导式）
    derivation.md    推导台账：单位荷载、控制条件判定表、各档垂度、ΔT、对账结果
    控制台           关键量 + 图纸对账偏差 + 告警

原理（全部是经典架空线公式，不含任何拟合参数）：
    单位荷载   w1 = m·g（自重）、w2 = ρ_ice·g·π/4·((d+2b)²−d²)（冰）、
               ww = ½·ρ_air·Cd·d·v²（风）、w = hypot(w1+w2, ww)
    比载       γ = w/A
    状态方程   σ − E·γ²L²/(24σ²) = σ₀ − E·γ₀²L²/(24σ₀²) − αE(t − t₀)
    控制条件   穷举：设某工况达到许用应力 σ_max = Tp/(n·A)，解出其余工况的 σ，
               若都 ≤ σ_max 则该工况为控制工况（等价于临界档距法，但不用先排序）
    弧垂       斜抛物线竖直弧垂 f = w·L²/(8·H·cosβ)，β 为挂点高差角
    初张力     ΔT = H/(E·A·α)（降温法载体的换算，不是真实温差）

用法:
    python3 derive_spec.py card.json -o run/n1n4
    python3 derive_spec.py card.json -o run/n1n4 --with-creep 20   # 架线表口径：另加 20 K 补偿初伸长
"""
import argparse
import json
import math
from pathlib import Path

G = 9.80665


# ---------------------------------------------------------------- 小工具
def raw(x, default=None):
    """兼容 {"value":..} 与裸值。"""
    if isinstance(x, dict):
        return x.get("value", default)
    return default if x is None else x


def mark(v, state, source, unit="", locator="", rationale="", impact="", confirmed=False):
    d = {"value": v, "state": state, "source": source}
    if unit:
        d["unit"] = unit
    if locator:
        d["locator"] = locator
    if rationale:
        d["rationale"] = rationale
    if impact:
        d["impact_if_wrong"] = impact
    if confirmed:
        d["confirmed"] = True
    return d


def sgn_fmt(v):
    return f"{v:+.4g}"


# ---------------------------------------------------------------- 力学
def state_solve(sig0, gam0, t0, gam, t, L, E, alpha):
    """由已知状态 (σ₀,γ₀,t₀) 解新状态 (γ,t) 的应力。状态方程单调，二分即收敛。"""
    C = sig0 - E * gam0 ** 2 * L ** 2 / (24.0 * sig0 ** 2) - alpha * E * (t - t0)

    def f(s):
        return s - E * gam ** 2 * L ** 2 / (24.0 * s ** 2) - C

    lo, hi = 1.0e3, 1.0e10
    while f(lo) > 0:
        lo *= 0.5
        if lo < 1e-3:
            return float("nan")
    while f(hi) < 0:
        hi *= 2.0
        if hi > 1e13:
            return float("nan")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(mid) > 0:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-6:
            break
    return 0.5 * (lo + hi)


def unit_loads(cond, m_self, d_m, A_m2, rho_air, Cd, rho_ice):
    """返回 (w 合, w 竖, w 风, 冰 kg/m, 冰厚 m)。"""
    w_self = m_self * G
    b = float(cond.get("ice_mm", 0.0)) / 1000.0
    w_ice = rho_ice * G * math.pi / 4.0 * ((d_m + 2 * b) ** 2 - d_m ** 2) if b > 0 else 0.0
    v = float(cond.get("wind_mps", 0.0))
    w_wind = 0.5 * rho_air * Cd * d_m * v ** 2
    w_v = w_self + w_ice
    w = math.hypot(w_v, w_wind)
    return w, w_v, w_wind, (w_ice / G if w_ice else 0.0), b


# ---------------------------------------------------------------- 主流程
def run(card):
    cond_in = card["conductor"]
    A_mm2 = float(raw(cond_in["area_mm2"]))
    d_mm = float(raw(cond_in["d_mm"]))
    m_self = float(raw(cond_in["mass_kg_per_m"]))
    E_MPa = float(raw(cond_in["E_MPa"]))
    alpha = float(raw(cond_in["alpha_per_C"]))
    Tp = float(raw(cond_in["Tp_N"]))
    n_safe = float(raw(cond_in.get("safety_factor", 2.5)))
    csrc = cond_in.get("source", "导线参数表")
    cloc = cond_in.get("locator", "")

    A_m2 = A_mm2 * 1e-6
    d_m = d_mm / 1000.0
    E = E_MPa * 1e6
    line = card.get("line", {}) or {}
    rho_air = float(raw(line.get("air_rho", 1.225)))
    Cd = float(raw(line.get("Cd", 1.2)))
    rho_ice = float(raw(line.get("ice_rho_kg_m3", 900.0)))

    towers = card["towers"]
    spans = [float(raw(s)) for s in card["spans_m"]]
    if len(towers) != len(spans) + 1:
        raise SystemExit(f"towers 数 {len(towers)} ≠ spans 数 {len(spans)} + 1")
    span_src = card.get("spans_source", "杆塔明细表档距列")

    # ---- 挂点高程
    ys, warn = [], []
    for k, tw in enumerate(towers):
        g_ = float(raw(tw["ground_m"]))
        ch = float(raw(tw["call_height_m"]))
        st = tw.get("call_height_state", "INFERRED")
        ys.append(g_ + ch)
        if tw.get("note"):
            warn.append(f"{tw.get('id', k)}：{tw['note']}")
        if st in ("INFERRED", "ASSUMED") and not tw.get("call_height_confirmed", False):
            warn.append(f"{tw.get('id', k)}：呼高 {ch:g} m 由 {tw.get('call_height_source', '塔型后缀')} 推得，"
                        f"未确认（错了挂点跟着错 {ch:g} m 量级）")

    # ---- 单位荷载与控制条件
    conds = card["conditions"]
    sig_max = Tp / n_safe / A_m2           # Pa
    tab, gams, ts, ws = [], [], [], []
    for c in conds:
        w, w_v, w_w, m_ice, b = unit_loads(c, m_self, d_m, A_m2, rho_air, Cd, rho_ice)
        gam = w / A_m2
        tab.append(dict(name=c["name"], t=float(c["t_C"]), v=float(c.get("wind_mps", 0.0)),
                        b=b, w=w, w_v=w_v, w_w=w_w, g=G, m_ice=m_ice, gam=gam))
        gams.append(gam); ts.append(float(c["t_C"])); ws.append(w)

    # 代表档距
    Lr = math.sqrt(sum(L ** 3 for L in spans) / sum(spans))

    # 穷举控制工况
    feasible = []
    for i, c in enumerate(tab):
        worst, worst_name = 0.0, ""
        ok = True
        for j, c2 in enumerate(tab):
            if i == j:
                continue
            s = state_solve(sig_max, c["gam"], c["t"], c2["gam"], c2["t"], Lr, E, alpha)
            if s > worst:
                worst, worst_name = s, c2["name"]
            if s > sig_max * (1 + 1e-6):
                ok = False
        if ok:
            feasible.append(i)
    if not feasible:
        best = min(range(len(tab)),
                   key=lambda i: max(state_solve(sig_max, tab[i]["gam"], tab[i]["t"],
                                                 tab[j]["gam"], tab[j]["t"], Lr, E, alpha)
                                     for j in range(len(tab)) if j != i))
        raise SystemExit(
            f"没有任何工况能在代表档距 {Lr:.1f} m 下同时满足许用应力 {sig_max/1e6:.1f} MPa："
            f"最接近的是「{tab[best]['name']}」。检查安全系数、档距或气象条件。")
    gov = feasible[0]
    CG = tab[gov]
    if len(feasible) > 1:
        warn.append("多个工况同时可行（" + "、".join(tab[i]["name"] for i in feasible)
                    + "），已取第一个；说明贴近临界档距，判定对参数敏感")

    H = sig_max * A_m2
    w_gov, wv_gov = CG["w"], CG["w_v"]
    m_ice = CG["m_ice"]

    # ---- 各档竖直弧垂（斜抛物线，含 1/cosβ）
    sags, coss, dy_list = [], [], []
    for i, L in enumerate(spans):
        dy = ys[i + 1] - ys[i]
        cosb = L / math.hypot(L, dy)
        f = w_gov * L ** 2 / (8.0 * H * cosb)
        sags.append(f); coss.append(cosb); dy_list.append(dy)

    dT_mech = H / (E * A_m2 * alpha)
    dT_creep = float(card.get("creep_dT", 0.0) or 0.0)

    rho_eq = m_self / A_m2
    spans_sum = sum(spans)

    # ---- 方位角（首档方位 + 逐塔转角）
    az0 = float(raw(card.get("line_azimuth_deg", 0.0)))
    # 转角记在塔上（该塔前档→后档之间的转向），所以第 i 档方位 = az0 + Σ_{k=1..i} 塔k 转角
    bears = [az0]
    for k in range(1, len(spans)):
        bears.append(bears[-1] + float(raw(towers[k].get("angle_deg", 0.0))))

    # ---- 图纸对账
    chk = card.get("drawing_checks", {}) or {}
    recon = []

    def add_recon(name, got, exp, tol_pct, unit="m", note="", block_pct=None):
        """三级判定：PASS（容差内）/ WARN（超容差，需人判）/ BLOCK（超硬阈值，必须回图纸重读）。

        以前的毛病是"对不上只是日志里一行小字"，spec 照出、后续照算；BLOCK 会把
        `spec["blocked"]` 写进去，model_check 与 gen_apdl --strict 都会据此拒绝。
        """
        exp = float(raw(exp))
        dev = (got - exp) / exp * 100.0
        if block_pct is not None and abs(dev) > block_pct:
            lvl = "BLOCK"
        elif abs(dev) <= tol_pct:
            lvl = "PASS"
        else:
            lvl = "WARN"
        recon.append(dict(name=name, got=got, expected=exp, dev_pct=dev,
                          tol_pct=tol_pct, block_pct=block_pct, level=lvl,
                          unit=unit, note=note))
        return dev

    if "representative_span_m" in chk:
        add_recon("代表档距", Lr, chk["representative_span_m"], 1.0,
                  note="√(ΣL³/ΣL)；与图面不符说明档距读错")

    vs = chk.get("vertical_span_m")
    if vs and len(vs) == len(towers) + 1:
        warn.append(f"图面垂直档距比塔数多一项，已按「末尾 {len(towers)} 项对应 {len(towers)} 基塔」对齐"
                    "（多出的首项视为上一基/构架）；若顺序不同请改卡片")
        vs = vs[1:]
    if vs and len(vs) == len(towers):
        hv = []
        for k in range(len(towers)):
            if k == 0 or k == len(towers) - 1:
                hv.append(float("nan"))   # 耐张端只挂一档，垂直档距口径不同，不参与对账
                continue
            lv = ((spans[k - 1] + spans[k]) / 2.0
                  + (H / wv_gov) * ((ys[k] - ys[k - 1]) / spans[k - 1]
                                    - (ys[k + 1] - ys[k]) / spans[k]))
            hv.append(lv)
            add_recon(f"垂直档距 {towers[k].get('id', k+1)}", lv, vs[k], 8.0,
                      note="l_v=(l₁+l₂)/2+(H/w)·ΣΔh/l；偏差大说明呼高或地面高程读错")
        # 反算呼高：∂l_v/∂h_k = -(H/w)·(1/l_{k-1}+1/l_k)
        for k in range(1, len(towers) - 1):
            if abs(float(raw(vs[k])) - hv[k]) <= 1e-9:
                continue
            d_lv = float(raw(vs[k])) - hv[k]
            # ∂l_v/∂h_k = +(H/w)·(1/l₁+1/l₂)：塔越高，分到的垂直档距越大
            d_lv_dh = (H / wv_gov) * (1.0 / spans[k - 1] + 1.0 / spans[k])
            ch_now = float(raw(towers[k]["call_height_m"]))
            ch_est = ch_now + d_lv / d_lv_dh
            dev_ch = (ch_est - ch_now) / ch_now * 100.0
            # 反算呼高对本工况的 H/w 敏感（换工况会移 2~4 m），所以阈值放宽：>5% 才算读数错，
            # 5% 以内的差异仍按 INFO 记录，不阻断。
            # 反算呼高与图面差 >5%：不是"日志里一行小字"，是图纸读数可能有错，必须 BLOCK。
            # 唯一解封方式：在卡片里写 call_height_resolved（一句话说明"核过塔型图、以哪个为准、
            # 偏差因何而来"），而不是把 call_height_confirmed 置 true 就放行——那个旗子只是
            # "我用了这个值"，不是"我查过它为什么对不上"。
            resolved = towers[k].get("call_height_resolved")
            if abs(dev_ch) > 5.0 and not (isinstance(resolved, str) and resolved.strip()):
                lvl_ch = "BLOCK"
            elif abs(dev_ch) > 3.0:
                lvl_ch = "WARN"
            else:
                lvl_ch = "INFO"
            recon.append(dict(name=f"反算呼高 {towers[k].get('id', k+1)}", got=ch_est,
                              expected=ch_now, dev_pct=dev_ch,
                              tol_pct=3.0, block_pct=5.0, level=lvl_ch, unit="m",
                              note="诊断用：由垂直档距反推的呼高；该值与所用工况的 H/w 有关，换工况会移 2~4 m，只用来发现读数错，不要据它改模型"))

    f100 = chk.get("f100")
    if f100:
        t_f = float(f100.get("t_C", -5.0))
        gam_self = m_self * G / A_m2
        sig_f = state_solve(sig_max, CG["gam"], CG["t"], gam_self, t_f, Lr, E, alpha)
        f100_calc = m_self * G * 100.0 ** 2 / (8.0 * sig_f * A_m2)   # m/100m
        add_recon(f"百米弧垂 f100@{t_f:g}℃（无冰自重）", f100_calc, f100["value_m"], 8.0,
                  unit="m/100m",
                  note="架线表若按降温 20 K 计初伸长，会比你按满应力算的小 ~5%，属口径差不是读错")

    # ---- 组装 spec
    name = card.get("name", "apdl_case")
    ana_in = card.get("analysis", {}) or {}
    un_in = ana_in.get("unload") or {}
    un = {}
    if un_in:
        if "auto" in un_in:
            k = int(un_in["auto"].get("span_index", 0))
            ln = float(un_in["auto"].get("length_m", 15.0))
            s_mid = sum(spans[:k]) + spans[k] / 2.0
            un = {"target": "ice", "s_from": s_mid - ln / 2.0, "s_to": s_mid + ln / 2.0}
            un_note = (f"跨{k+1}中点 {s_mid:g} m 对称 ±{ln/2:g} m")
        else:
            un = {k2: v for k2, v in un_in.items() if k2 != "auto"}
            un_note = "卡片给定"
        if un.get("stages"):
            un["stages"] = [{"t": float(st.get("t", 0.0)),
                             "target": st.get("target", un.get("target", "ice")),
                             "s_from": float(st.get("s_from", un.get("s_from", 0.0))),
                             "s_to": float(st.get("s_to", un.get("s_to", spans_sum))),
                             "note": st.get("note", "")} for st in un["stages"]]
        else:
            un_note = un_note if un_in.get("auto") else un_note

    spec = {
        "name": name,
        "geometry": {
            "spans": [mark(round(L, 6), "EXPLICIT", span_src, "m", "档距列", confirmed=True) for L in spans],
            "dx": mark(float(raw(card.get("dx_m", 0.5))), "ASSUMED",
                       "与课题基准一致：每档按 NINT(L/dx) 等分", "m",
                       rationale="0.5 m 网格为当前单跨基准", confirmed=True),
            "sag": [mark(round(f, 6), "DERIVED",
                         f"f=w·L²/(8H·cosβ)，w={w_gov:.4f} N/m、H={H:.1f} N、1/cosβ={1/c:.5f}",
                         "m", f"跨{i+1}") for i, (f, c) in enumerate(zip(sags, coss))],
            "supports_y": [mark(round(v, 4), "DERIVED",
                                f"{towers[k].get('id', k+1)}：地面高程 {float(raw(towers[k]['ground_m'])):g} "
                                f"+ 呼高 {float(raw(towers[k]['call_height_m'])):g}", "m",
                                tw.get("call_height_source", ""),
                                rationale=tw.get("note", ""),
                                confirmed=bool(tw.get("call_height_confirmed", False)))
                           for k, (v, tw) in enumerate(zip(ys, towers))],
            "bearings": [mark(round(b, 6), "DERIVED", "首档方位角 + 逐塔转角累加", "deg",
                              f"跨{i+1}") for i, b in enumerate(bears)],
        },
        "material": {
            "E": mark(E, "EXPLICIT", f"导线参数表 E={E_MPa:g} MPa", "Pa", cloc, confirmed=True),
            "rho": mark(round(rho_eq, 4), "DERIVED", f"等效密度 = {m_self:g} kg/m ÷ {A_m2:.6g} m²",
                        "kg/m³", rationale="按单位长度质量与截面积折算，非钢材密度"),
            "alpha": mark(alpha, "EXPLICIT", f"线膨胀系数 {alpha:g} /℃", "1/K", cloc, confirmed=True),
            "area": mark(A_m2, "EXPLICIT", f"截面积 {A_mm2:g} mm²", "m²", cloc, confirmed=True),
        },
        "initial_tension": {
            "method": "temperature",
            "tref": mark(0.0, "ASSUMED", "参考温度取 0 ℃；ΔT 为等效值，tref 只决定绝对温度基准",
                         "℃", confirmed=True),
            "dT": mark(round(dT_mech, 4), "DERIVED",
                       f"ΔT=H/(E·A·α)，H={H:.1f} N（=Tp/n={Tp:g}/{n_safe:g}）",
                       "K", rationale="降温法载体，不是真实温差"),
        },
        "ice": {"enabled": bool(m_ice > 0),
                "kg_per_m": mark(round(m_ice, 6), "DERIVED",
                                 f"ρ_ice·π/4·((d+2b)²−d²)，ρ_ice={rho_ice:g}、b={CG['b']*1000:g} mm、d={d_mm:g} mm",
                                 "kg/m", confirmed=True) if m_ice > 0 else 0.0},
        "insulators": [],
        "damping": {"alpha": mark(float(raw(card.get("damping_alpha", 0.05))), "ASSUMED",
                                   "无实测阻尼，按质量比例 α=0.05 1/s（脱冰首峰后衰减敏感）",
                                   "1/s", confirmed=True)},
        "analysis": {"type": ana_in.get("type", "static"),
                     "t_end": mark(float(raw(ana_in.get("t_end", 6.0))), "ASSUMED",
                                   "覆盖首批峰值与二次峰间隔（视研究目的调整）", "s", confirmed=True),
                     "dt": mark(float(raw(ana_in.get("dt", 1e-3))), "ASSUMED",
                                "1 ms 为当前单跨基准积分步长", "s", confirmed=True)},
    }
    for ins in card.get("insulators", []) or []:
        spec["insulators"].append({
            "support": mark(int(raw(ins["support"])), "DERIVED", "按挂串塔位", "", confirmed=True),
            "length": mark(float(raw(ins["length_m"])), "EXPLICIT",
                           ins.get("source", "金具组装图：片数×结构高度 + 金具串长"), "m", confirmed=True),
            "area": mark(float(raw(ins.get("area_m2", 1.2e-3))), "ASSUMED",
                         "串等效截面积（只影响串轴向刚度，不承弯）", "m²", confirmed=True)})
    if un:
        if un.get("stages"):
            spec["analysis"]["unload"] = {"target": un.get("target", "ice"), "stages": un["stages"]}
        else:
            s0 = float(un.get("s_from", 0.0))
            s1 = float(un.get("s_to", spans_sum))
            spec["analysis"]["unload"] = {
                "target": un.get("target", "ice"),
                "s_from": mark(s0, "DERIVED", f"卸载带起点：{un_note}", "m", confirmed=True),
                "s_to": mark(s1, "DERIVED", f"卸载带终点：{un_note}", "m", confirmed=True)}

    notes = [f"控制工况：{CG['name']}（t={CG['t']:g}℃，b={CG['b']*1000:g} mm，v={CG['v']:g} m/s）",
             f"代表档距 Lr={Lr:.2f} m，许用应力 σ_max={sig_max/1e6:.2f} MPa，H={H/1e3:.2f} kN",
             f"竖直弧垂 " + "、".join(f"{f:.3f}" for f in sags) + " m",
             f"等效降温 ΔT={dT_mech:.2f} K" + (f"（未含初伸长 {dT_creep:g} K）" if dT_creep else "")]
    if un:
        notes.append("卸载带 s∈[%.3f, %.3f] m：%s" % (un.get("s_from", 0.0), un.get("s_to", spans_sum), un_note))
    if dT_creep:
        notes.append(f"若按架线表口径（另加 {dT_creep:g} K 补偿初伸长）建模，"
                     f"initial_tension.dT 应改 {dT_mech + dT_creep:.2f} K，弧垂按同比例变化")
    spec["notes"] = notes

    result = dict(spec=spec, tab=tab, gov=CG, Lr=Lr, H=H, sig_max=sig_max, sags=sags,
                  coss=coss, dT=dT_mech, recon=recon, warn=warn, rho_eq=rho_eq,
                  m_ice=m_ice, dT_creep=dT_creep, spans=spans, ys=ys, bears=bears,
                  w_gov=w_gov, spans_sum=spans_sum, A_m2=A_m2, m_self=m_self, d_mm=d_mm)
    return result


# ---------------------------------------------------------------- 报告
def write_report(res, path: Path, card_path):
    t = res["tab"]
    gov = res["gov"]
    L = ["# 推导台账（derive_spec.py 生成）", "",
         f"- 输入卡片：`{card_path}`",
         f"- 代表档距 L_r = **{res['Lr']:.2f} m**（√(ΣL³/ΣL)，档距 " +
         "、".join(f"{s:g}" for s in res["spans"]) + " m）",
         f"- 许用应力 σ_max = **{res['sig_max']/1e6:.2f} MPa**（Tp/n ÷ A），"
         f"控制工况 = **{gov['name']}**",
         f"- 水平张力 H = **{res['H']/1e3:.2f} kN**，等效降温 ΔT = **{res['dT']:.2f} K**",
         "", "## 1 单位荷载与比载", "",
         "| 工况 | t (℃) | 风 (m/s) | 冰厚 (mm) | 竖向荷载 (N/m) | 风载 (N/m) | 合成 (N/m) | 比载 γ (N/m³) |",
         "|---|---|---|---|---|---|---|---|"]
    for c in t:
        L.append(f"| {c['name']} | {c['t']:g} | {c['v']:g} | {c['b']*1000:g} | "
                 f"{c['w_v']:.4f} | {c['w_w']:.4f} | {c['w']:.4f} | {c['gam']:.4e} |")

    L += ["", "## 2 控制条件判定", "",
          "设各工况轮流达到 σ_max，用状态方程解出其余工况在 L_r 处的应力；"
          "只有「其余全都 ≤ σ_max」的那个工况才是控制工况。", "",
          "| 假设的控制工况 | 该假设下其它工况的最大应力 (MPa) | 是否可行 |", "|---|---|---|"]
    E = res["spec"]["material"]["E"]["value"]
    alpha = res["spec"]["material"]["alpha"]["value"]
    for i, c in enumerate(t):
        worst, name = 0.0, ""
        for j, c2 in enumerate(t):
            if i == j:
                continue
            sv = state_solve(res["sig_max"], c["gam"], c["t"], c2["gam"], c2["t"],
                             res["Lr"], E, alpha)
            if sv > worst:
                worst, name = sv, c2["name"]
        ok = "**是（控制）**" if c is gov else ("是" if worst <= res["sig_max"] * (1 + 1e-6) else "否")
        L.append(f"| {c['name']} | {worst/1e6:.2f}（{name}） | {ok} |")

    L += ["", "## 3 各档几何", "",
          "| 跨 | 档距 L (m) | 挂点高差 Δy (m) | 1/cosβ | 竖直弧垂 f (m) | f/L |",
          "|---|---|---|---|---|---|"]
    for i, Lg in enumerate(res["spans"]):
        L.append(f"| {i+1} | {Lg:g} | {sgn_fmt(res['ys'][i+1]-res['ys'][i])} | "
                 f"{1/res['coss'][i]:.5f} | {res['sags'][i]:.3f} | {res['sags'][i]/Lg*100:.2f}% |")

    L += ["", "## 4 派生量", "",
          "| 量 | 值 | 算式 |", "|---|---|---|",
          f"| 水平张力 H | {res['H']/1e3:.2f} kN | Tp/n = σ_max·A |",
          f"| 等效密度 ρ | {res['rho_eq']:.1f} kg/m³ | m/L ÷ A |",
          f"| 覆冰线质量 | {res['m_ice']:.4f} kg/m | ρ_ice·π/4·((d+2b)²−d²) |",
          f"| 等效降温 ΔT | {res['dT']:.2f} K | H/(E·A·α) |"]
    if res["dT_creep"]:
        L.append(f"| 架线表口径 ΔT | {res['dT']+res['dT_creep']:.2f} K | 上式 + 初伸长 {res['dT_creep']:g} K |")

    if res["recon"]:
        L += ["", "## 5 图纸对账", "", "| 项 | 本程序 | 图面 | 偏差 | 判定 | 说明 |", "|---|---|---|---|---|---|"]
        for r in res["recon"]:
            L.append(f"| {r['name']} | {r['got']:.3f} {r['unit']} | {r['expected']:.3f} {r['unit']} | "
                     f"{r['dev_pct']:+.2f}% | {r['level']} | {r['note']} |")
        L += ["", "对账用 5%（垂直档距）/ 1%（代表档距）/ 8%（百米弧垂）三档容差："
              "前两个超差基本是读数错，弧垂超差多半是初伸长口径不同。"]

    if res["warn"]:
        L += ["", "## 6 待确认", ""] + [f"- {w}" for w in res["warn"]]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="由导线参数卡与杆塔串推出 spec.json")
    ap.add_argument("card")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--allow-non-ascii", action="store_true")
    ap.add_argument("--with-creep", type=float, default=None,
                    help="按架线表口径把初伸长折算成额外降温 K 写进 spec（默认不写）")
    args = ap.parse_args(argv)

    try:
        card = json.loads(Path(args.card).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"参数卡不是合法 JSON：{args.card} 第 {e.lineno} 行第 {e.colno} 列 —— {e.msg}\n"
                         f"常见原因：记事本另存时带了 BOM（已兼容）、少逗号、用了中文引号。")
    if args.with_creep is not None:
        card["creep_dT"] = args.with_creep
    res = run(card)

    out = Path(args.outdir)
    if any(ord(c) > 127 for c in str(out)) and not getattr(args, "allow_non_ascii", False):
        raise SystemExit(f"输出目录含非 ASCII 字符，ANSYS 会静默失败：{out}\n"
                         f"请改用纯 ASCII 目录；只留档不求解时加 --allow-non-ascii。")
    out.mkdir(parents=True, exist_ok=True)
    spec = res["spec"]
    blocked = [f"{r['name']} 偏差 {r['dev_pct']:+.2f}%（硬阈值 ±{r['block_pct']:g}%）：{r['note']}"
               for r in res["recon"] if r["level"] == "BLOCK"]
    for c_ in (card.get("conflicts") or []):
        if str(c_.get("severity", "BLOCK")).upper() != "BLOCK":
            continue
        blocked.append(f"{c_.get('item', '未命名冲突')}：{c_.get('why', '')}")
    if blocked:
        spec["blocked"] = blocked
    if args.with_creep:
        spec["initial_tension"]["dT"]["value"] = round(res["dT"] + args.with_creep, 4)
        spec["initial_tension"]["dT"]["source"] += f" + 初伸长 {args.with_creep:g} K"
    (out / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(res, out / "derivation.md", args.card)

    print(f"== derive_spec: {args.card} ==")
    print(f"代表档距 {res['Lr']:.2f} m；σ_max {res['sig_max']/1e6:.2f} MPa；"
          f"控制工况 {res['gov']['name']}")
    print(f"H = {res['H']/1e3:.2f} kN；ΔT = {res['dT']:.2f} K；覆冰 {res['m_ice']:.4f} kg/m")
    print("各档竖直弧垂：" + "、".join(f"{f:.3f}" for f in res["sags"]) + " m")
    for r in res["recon"]:
        if r["level"] != "PASS":
            print(f"  [{r['level']}] {r['name']}: {r['got']:.3f} vs 图面 {r['expected']:.3f} "
                  f"（{r['dev_pct']:+.2f}%）")
    for w in res["warn"]:
        print(f"  [待确认] {w}")
    if blocked:
        print(f"\nBLOCK {len(blocked)} 项 —— 图纸与本程序对不上，规格已生成但标为不可用：")
        for b in blocked:
            print(f"  × {b}")
        print("  处理：回图纸核对读数（或修正参数卡里的 conflicts），改完重跑 derive_spec。")
        print(f"\n规格：{out/'spec.json'}（含 blocked 字段）")
        print(f"台账：{out/'derivation.md'}")
        return 2
    print(f"\n规格：{out/'spec.json'}")
    print(f"台账：{out/'derivation.md'}")
    print("\n下一步：")
    print(f"  1) python3 model_check.py {out/'spec.json'}")
    print(f"  2) python3 gen_apdl.py {out/'spec.json'} -o {out} --strict --check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
