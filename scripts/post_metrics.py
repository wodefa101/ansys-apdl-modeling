#!/usr/bin/env python3
"""post_metrics.py —— 脱冰动力特征指标（读 out_time.csv，出 metrics.json + metrics.md）。

为什么单独一个脚本：跳高、动力超调、阻尼比这些量有约定俗成的口径，手算一次一个样。
这里把口径写死，每个字段标 `RAW`（直接读）/ `CALC`（算式）/ `FIT`（从时程拟合），
二次分析的数不许写成"模型算出来的"。

口径（与课题约定一致）：
    u_pre   = 时程首帧的 UY（t≈0+，已卸载，是"卸载前平衡"的读数）
    u_post  = 末段平均 UY（平衡位置，窗口默认末 10%，窗口可变要报敏感性）
    J_s     = u_post − u_pre          静力抬升（CALC）
    J_d     = u_max  − u_post         动力超调（CALC）
    K_d     = J_d / J_s               动力放大系数（CALC，J_s≈0 时不给数）
    T_d     = 卸载后 UY 过平衡点的相邻同向穿越间隔中位数（FIT）
    ζ       = α/√(α²+(4π/T_d)²)      （CALC，α 为质量比例阻尼；不用 αT/4π 的近似式）
    H_min   = |RF_X1| 的最小值（RAW）；同时报"卸载完成后"的最小值，别混成一个数

注意：J_s、J_d 都是竖向位移（−Y 重力，向上为正）。UY 向上跳 = J_d > 0。

用法:
    python3 post_metrics.py run/case1/out_time.csv --alpha 0.05
    python3 post_metrics.py out_time.csv --eq-window 0.2   # 平衡位置取末 20%
退出码: 缺列/无数据为 1
"""
import argparse
import json
import math
import statistics
from pathlib import Path


