#!/usr/bin/env python3
"""check_results.py —— 第 4 道门（静力）与第 5 道门（动力）的机器判据。

门 4、门 5 以前只能靠人看 job.out 里的 `*STATUS` 打印，看完在报告里写"通过了"。
这份脚本把能机器判的部分固定下来：读算例目录里的 params.mac / spec_used.json /
out_time.csv（以及有就用、没有不猜的 job.out），逐项判 PASS / WARN / BLOCK，
写 accept.txt（人读）与 accept.json（机器读）。

判据（全部有物理含义，不是拍出来的阈值）：
    time-axis       输出帧数 = NINT(t_end/dt)+1，时间等距，首帧是静力传递帧
    static-balance  首帧 ΣRF_Y 与 W_TOTAL − 卸载冰重 对账 <1%（自重有没有真的加上）
    sag             首帧跨中 UY 与规格垂度 f 对账 <2%（几何有没有真的建对）
    unload-step     ΣRF_Y 的稳定下降量 = 卸载冰重 m_ice·(s_to−s_from)·g < 2%
    no-nan          数值列全为有限值
    out-headers     表头字段唯一、字段名 ≤8 字符（A8 上限）

注意：**首帧已经是卸载后**（t=0 处 EKILL）。所以静力对账的期望值要扣掉卸载质量，
这条最容易判错；job.out 里 `*STATUS,ERR_W` 是卸载前的静力残差，两者分开报。

用法:
    python3 check_results.py run/case1
    python3 check_results.py run/case1 --err-tol 0.01 --sag-tol 0.02
退出码: 有 BLOCK 为 1，否则 0
"""
import argparse
import json
import math
import re
from pathlib import Path

G = 9.80665
A8_LIMIT = 8


def parse_params(text):
    """解析 params.mac 里 `NAME = 数值` 的行（跳过 NINT(...) 之类表达式）。"""
    out = {}
    for line in text.splitlines():
        line = line.split("!")[0].strip()
        m = re.match(r"^([A-Z][A-Z0-9_]*)\s*=\s*(-?[\d.]+(?:[EeDd][+-]?\d+)?)\s*$", line)
        if m:
            out[m.group(1)] = float(m.group(2).replace("D", "E").replace("d", "e"))
    return out


