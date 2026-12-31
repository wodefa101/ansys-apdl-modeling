#!/usr/bin/env python3
"""model_check.py —— 规格级模型自检（不需要 ANSYS，生成前就能跑）。

查什么：
    单位量级哨兵       E/rho/area/alpha 是否在工程常见区间
    几何自洽           dx 能否整除档距、垂度是否离谱、多跨垂度比是否等于跨长比平方
    支点高差           高差与垂度是否矛盾（会做出向上拱起的"索"）
    初张力自洽         抛物线 H=wL²/(8f) 与温度应变 H=EAαΔT 是否同量级，并反算所需 ΔT
    质量对账           导线自重 + 覆冰总量，覆冰占比
    悬挂串             串位是否落在支点、串长是否超过垂度

除打印外，还会在 spec 同目录写 `preflight_report.json`（契约见 runtime/preflight_contract.md）：
`status` 取 PASS / WARN / BLOCK，逐项带 check id、实体、说明。

用法:
    python3 model_check.py spec.json
    python3 model_check.py spec.json --strict        # WARN 也算不通过
    python3 model_check.py spec.json --out 路径.json  # 指定报告输出
退出码: 有 BLOCK（或 --strict 下有 WARN）为 1
"""
import argparse
import math
import json
import math
import sys
from pathlib import Path

G = 9.80665

E_RANGE = (1.0e9, 3.0e11)
RHO_RANGE = (500.0, 9000.0)
AREA_RANGE = (1.0e-6, 0.1)
ALPHA_RANGE = (5.0e-6, 3.0e-5)


def val(x, default=None):
    """兼容 {"value":..} 写法。"""
    if isinstance(x, dict):
        return x.get("value", default)
    return default if x is None else x