def load(path):
    lines = [ln for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    if len(lines) < 2:
        raise SystemExit(f"{path} 只有表头，没有数据")
    head = [h.strip() for h in lines[0].split(",")]
    cols = {h: [] for h in head}
    for ln in lines[1:]:
        parts = [p.strip() for p in ln.split(",")]
        for h, p in zip(head, parts):
            try:
                cols[h].append(float(p))
            except ValueError:
                cols[h].append(float("nan"))
    return head, cols


def cross_periods(t, v):
    """v 向上穿越 0 的时刻列表 → 相邻间隔。"""
    ups = []
    for i in range(1, len(v)):
        if v[i - 1] <= 0 < v[i]:
            # 线性插值到穿越点
            denom = v[i] - v[i - 1]
            frac = -v[i - 1] / denom if denom else 0.0
            ups.append(t[i - 1] + frac * (t[i] - t[i - 1]))
    return ups


def local_maxima(t, v, t_from):
    out = []
    for i in range(1, len(v) - 1):
        if t[i] >= t_from and v[i] > v[i - 1] and v[i] >= v[i + 1]:
            out.append(i)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="脱冰动力特征指标")
    ap.add_argument("csv_file")
    ap.add_argument("--time", default="TIME_s")
    ap.add_argument("--uy", default="UY_MID_m")
    ap.add_argument("--rf", default="RF_X1_N")
    ap.add_argument("--alpha", type=float, default=None, help="质量比例阻尼 1/s；不给则跳过 ζ")
    ap.add_argument("--eq-window", type=float, default=0.1, help="平衡位置取末段比例，默认 0.1")
    ap.add_argument("--out", default=None, help="输出前缀（默认与 csv 同目录同名）")
    args = ap.parse_args(argv)

    head, c = load(args.csv_file)
    for k in (args.time, args.uy):
        if k not in c:
            raise SystemExit(f"CSV 没有列 {k}，现有列：{head}")
    t, u = c[args.time], c[args.uy]
    n = len(t)
    if n < 20:
        raise SystemExit(f"只有 {n} 帧，太短，做不了动力特征")

    u_pre = u[0]
    win = max(3, int(round(n * args.eq_window)))
    u_post = statistics.fmean(u[-win:])
    u_post_sd = statistics.pstdev(u[-win:])
    u_max, i_max = max(u), max(range(n), key=lambda i: u[i])
    u_min, i_min = min(u), min(range(n), key=lambda i: u[i])

    J_s = u_post - u_pre
    J_d = u_max - u_post
    K_d = (J_d / J_s) if abs(J_s) > 1e-6 else float("nan")

    # 稳态周期：去掉平衡位置后找上穿
    v = [x - u_post for x in u]
    ups = cross_periods(t, v)
    T_d = statistics.median([b - a for a, b in zip(ups, ups[1:])]) if len(ups) >= 3 else float("nan")

    # 首峰 / 二峰（相对平衡位置）
    peaks = local_maxima(t, v, t[0] + 1e-9)
    t_p1 = t[i_max]
    t_p2 = float("nan")
    for i in peaks:
        if t[i] > t_p1 + 1e-9 and v[i] < v[i_max]:
            t_p2 = t[i]
            break

    zeta = float("nan")
    if args.alpha is not None and not math.isnan(T_d):
        w = 4.0 * math.pi / T_d
        zeta = args.alpha / math.sqrt(args.alpha ** 2 + w ** 2)

    rf = c.get(args.rf, [])
    rf_abs = [abs(x) for x in rf if not math.isnan(x)] if rf else []
    H_min = min(rf_abs) if rf_abs else float("nan")
    H_eq = statistics.fmean(rf_abs[-win:]) if rf_abs else float("nan")
    t_half = 0.5 * t[-1]
    H_min_late = float("nan")
    if rf:
        i_half = next((i for i in range(n) if t[i] >= t_half), 0)
        late = [abs(x) for x in rf[i_half:] if not math.isnan(x)]
        H_min_late = min(late) if late else float("nan")

    m = {
        "file": str(args.csv_file),
        "frames": n,
        "t_end": t[-1],
        "eq_window_frac": args.eq_window,
        "u_pre": {"v": round(u_pre, 6), "unit": "m", "tag": "RAW", "note": "首帧 UY（t≈0+，已卸载）"},
        "u_post": {"v": round(u_post, 6), "unit": "m", "tag": "CALC",
                   "note": f"末 {args.eq_window*100:g}% 均值，窗口内标准差 {u_post_sd:.3g} m（越小越可信）"},
        "u_max": {"v": round(u_max, 6), "unit": "m", "tag": "RAW", "note": f"t={t[i_max]:.3f} s"},
        "u_min": {"v": round(u_min, 6), "unit": "m", "tag": "RAW", "note": f"t={t[i_min]:.3f} s"},
        "J_s": {"v": round(J_s, 6), "unit": "m", "tag": "CALC", "note": "u_post − u_pre（静力抬升）"},
        "J_d": {"v": round(J_d, 6), "unit": "m", "tag": "CALC", "note": "u_max − u_post（动力超调）"},
        "K_d": {"v": round(K_d, 4) if not math.isnan(K_d) else None, "unit": "-", "tag": "CALC",
                "note": "J_d/J_s；J_s≈0 时不给数"},
        "t_p1": {"v": round(t_p1, 4), "unit": "s", "tag": "RAW", "note": "u_max 时刻（首峰）"},
        "t_p2": {"v": None if math.isnan(t_p2) else round(t_p2, 4), "unit": "s", "tag": "FIT",
                 "note": "首峰后第一个局部极大"},
        "T_d": {"v": None if math.isnan(T_d) else round(T_d, 4), "unit": "s", "tag": "FIT",
                "note": f"过平衡点同向穿越间隔中位数（{len(ups)} 次上穿）"},
        "zeta": {"v": None if math.isnan(zeta) else round(zeta, 5), "unit": "-", "tag": "CALC",
                 "note": "ζ=α/√(α²+(4π/T_d)²)" if args.alpha is not None else "未给 α，跳过"},
        "H_min": {"v": None if math.isnan(H_min) else round(H_min, 2), "unit": "N", "tag": "RAW",
                  "note": "全过程 |RF_X1| 最小值"},
        "H_min_after_half": {"v": None if math.isnan(H_min_late) else round(H_min_late, 2), "unit": "N",
                             "tag": "CALC", "note": "卸载后半程 |RF_X1| 最小值（别与全过程混用）"},
        "H_eq": {"v": None if math.isnan(H_eq) else round(H_eq, 2), "unit": "N", "tag": "CALC",
                 "note": "末段 |RF_X1| 均值（平衡张力）"},
    }

    prefix = Path(args.out) if args.out else Path(args.csv_file).with_suffix("")
    Path(str(prefix) + "_metrics.json").write_text(
        json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def g(k):
        e = m[k]
        return "—" if e["v"] is None else f"{e['v']:.4g} {e['unit']}"

    md = [f"# 动力特征指标：`{Path(args.csv_file).name}`", "",
          f"- 帧数 {n}，时长 {t[-1]:.3f} s，平衡窗口末 {args.eq_window*100:g}%（窗口标准差 {u_post_sd:.3g} m）",
          "", "| 指标 | 值 | 标记 | 口径 |", "|---|---|---|---|"]
    for k in ("u_pre", "u_post", "u_max", "u_min", "J_s", "J_d", "K_d",
              "t_p1", "t_p2", "T_d", "zeta", "H_min", "H_min_after_half", "H_eq"):
        md.append(f"| `{k}` | {g(k)} | {m[k]['tag']} | {m[k]['note']} |")
    if args.alpha is None:
        md.append("\n> 没给 `--alpha`，ζ 未算。α 从 `params.mac` 的 `SOL_ALPHA` 或规格 `damping.alpha` 取。")
    if not math.isnan(T_d) and T_d > 0 and t[-1] < 2.0 * T_d:
        md.append(f"\n> 观察窗 {t[-1]:.2f} s 不到 2 个周期（T_d≈{T_d:.2f} s），ζ 与平衡位置都还不稳，加长 t_end 再算。")
    Path(str(prefix) + "_metrics.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print("\n".join(md[:3]))
    for k in ("J_s", "J_d", "K_d", "t_p1", "t_p2", "T_d", "zeta", "H_min", "H_min_after_half"):
        print(f"  {k:16s} {g(k):>16s}  [{m[k]['tag']}]")
    print(f"\n写到 {prefix}_metrics.json / {prefix}_metrics.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