def read_csv(path):
    lines = [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    if not lines:
        return [], []
    head = [h.strip() for h in lines[0].split(",")]
    rows = []
    for ln in lines[1:]:
        rows.append([c.strip() for c in ln.split(",")])
    return head, rows


def fnum(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(v) or math.isinf(v)) else v


def rawnum(x):
    """规格里的 {"value":..} 写法。"""
    if isinstance(x, dict):
        return x.get("value")
    return x


def spans_of(spec):
    sp = spec.get("geometry", {}).get("spans", [])
    return [float(rawnum(s)) for s in sp]


def main(argv=None):
    ap = argparse.ArgumentParser(description="门 4 / 门 5 机器判据")
    ap.add_argument("case", help="算例目录（含 params.mac、out_time.csv、spec_used.json）")
    ap.add_argument("--err-tol", type=float, default=0.01, help="自重/卸载质量对账容差，默认 1%")
    ap.add_argument("--sag-tol", type=float, default=0.02, help="垂度对账容差，默认 2%")
    args = ap.parse_args(argv)

    case = Path(args.case)
    rows = []          # (level, id, detail)

    def add(level, cid, detail):
        rows.append((level, cid, detail))

    params_p, spec_p, csv_p = case / "params.mac", case / "spec_used.json", case / "out_time.csv"

    # ---------- 0 缺件先报清楚：没跑就是没跑，不许"推定通过"
    spec = json.loads(spec_p.read_text(encoding="utf-8-sig")) if spec_p.is_file() else {}
    ana_type = (spec.get("analysis") or {}).get("type", "static")
    missing = [p.name for p in (params_p, spec_p, csv_p) if not p.is_file()]
    # 静力算例本来就没有时程，缺 out_time.csv 不算缺件
    hard = [m for m in missing if not (m == "out_time.csv" and ana_type == "static")]
    if hard:
        add("BLOCK", "artifacts", f"缺 {', '.join(hard)}；没跑完就没有结果可判（先跑 run.mac 或指定正确目录）")
    elif missing:
        add("WARN", "artifacts", f"缺 {', '.join(missing)}：静力算例无时程，门 5 不适用，"
                                 "门 4 只能按 job.out 的 ERR_W 判")
    has_jobout = (case / "job.out").is_file()

    pm = parse_params(params_p.read_text(encoding="utf-8-sig")) if params_p.is_file() else {}
    W_TOTAL = pm.get("W_TOTAL")
    W_CABLE = pm.get("W_CABLE")

    if csv_p.is_file():
        head, data = read_csv(csv_p)
        # ---------- 1 表头
        dup = {h for h in head if head.count(h) > 1}
        long = [h for h in head if len(h) > A8_LIMIT]
        if dup or long:
            add("BLOCK", "out-headers", f"重复字段 {sorted(dup) or '无'}；超 8 字符 {long or '无'}"
                                        "（*VWRITE 的 A8 会截断，列名与数据对不上）")
        else:
            add("PASS", "out-headers", f"{len(head)} 列：" + "、".join(head))

        # ---------- 2 时间轴
        dt = float(rawnum((spec.get("analysis") or {}).get("dt", 1e-3)))
        t_end = float(rawnum((spec.get("analysis") or {}).get("t_end", 2.0)))
        nst = int(round(t_end / dt))
        ti = head.index("TIME_s") if "TIME_s" in head else 0
        times = [fnum(r[ti]) for r in data]
        times = [t for t in times if t is not None]
        if not times:
            add("BLOCK", "time-axis", "时间列读不出数值")
        else:
            gaps = [b - a for a, b in zip(times, times[1:])]
            nlarge = sum(1 for g in gaps if abs(g - dt) > dt * 0.01)
            if len(times) < nst // 2:
                add("WARN", "time-axis", f"只有 {len(times)} 帧，期望 ≈{nst + 1}（t_end={t_end:g}、dt={dt:g}）；"
                                         "结果可能只存了最后子步，查 OUTRES")
            elif nlarge:
                add("WARN", "time-axis", f"{len(times)} 帧，其中 {nlarge} 个间隔 ≠ dt={dt:g}（自动步长没关？）")
            else:
                add("PASS", "time-axis", f"{len(times)} 帧，等距 dt={dt:g} s，总时长 {times[-1]:.3f} s")

        # ---------- 3 数值列
        bad_cols = []
        for ci, name in enumerate(head):
            if name.upper().startswith("TIME"):
                continue
            vals = [fnum(r[ci]) for r in data if ci < len(r)]
            if any(v is None for v in vals) or not vals:
                bad_cols.append(name)
        if bad_cols:
            add("BLOCK", "no-nan", f"列 {bad_cols} 含空值/NaN/inf：导出中断或格式串字段数不匹配")
        else:
            add("PASS", "no-nan", f"{len(head) - 1} 个数值列全为有限值")

        # ---------- 4 卸载质量与稳定段
        un = (spec.get("analysis") or {}).get("unload") or {}
        spans = spans_of(spec)
        Ltot = sum(spans)
        kg = float(rawnum((spec.get("ice") or {}).get("kg_per_m", 0.0)) or 0.0)
        if un.get("stages"):
            m_unl = 0.0
            for st in un["stages"]:
                a = float(rawnum(st.get("s_from", 0.0)))
                b = float(rawnum(st.get("s_to", Ltot)))
                m_unl += kg * (b - a)
        elif un:
            a = float(rawnum(un.get("s_from", un.get("x_from", 0.0))))
            b = float(rawnum(un.get("s_to", un.get("x_to", Ltot))))
            m_unl = kg * (b - a)
        else:
            m_unl = 0.0
        W_unl = m_unl * G

        col_sy = head.index("RF_SY_N") if "RF_SY_N" in head else None
        sy = [fnum(r[col_sy]) for r in data] if col_sy is not None else []
        tail_n = max(5, len(sy) // 10)
        tail = [v for v in sy[-tail_n:] if v is not None]
        sy0 = sy[0] if sy and sy[0] is not None else None

        if W_TOTAL and W_unl >= 0 and tail:
            exp_sy = W_TOTAL - W_unl
            err = abs(sum(tail) / len(tail) - exp_sy) / W_TOTAL
            if err <= args.err_tol:
                add("PASS", "unload-step",
                    f"末段平均 ΣRF_Y={sum(tail)/len(tail)/1e3:.2f} kN，"
                    f"期望 W_TOTAL−卸载冰重={exp_sy/1e3:.2f} kN（含 {m_unl:.1f} kg 冰），偏差 {err*100:.2f}%")
            else:
                add("BLOCK", "unload-step",
                    f"末段平均 ΣRF_Y={sum(tail)/len(tail)/1e3:.2f} kN vs 期望 {exp_sy/1e3:.2f} kN，"
                    f"偏差 {err*100:.2f}% > {args.err_tol*100:g}%：卸载质量对不上"
                    "（EKILL 是否真杀到冰单元？UNL_N 与 N_UNL 是否不等？）")
        if W_TOTAL and sy0 is not None:
            # 首帧已卸载，所以要比的是卸载后的总重，不是 W_TOTAL
            exp0 = W_TOTAL - W_unl
            e0 = abs(sy0 - exp0) / W_TOTAL
            lvl = "PASS" if e0 <= args.err_tol else "BLOCK"
            add(lvl, "static-balance",
                f"首帧 ΣRF_Y={sy0/1e3:.2f} kN，卸载后应为 "
                f"(W_TOTAL {W_TOTAL/1e3:.2f} − 冰重 {W_unl/1e3:.2f})={exp0/1e3:.2f} kN，偏差 {e0*100:.2f}%")
            if sy0 > W_TOTAL * 1.02:
                add("BLOCK", "static-balance", "首帧支反力大于总重：冰质量单元没被 EKILL（t=0 卸载段没生效）")

        # ---------- 5 垂度
        col_uy = head.index("UY_MID_m") if "UY_MID_m" in head else None
        sags = [float(rawnum(s)) for s in (spec.get("geometry") or {}).get("sag", [])]
        if col_uy is not None and sags and data:
            uy0 = fnum(data[0][col_uy])
            # 跨中节点落在哪一跨：按累计弧长定位（params 里 NID_MID 只给编号，用几何判断）
            mid_s = Ltot / 2.0
            acc, span_idx = 0.0, 0
            for i, L in enumerate(spans):
                if acc <= mid_s <= acc + L:
                    span_idx = i
                    break
                acc += L
            f_exp = sags[span_idx]
            if uy0 is None:
                add("BLOCK", "sag", "跨中 UY 读不出")
            else:
                dev = abs(abs(uy0) - f_exp) / f_exp
                lvl = "PASS" if dev <= args.sag_tol else "BLOCK"
                add(lvl, "sag", f"首帧跨中 UY={uy0:.3f} m，规格跨{span_idx+1}垂度 f={f_exp:.3f} m，偏差 {dev*100:.2f}%"
                                + ("" if dev <= args.sag_tol else "：几何没建对（初张力与垂度不自洽，查 ΔT）"))
        elif col_uy is not None and not sags:
            add("WARN", "sag", "spec_used.json 里没有 geometry.sag，无法对账垂度")

        # ---------- 6 job.out 交叉核对（有就读，没有不算失败）
        if has_jobout:
            out = (case / "job.out").read_text(encoding="utf-8", errors="replace")
            nsolve = len(re.findall(r"^\s*\*\*\*\*\*.*SOLUTION", out, re.I | re.M)) or out.count("SOLVE")
            errs = len(re.findall(r"^\s*\*\*\* ERROR", out, re.M))
            warns_ = len(re.findall(r"^\s*\*\*\* WARNING", out, re.M))
            lvl = "PASS" if errs == 0 else "BLOCK"
            add(lvl, "job.out", f"ERROR {errs} 条、WARNING {warns_} 条、SOLVE 出现 {nsolve} 次")
            m = re.search(r"ERR_W\s*=\s*([\d.E+-]+)", out)
            if m:
                v = float(m.group(1).replace("D", "E"))
                add("PASS" if v <= args.err_tol else "BLOCK", "static-residual-out",
                    f"job.out 的卸载前静力残差 ERR_W={v*100:.3f}%（判据 {args.err_tol*100:g}%）")
        else:
            add("WARN", "job.out", "没有 job.out：只按 CSV 判；静力残差 ERR_W 无法从日志复核")

    # ---------- 汇总
    nblk = sum(1 for r in rows if r[0] == "BLOCK")
    nw = sum(1 for r in rows if r[0] == "WARN")
    status = "BLOCK" if nblk else ("WARN" if nw else "PASS")

    lines = [f"accept.txt —— {case}", f"状态：{status}（BLOCK {nblk} / WARN {nw} / PASS {len(rows)-nblk-nw}）", ""]
    for level, cid, detail in rows:
        mark = {"PASS": "[ ok ]", "WARN": "[warn]", "BLOCK": "[BLOCK]"}[level]
        lines.append(f"{mark} {cid:18s} {detail}")
    lines += ["",
              "判读：BLOCK 不许进下一道门；WARN 必须在报告里写下接受它的理由。",
              "本文件由 check_results.py 生成，可整段贴进交付报告。"]
    (case / "accept.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (case / "accept.json").write_text(json.dumps(
        {"status": status, "case": str(case), "generated_by": "check_results.py",
         "counts": {"block": nblk, "warn": nw, "pass": len(rows) - nblk - nw},
         "checks": [{"id": c, "level": l, "detail": d} for l, c, d in rows]},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n".join(lines[:1]))
    for level, cid, detail in rows:
        mark = {"PASS": "  ok ", "WARN": " WARN", "BLOCK": "BLOCK"}[level]
        print(f"[{mark}] {cid:18s} {detail}")
    print(f"\n{status}：写到 {case/'accept.txt'}")
    return 1 if nblk else 0


if __name__ == "__main__":
    raise SystemExit(main())
