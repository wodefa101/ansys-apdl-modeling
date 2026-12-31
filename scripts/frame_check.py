#!/usr/bin/env python3
"""frame_check.py —— 通用杆系/梁系的验收门（对应索链的 check_results.py 门 4）。

判据只有三条，但都是"错了后面全不可信"的那种：

    C1 数据完整：out_nodes.csv 有行、无 NaN/Inf、节点数与 structure_used.json 一致
    C2 竖向反力对账：ΣFY(约束节点) 与 FY_EXPECT=（gravity?自重:0）+Σ外载 FY 差 < 1%
    C3 位移与独立解一致：最大合位移与 frame_solve 的 ref.json 差 < 3%
       （不给 --ref 时退化为"量级检查"：最大位移 < 跨度的 1/20，超了只 WARN 不拦）

用法:
    python3 frame_check.py run/f1                     # 用目录里的 structure_used.json 重算期望值
    python3 frame_check.py run/f1 --ref run/f1/ref.json
退出码: 0 通过（可能带 WARN）、1 有 BLOCK
"""
import argparse
import csv
import json
import math
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from frame_model import beam_mass, load_structure, node_loads  # noqa: E402

G = 9.80665


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    bad = []
    for r in rows:
        for k, v in r.items():
            try:
                x = float(v)
            except (TypeError, ValueError):
                bad.append(f"节点 {r.get('NODE')} 的 {k}='{v}' 不是数")
                continue
            if x != x or abs(x) == float("inf"):
                bad.append(f"节点 {r.get('NODE')} 的 {k}={x}")
    return rows, bad


def main(argv=None):
    ap = argparse.ArgumentParser(description="通用杆系/梁系验收门")
    ap.add_argument("case", help="算例目录（含 out_nodes.csv 与 structure_used.json）")
    ap.add_argument("--ref", default=None, help="frame_solve --json 的输出，用于 C3")
    ap.add_argument("--tol-rf", type=float, default=1.0, help="C2 容差 %%（默认 1）")
    ap.add_argument("--tol-disp", type=float, default=3.0, help="C3 容差 %%（默认 3）")
    args = ap.parse_args(argv)

    case = Path(args.case)
    csv_p = case / "out_nodes.csv"
    st_p = case / "structure_used.json"
    rows_out = []
    ok = True

    def rec(cid, level, item, detail):
        rows_out.append((cid, level, item, detail))

    # ---- 期望值（用生成时同一套函数重算，不读 params.mac 的符号值）
    fy_expect = None
    n_nodes = None
    span = None
    if st_p.is_file():
        st = load_structure(st_p)
        nl = node_loads(st)
        fy_app = sum(v[1] for v in nl.values())
        mass = beam_mass(st)
        fy_expect = (mass * G if st.get("gravity", True) else 0.0) - fy_app
        n_nodes = len(st["nodes"])
        xs = [float(n["x"]) for n in st["nodes"]]
        ys = [float(n["y"]) for n in st["nodes"]]
        zs = [float(n["z"]) for n in st["nodes"]]
        span = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
        fixed = {n["id"] for n in st["nodes"] if n.get("fix")}
    else:
        fixed = set()

    if not csv_p.is_file():
        rec("C1", "BLOCK", "结果文件", f"缺 {csv_p.name}（求解没跑完或目录不对）")
        rows = []
        bad = []
    else:
        rows, bad = read_csv(csv_p)

    # ---- C1 数据完整
    if csv_p.is_file():
        ok_rows = len(rows) > 0
        ok_nodes = n_nodes is None or len(rows) == n_nodes
        rec("C1", "PASS" if (ok_rows and ok_nodes and not bad) else "BLOCK", "数据完整",
            f"{len(rows)} 行"
            + (f"、应有 {n_nodes} 行" if n_nodes is not None else "")
            + (f"；坏值 {len(bad)} 处：{bad[0]}" if bad else "")
            + ("" if ok_rows else "；文件只有表头"))

    # ---- C2 竖向反力
    if rows and fy_expect is not None and fixed:
        s = 0.0
        got = 0
        for r in rows:
            try:
                if int(float(r["NODE"])) in fixed:
                    s += float(r["FY_N"])
                    got += 1
            except (KeyError, ValueError):
                continue
        if got == 0:
            rec("C2", "BLOCK", "竖向反力对账", "CSV 里找不到约束节点的 FY_N（列名或约束集不对）")
        else:
            err = abs(s - fy_expect) / abs(fy_expect) * 100.0 if fy_expect else 0.0
            lvl = "PASS" if err <= args.tol_rf else "BLOCK"
            rec("C2", lvl, "竖向反力对账",
                f"ΣFY={s:.1f} N vs 期望 {fy_expect:.1f} N（差 {err:.3f}%）")

    # ---- C3 位移与独立解
    umax = None
    if rows:
        vals = []
        for r in rows:
            try:
                ux, uy, uz = float(r["UX_m"]), float(r["UY_m"]), float(r["UZ_m"])
            except (KeyError, ValueError):
                raise SystemExit("CSV 缺少 UX_m/UY_m/UZ_m 列，无法算合位移")
            vals.append(math.sqrt(ux * ux + uy * uy + uz * uz))
        umax = max(vals) if vals else 0.0
    if umax is not None and args.ref and Path(args.ref).is_file():
        ref = json.loads(Path(args.ref).read_text(encoding="utf-8-sig"))
        u_ref = float(ref["u_max"])
        err = abs(umax - u_ref) / u_ref * 100.0 if u_ref else 0.0
        lvl = "PASS" if err <= args.tol_disp else "BLOCK"
        rec("C3", lvl, "位移与独立解一致",
            f"{umax * 1e3:.4f} mm vs frame_solve {u_ref * 1e3:.4f} mm（差 {err:.2f}%）")
    elif umax is not None:
        lvl = "PASS"
        msg = f"最大合位移 {umax * 1e3:.4f} mm（未给 --ref，只做量级检查）"
        if span and umax > span / 20.0:
            lvl, msg = "WARN", msg + f"；已超跨度/20={span / 20 * 1e3:.1f} mm，线性小变形假设可疑"
        rec("C3", lvl, "位移量级", msg)

    # ---- 输出
    print(f"== frame_check: {case} ==")
    for cid, level, item, detail in rows_out:
        print(f"  {cid} {level:5s} {item}：{detail}")
    nblk = sum(1 for r in rows_out if r[1] == "BLOCK")
    nwarn = sum(1 for r in rows_out if r[1] == "WARN")
    print(f"\n结论：BLOCK {nblk} 项、WARN {nwarn} 项 -> {'不通过' if nblk else '通过'}")
    (case / "accept.json").write_text(json.dumps(
        {"case": str(case), "checks": [{"id": a, "level": b, "item": c, "detail": d}
                                       for a, b, c, d in rows_out],
         "block": nblk, "warn": nwarn}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (case / "accept.txt").write_text(
        "\n".join(f"{a}\t{b}\t{c}\t{d}" for a, b, c, d in rows_out) + "\n", encoding="utf-8")
    return 1 if nblk else 0


if __name__ == "__main__":
    sys.exit(main())
