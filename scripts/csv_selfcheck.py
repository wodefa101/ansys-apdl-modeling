#!/usr/bin/env python3
"""csv_selfcheck.py —— APDL 后处理导出的 CSV 自检（写结论前跑）。

检查项：
  * 表头存在、字段名唯一、指定列存在
  * 行数与空值/NaN
  * 时间列单调不减、无重复时标，并给出步长统计
  * 每个给定字段的 首值/末值/极值/极值时标

用法:
    python3 csv_selfcheck.py out_time.csv --time TIME_s --field UY_MID_m --field RF_X1_N
    python3 csv_selfcheck.py out.csv --time TIME_s --expect-rows 2001
退出码: 硬错误（缺列/空值/非单调）为 1，否则 0。
"""
import argparse
import csv
import math
import sys
from pathlib import Path


def to_float(s):
    s = (s or "").strip()
    if s == "":
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return None if math.isnan(v) else v


def main(argv=None):
    ap = argparse.ArgumentParser(description="CSV 自检")
    ap.add_argument("csv_file")
    ap.add_argument("--time", default=None, help="时间列字段名")
    ap.add_argument("--field", action="append", default=[], help="要统计的字段，可重复")
    ap.add_argument("--expect-rows", type=int, default=None, help="期望数据行数")
    ap.add_argument("--expect-t-end", type=float, default=None, help="期望末时刻（s）")
    args = ap.parse_args(argv)

    p = Path(args.csv_file)
    if not p.is_file():
        print(f"ERROR: 找不到 {p}")
        return 1

    with p.open(newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        print("ERROR: 空文件")
        return 1

    header = [h.strip() for h in rows[0]]
    data = [r for r in rows[1:] if any(c.strip() for c in r)]
    hard = []

    print(f"文件: {p}")
    print(f"表头: {header}")
    print(f"数据行: {len(data)}")

    if not data:
        # 只有表头 = 没导出任何结果（*VWRITE 未执行 / 后处理没跑 / 文件是旧的）
        print("\n硬错误:")
        print("  - 数据行为 0：只有表头，没有任何结果行")
        return 1
    if len(set(header)) != len(header):
        hard.append("表头存在重名字段")
    if args.expect_rows is not None and len(data) != args.expect_rows:
        hard.append(f"行数 {len(data)} 与期望 {args.expect_rows} 不一致")
    if any(len(r) != len(header) for r in data):
        bad = sum(1 for r in data if len(r) != len(header))
        hard.append(f"{bad} 行的列数与表头不一致（*VWRITE 格式串与变量数不匹配的典型症状）")

    idx = {name: i for i, name in enumerate(header)}

    def column(name):
        if name not in idx:
            hard.append(f"缺少字段 {name}")
            return []
        i = idx[name]
        vals, empty = [], 0
        for r in data:
            v = to_float(r[i]) if i < len(r) else None
            if v is not None and (v != v or v in (float("inf"), float("-inf"))):
                hard.append(f"字段 {name} 出现 NaN/Inf（发散或除零的典型症状）")
                v = None
            if v is None:
                empty += 1
            else:
                vals.append(v)
        if empty:
            hard.append(f"字段 {name} 有 {empty} 个空值/非数值")
        return vals

    if args.time:
        t = column(args.time)
        if len(t) >= 2:
            diffs = [b - a for a, b in zip(t, t[1:])]
            non_mono = sum(1 for d in diffs if d < -1e-12)
            zero = sum(1 for d in diffs if abs(d) <= 1e-12)
            if non_mono:
                hard.append(f"时间列有 {non_mono} 处倒退，检查 AUTOTS 与 SET,NEXT 的使用")
            if zero:
                hard.append(f"时间列有 {zero} 处重复时标，会导致后处理重复计数")
            if diffs:
                ds = [d for d in diffs if d > 0]
                if ds:
                    print(f"时间步长: min={min(ds):.6g} max={max(ds):.6g} "
                          f"均值={sum(ds)/len(ds):.6g} {'(等距)' if abs(max(ds)-min(ds)) < 1e-9*max(ds) else '(不等距，按时间列对齐)'}")
            print(f"时间范围: {t[0]:.6g} -> {t[-1]:.6g}")
            if abs(t[0]) > 1e-12:
                hard.append(f"时间列首值 {t[0]:.6g} 不为 0：静力段被并进了时程，或列取错")
            if args.expect_t_end and abs(t[-1] - args.expect_t_end) > 1e-6 * max(abs(args.expect_t_end), 1.0):
                hard.append(f"末时刻 {t[-1]:.6g} 与期望 {args.expect_t_end:g} 不一致")

    for name in args.field:
        v = column(name)
        if not v:
            continue
        imax = max(range(len(v)), key=lambda i: v[i])
        imin = min(range(len(v)), key=lambda i: v[i])
        print(f"[{name}] 首={v[0]:.6g} 末={v[-1]:.6g} "
              f"max={v[imax]:.6g}@i{imax} min={v[imin]:.6g}@i{imin}")

    if hard:
        print("\n硬错误:")
        for h in hard:
            print(f"  - {h}")
        return 1

    print("\n结构检查通过。仍须人工确认：首末值与静力解一致、峰值时刻物理上说得通、"
          "报告里给出采样间隔。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