def run(spec, spec_path=None):
    rows = []  # (level, item, detail)

    def add(level, item, detail):
        rows.append((level, item, detail))

    # 上游 derive_spec 判定的图纸矛盾（反算呼高超阈值、卡片 conflicts）必须一路传到门 2，
    # 否则"规格已标不可用"这件事在生成阶段就消失了。
    for b in (spec.get("blocked") or []):
        add("FAIL", "图纸/输入矛盾（derive_spec 判定）", str(b))

    _exact_L = None
    geo = spec.get("geometry", {})
    mat = spec.get("material", {})
    spans = [float(val(s, 0)) for s in geo.get("spans", [])]
    dx = float(val(geo.get("dx", 0.5), 0.5))
    ys = [float(val(v, 0)) for v in geo.get("supports_y", [])] or [0.0] * (len(spans) + 1)
    sag_raw = geo.get("sag")
    if sag_raw is None:
        ratio = float(val(geo.get("sag_ratio", 0.03), 0.03))
        sags = [ratio * s for s in spans]
    elif isinstance(sag_raw, (int, float, dict)):
        sags = [float(val(sag_raw, 0))] * len(spans)
    else:
        sags = [float(val(s, 0)) for s in sag_raw]

    E = float(val(mat.get("E", 7.0e10), 7.0e10))
    rho = float(val(mat.get("rho", 3200), 3200))
    area = float(val(mat.get("area", 6.0e-4), 6.0e-4))
    alpha = float(val(mat.get("alpha", 1.2e-5), 1.2e-5))
    dT = float(val(spec.get("initial_tension", {}).get("dT", 0.0), 0.0))
    ice = spec.get("ice", {}) or {}
    ice_on = bool(val(ice.get("enabled"), False)) and float(val(ice.get("kg_per_m", 0.0), 0.0)) > 0
    m_ice = float(val(ice.get("kg_per_m", 0.0), 0.0)) if ice_on else 0.0

    # ---------- 1 单位量级 ----------
    for name, v, rng, unit in (("E", E, E_RANGE, "Pa"), ("rho", rho, RHO_RANGE, "kg/m3"),
                               ("area", area, AREA_RANGE, "m2"), ("alpha", alpha, ALPHA_RANGE, "1/K")):
        lo, hi = rng
        if lo <= v <= hi:
            add("PASS", f"{name} 量级", f"{v:.4g} {unit}，在 [{lo:g}, {hi:g}]")
        else:
            add("FAIL", f"{name} 量级", f"{v:.4g} {unit} 超出 [{lo:g}, {hi:g}]：单位混用或数值抄错")

    # ---------- 2 几何 ----------
    for i, (L, f) in enumerate(zip(spans, sags)):
        nseg = L / dx
        if abs(nseg - round(nseg)) > 1e-6:
            add("WARN", f"跨{i+1} dx 不能整除", f"L={L:g}, dx={dx:g} → nseg={nseg:.3f}，节点会偏移支点")
        else:
            add("PASS", f"跨{i+1} 网格", f"{int(round(nseg))} 段，dx={dx:g}")
        if f <= 0:
            add("FAIL", f"跨{i+1} 垂度", f"{f:g} m 非正")
        elif f > 0.1 * L:
            add("FAIL", f"跨{i+1} 垂度", f"{f:g} m > 10% 档距 {L:g} m，量级可疑（或单位错）")
        elif f < 0.005 * L:
            add("WARN", f"跨{i+1} 垂度", f"{f:g} m < 0.5% 档距，索接近拉直，几何非线性会很难收敛")
        else:
            add("PASS", f"跨{i+1} 垂度", f"{f:g} m（{f/L*100:.1f}% 档距）")

    # 多跨：w 与 H 相同 → 垂度比应等于跨长比平方
    if len(spans) > 1:
        base = sags[0] / spans[0] ** 2
        bad = [(i, sags[i] / spans[i] ** 2 / base) for i in range(len(spans))]
        worst = max(bad, key=lambda t: abs(t[1] - 1))
        if abs(worst[1] - 1) > 0.08:
            add("FAIL", "多跨垂度比", f"跨{worst[0]+1} 的 f/L² 是首跨的 {worst[1]:.3f} 倍；"
                                   f"连续索同 H 同 w 时应 ≈1.000，请改 f 或改为独立索")
        else:
            add("PASS", "多跨垂度比", f"各跨 f/L² 偏差 ≤ {abs(worst[1]-1)*100:.1f}%，符合同 H 条件")

    # 支点高差：判据是"斜抛物线近似是否还成立"，不是"会不会向上拱"
    # （y=y0+(y1-y0)t-4ft(1-t) 对任意 f>0 都恒在弦下方，不存在上拱；f 太小才是张力过高，由第 3 节查）
    if len(ys) == len(spans) + 1:
        for i, L in enumerate(spans):
            dy = ys[i + 1] - ys[i]
            sl = abs(dy) / L
            cosb = L / math.hypot(L, dy)
            if sl > 0.25:
                add("FAIL", f"跨{i+1} 支点高差", f"Δy={dy:g} m（坡降 {sl*100:.0f}% > 25%），"
                                    "斜抛物线误差 >3%，这一档要按悬链线或分段重算")
            elif sl > 0.12:
                add("WARN", f"跨{i+1} 支点高差", f"Δy={dy:g} m（坡降 {sl*100:.0f}%），"
                                    f"1/cosβ={1/cosb:.4f}：竖向弧垂宜含此修正，档中形状用抛物线近似误差约 "
                                    f"{(1/cosb-1)*100:.1f}%")
            else:
                add("PASS", f"跨{i+1} 支点高差", f"Δy={dy:g} m（坡降 {sl*100:.0f}%），斜抛物线近似适用")

    # ---------- 2b 三维走向（每档方位角 / 转角） ----------
    bear_raw = geo.get("bearings", geo.get("bearing", 0.0))
    if isinstance(bear_raw, (int, float, dict)):
        bears = [float(val(bear_raw, 0.0))] * len(spans)
    else:
        bears = [float(val(b, 0.0)) for b in bear_raw]
    if len(bears) != len(spans):
        add("FAIL", "方位角个数", f"bearings 有 {len(bears)} 个，档数 {len(spans)}，必须每档一个")
    elif any(abs(b) > 1e-9 for b in bears):
        x = z = 0.0
        for L, b in zip(spans, bears):
            x += L * math.cos(math.radians(b))
            z += L * math.sin(math.radians(b))
        turns = [(bears[i] - bears[i - 1] + 180.0) % 360.0 - 180.0 for i in range(1, len(bears))]
        hard = [abs(d) for d in turns if abs(d) > 90.0]
        big = [abs(d) for d in turns if 60.0 < abs(d) <= 90.0]
        msg = ("档向 " + "、".join(f"{b:g}°" for b in bears)
               + ("；转角 " + "、".join(f"{d:+.1f}°" for d in turns) if turns else "；单档无转角")
               + f"；端点平面 ({x:.1f}, {z:.1f}) m，水平投影 {math.hypot(x, z):.1f} m / 档距和 {sum(spans):.1f} m")
        if hard:
            add("FAIL", "三维走向", msg + "；单档折返 >90°，档距与落地位置对不上，核方位角正负")
        elif big:
            add("WARN", "三维走向", msg + f"；最大转角 {max(big):.1f}° 偏大，串偏摆与相邻档耦合要单独核")
        else:
            add("PASS", "三维走向", msg)
    else:
        add("PASS", "三维走向", "全档方位角 0°（平面模型，Z 向无变化）")

    # ---------- 2c 卸载带范围 ----------
    un = (spec.get("analysis") or {}).get("unload") or {}
    ana_all = spec.get("analysis") or {}
    if un.get("stages"):
        dt_s = float(val(ana_all.get("dt", 1e-3), 1e-3))
        t_end_s = float(val(ana_all.get("t_end", 2.0), 2.0))
        Lplan = sum(spans)
        prev_t, done, ok = -1.0, [], True
        for j, st in enumerate(un["stages"]):
            tj = float(val(st.get("t", 0.0), 0.0))
            a = float(val(st.get("s_from", 0.0), 0.0))
            b = float(val(st.get("s_to", Lplan), Lplan))
            if tj <= prev_t:
                add("FAIL", f"卸载阶段{j+1} 时刻", f"t={tj:g} 未严格递增（上一段 {prev_t:g}）"); ok = False
            if abs(tj / dt_s - round(tj / dt_s)) > 1e-6:
                add("FAIL", f"卸载阶段{j+1} 时刻", f"t={tj:g} 不是 dt={dt_s:g} 的整数倍，"
                                                "阶段边界会落在两个子步之间"); ok = False
            if tj >= t_end_s:
                add("FAIL", f"卸载阶段{j+1} 时刻", f"t={tj:g} ≥ t_end={t_end_s:g}"); ok = False
            if not (0.0 <= a < b <= Lplan + 1e-9):
                add("FAIL", f"卸载阶段{j+1} 区间", f"s∈[{a:g},{b:g}] 不合法或起止反了"); ok = False
            else:
                for (ja, aa, bb) in done:
                    if a < bb - 1e-9 and b > aa + 1e-9:
                        add("WARN", f"卸载阶段{j+1} 区间",
                            f"s∈[{a:g},{b:g}] 与阶段{ja+1} s∈[{aa:g},{bb:g}] 重叠："
                            "重复 EKILL 不报错但会少算冰质量，多半是笔误")
                        break
                done.append((j, a, b))
            prev_t = tj
        if ok:
            add("PASS", "多段卸载", f"{len(un['stages'])} 段，时刻 " +
                "、".join(f"{float(val(x.get('t', 0), 0)):g}" for x in un["stages"]) +
                " s；全部是 dt 整数倍、严格递增")
    elif un:
        Lplan = sum(spans)
        s0 = float(val(un.get("s_from", un.get("x_from", 0.0)), 0.0))
        s1 = float(val(un.get("s_to", un.get("x_to", Lplan)), Lplan))
        if not (0.0 <= s0 < s1 <= Lplan + 1e-9):
            add("FAIL", "卸载带范围", f"s∈[{s0:g}, {s1:g}] 不在 [0, {Lplan:g}] 内或起止反了")
        else:
            add("PASS", "卸载带范围", f"s∈[{s0:g}, {s1:g}] m，占全线 {s1 - s0:g} m（{(s1 - s0) / Lplan * 100:.1f}%）")

    # ---------- 3 初张力自洽 ----------
    w = rho * area * G + m_ice * G
    EA = E * area
    eps = alpha * dT
    H_temp = EA * eps
    req = []
    for L, f in zip(spans, sags):
        H = w * L ** 2 / (8.0 * f) if f > 0 else float("inf")
        req.append((H, H / EA / alpha if alpha > 0 else float("nan")))
    Hs = [r[0] for r in req]
    if max(Hs) / max(min(Hs), 1e-9) > 1.02:
        add("WARN", "各跨 H 不等", "、".join(f"{h/1e3:.1f} kN" for h in Hs) +
            "：连续索水平张力应处处相等，差异来自垂度或支点高差")
    else:
        add("PASS", "各跨 H", f"{Hs[0]/1e3:.1f} kN")
    H_req = sum(Hs) / len(Hs)
    if H_temp <= 0:
        add("WARN", "初始张力", "dT=0，索无预应变，静力会大幅下垂（除非用 INISTATE 另给应变）")
    else:
        r = H_temp / H_req
        msg = (f"给定 ΔT={dT:g} K → H={H_temp/1e3:.1f} kN；"
               f"几何要求的 H={H_req/1e3:.1f} kN（需 ΔT≈{sum(r[1] for r in req)/len(req):.1f} K）")
        if 0.8 <= r <= 1.25:
            add("PASS", "初始张力自洽", msg)
        else:
            add("WARN", "初始张力不自洽", msg + "；静力解会偏离目标垂度，按需改 ΔT 或用 INISTATE")

    # ---------- 3.5 拓扑连通性（v2.5.0）----------
    # 规格级检查看不出"多跨支点后漏建首个单元"这类错误：节点数、单元数、垂度、H
    # 全都正常，但连续索被拆成两个连通分量。这里直接建一遍几何做图检查。
    if spec_path is not None:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from gen_apdl import build_geometry as _bg, cable_length as _cl, load_spec as _ls
            _sp = _ls(spec_path, [])
            _nodes, _elems, _sup, _top = _bg(_sp)
            _wire = [n["id"] for n in _nodes if n["role"] == "wire"]
            _cab = [e for e in _elems if e["role"] == "cable"]
            _adj = {i: set() for i in _wire}
            _dangling = 0
            for e in _cab:
                if e["n1"] not in _adj or e["n2"] not in _adj:
                    _dangling += 1
                    continue
                _adj[e["n1"]].add(e["n2"])
                _adj[e["n2"]].add(e["n1"])
            if _dangling:
                add("FAIL", "拓扑节点引用", f"{_dangling} 个导线单元引用了不存在的节点")
            _seen, _comps = set(), []
            for _i in _wire:
                if _i in _seen:
                    continue
                _st, _c = [_i], 0
                _seen.add(_i)
                while _st:
                    _u = _st.pop()
                    _c += 1
                    for _v in _adj[_u]:
                        if _v not in _seen:
                            _seen.add(_v)
                            _st.append(_v)
                _comps.append(_c)
            if len(_comps) == 1:
                add("PASS", "拓扑连通性", f"导线 {len(_wire)} 节点、{len(_cab)} 单元连成 1 个连通分量")
            else:
                add("FAIL", "拓扑连通性",
                    f"导线被拆成 {len(_comps)} 个连通分量 {sorted(_comps, reverse=True)}；"
                    "连续索必须为 1（查 build_geometry 每跨首单元是否接上支点）")
            if len(_cab) != len(_wire) - 1:
                add("FAIL", "拓扑单元数", f"单元 {len(_cab)} ≠ 节点 {len(_wire)} − 1 = {len(_wire)-1}，链式索必有缺环")
            else:
                add("PASS", "拓扑单元数", f"{len(_cab)} = {len(_wire)} − 1（无缺环、无成环）")
            _iso = [i for i in _wire if not _adj[i]]
            if _iso:
                add("FAIL", "拓扑孤立节点", f"{len(_iso)} 个导线节点没有任何单元（如 {_iso[:5]}）")
            _inner = [k for k in _sup[1:-1]]
            _bad = [k for k in _inner if len(_adj.get(k, ())) != 2]
            if _bad:
                add("FAIL", "拓扑支点连接", f"中间支点节点 {_bad} 的导线单元数 ≠ 2（左右两跨必须各接一个）")
            elif len(_sup) > 2:
                add("PASS", "拓扑支点连接", f"{len(_inner)} 个中间支点各接左右两跨（单元数=2）")
            # 质量对账用实测弧长，与 gen_apdl 的 W_ICE 同口径
            _Lc = _cl(_nodes, _elems)
            _exact_L = _Lc
            _ctrl = {i: 0.0 for i in _wire}
            _nmap = {n["id"]: n for n in _nodes}
            for e in _cab:
                _a, _b = _nmap[e["n1"]], _nmap[e["n2"]]
                _L = math.dist((_a["x"], _a["y"], _a["z"]), (_b["x"], _b["y"], _b["z"]))
                _ctrl[_a["id"]] += 0.5 * _L
                _ctrl[_b["id"]] += 0.5 * _L
            _ice_sum = m_ice * sum(_ctrl.values()) if ice_on else 0.0
            if ice_on:
                _want = m_ice * _Lc
                if abs(_ice_sum - _want) > 1e-6 * max(_want, 1.0):
                    add("FAIL", "覆冰质量守恒", f"按节点控制体分配的冰重 Σ={_ice_sum:.6f} kg ≠ {_want:.6f} kg")
                else:
                    add("PASS", "覆冰质量守恒", f"Σ={_ice_sum:.3f} kg = μ·L_cable（L_cable={_Lc:.3f} m，非档距之和）")
            # 串质量
            _Lstr = sum(math.dist((_nmap[e["n1"]]["x"], _nmap[e["n1"]]["y"], _nmap[e["n1"]]["z"]),
                                  (_nmap[e["n2"]]["x"], _nmap[e["n2"]]["y"], _nmap[e["n2"]]["z"]))
                        for e in _elems if e["role"] == "string")
            _m_str = float(val((spec.get("insulators") or [{}])[0].get("mass_kg"), 0.0) or 0.0) if _Lstr else 0.0
            add("PASS", "串质量口径",
                (f"{len(_elems)-len(_cab)} 根串，总长 {_Lstr:.3f} m，整串质量 "
                 f"{_m_str if _m_str else '未给（按钢密度等效）'}；已计入 W_TOTAL")
                if _Lstr else "无悬垂串")
        except SystemExit as exc:
            add("FAIL", "拓扑预建", f"按规格建几何失败：{exc}")
        except Exception as exc:                      # noqa: BLE001
            add("WARN", "拓扑预建", f"跳过（{type(exc).__name__}: {exc}）")

    # ---------- 4 质量对账 ----------
    Larc = 0.0
    for L, f in zip(spans, sags):
        Larc += L * (1.0 + 8.0 / 3.0 * (f / L) ** 2)  # 抛物线弧长近似
    if _exact_L:                                     # 建过几何就用实测弧长，与 gen 同口径
        Larc = _exact_L
    m_cable = rho * area * Larc
    m_icetot = m_ice * Larc          # 与 gen_apdl 一致：冰按导线弧长分布，不按档距之和
    add("PASS", "质量对账",
        f"导线 {m_cable:.1f} kg（Larc≈{Larc:.1f} m）+ 覆冰 {m_icetot:.1f} kg = "
        f"{m_cable+m_icetot:.1f} kg，总重 {(m_cable+m_icetot)*G/1e3:.2f} kN")
    if ice_on and m_ice > 4.0 * rho * area:
        add("WARN", "覆冰量级", f"{m_ice:g} kg/m 超过导线线质量 {rho*area:.2f} kg/m 的 4 倍，核对冰厚")

    # ---------- 5 悬挂串 ----------
    xs = [0.0]
    for L in spans:
        xs.append(xs[-1] + L)
    for k, it in enumerate(spec.get("insulators", []) or []):
        ln = float(val(it.get("length", 3.0), 3.0))
        if "support" in it:
            idx = int(val(it["support"], 0))
            if not 0 <= idx < len(xs):
                add("FAIL", f"串{k+1} 位置", f"support={idx} 越界（可选 0~{len(xs) - 1}）")
                continue
            near = xs[idx]
            add("PASS", f"串{k+1} 位置", f"挂在第 {idx + 1} 个支点，s={near:g} m")
        else:
            xt = float(val(it.get("s", it.get("x", 0.0)), 0.0))
            near = min(xs, key=lambda x: abs(x - xt))
            if abs(near - xt) > 2 * dx:
                add("FAIL", f"串{k+1} 位置", f"s={xt:g} 不在支点（最近支点 {near:g}），只允许挂在支点")
            else:
                add("PASS", f"串{k+1} 位置", f"s={xt:g} ≈ 支点 {near:g}")
        span_here = min([spans[i] for i in range(len(spans)) if abs(xs[i] - near) < 1e-6] or spans)
        if ln > 0.6 * min(sags):
            add("WARN", f"串{k+1} 长度", f"{ln:g} m 已接近最小垂度 {min(sags):g} m，挂点几何要目视核一遍")
        else:
            add("PASS", f"串{k+1} 长度", f"{ln:g} m")
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="规格级模型自检")
    ap.add_argument("spec")
    ap.add_argument("--strict", action="store_true", help="WARN 也算不通过")
    ap.add_argument("--out", default=None, help="preflight_report.json 输出路径")
    args = ap.parse_args(argv)

    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"规格不是合法 JSON：{args.spec} 第 {e.lineno} 行第 {e.colno} 列 —— {e.msg}")
    rows = run(spec, args.spec)
    print(f"== model_check: {args.spec} ==")
    for level, item, detail in rows:
        mark = {"PASS": "  ok ", "WARN": " WARN", "FAIL": " FAIL"}[level]
        print(f"[{mark}] {item:14s} {detail}")
    nf = sum(1 for r in rows if r[0] == "FAIL")
    nw = sum(1 for r in rows if r[0] == "WARN")
    print(f"\nBLOCK {nf} 项，WARN {nw} 项，PASS {len(rows)-nf-nw} 项")
    print("判读：BLOCK 必须改规格；WARN 要写下接受它的理由，别默认忽略。")

    import re as _re

    def slug(t):
        return _re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").upper() or "CHECK"

    status = "BLOCK" if nf else ("WARN" if nw else "PASS")

    # check id 必须唯一可追踪：同名项按出现次序加 -2/-3（v2.5.0 前一律 slug，重复时无法定位）
    _checks, _seen = [], {}
    for level, item, detail in rows:
        base = slug(item)
        _seen[base] = _seen.get(base, 0) + 1
        _uid = base if _seen[base] == 1 else f"{base}-{_seen[base]}"
        _checks.append({"id": _uid, "item": item,
                        "level": {"PASS": "PASS", "WARN": "WARN", "FAIL": "BLOCK"}[level],
                        "detail": detail})
    report = {
        "status": status,
        "spec": str(Path(args.spec).resolve()),
        "generated_by": "model_check.py",
        "contract": "runtime/preflight_contract.md",
        "checks": _checks,
        "counts": {"block": nf, "warn": nw, "pass": len(rows) - nf - nw},
    }
    out = Path(args.out) if args.out else Path(args.spec).resolve().parent / "preflight_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"报告：{out}")
    return 1 if nf or (args.strict and nw) else 0


if __name__ == "__main__":
    sys.exit(main())
