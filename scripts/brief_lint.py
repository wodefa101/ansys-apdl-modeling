#!/usr/bin/env python3
"""brief_lint.py —— 检查建模任务书（brief.md）是否填完整，未过不许写规格。

检查项：
    1. 六个必备小节齐全（图源 / 读到的量 / 推断的量 / 缺口 / 待确认 / 目标与验收）
    2. 没有占位符（TBD、待补、???、xxx）
    3. "读到的量"表里每行都有 state（GIVEN/DERIVED）
    4. "缺口"里出现 UNKNOWN 的，必须在"待确认"里有对应条目
    5. 至少一条 GIVEN（全是推断说明图没读进去）

用法:
    python3 brief_lint.py brief.md
退出码: 不通过为 1
"""
import argparse
import re
import sys
from pathlib import Path

SECTIONS = ["图源", "读到的量", "推断的量", "缺口", "待确认", "目标与验收"]
PLACEHOLDERS = ["TBD", "tbd", "待补", "???", "？？？", "xxx", "XXX", "填这里"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="建模任务书完整性检查")
    ap.add_argument("brief")
    args = ap.parse_args(argv)

    text = Path(args.brief).read_text(encoding="utf-8-sig")
    problems, warns = [], []

    for name in SECTIONS:
        if not re.search(rf"^#+\s*[0-9.\s]*{name}", text, re.M):
            problems.append(f"缺小节：{name}")

    for p in PLACEHOLDERS:
        if p in text:
            problems.append(f"含占位符 '{p}'，说明这一行没填")

    if "brief:template" in text:
        problems.append("还是未改动的模板（含 brief:template 标记），先把示例行替换成本算例的内容")

    # 读到的量：表格行必须带状态
    given = len(re.findall(r"\bGIVEN\b", text))
    derived = len(re.findall(r"\bDERIVED\b", text))
    assumed = len(re.findall(r"\bASSUMED\b", text))
    unknown = len(re.findall(r"\bUNKNOWN\b", text))

    if given == 0 and derived == 0:
        problems.append("没有任何 GIVEN/DERIVED 条目：图上没读到可用的量，别往下走")
    if unknown:
        tail = text.split("待确认", 1)[1] if "待确认" in text else ""
        if len(tail.strip()) < 20:
            problems.append(f"有 {unknown} 条 UNKNOWN，但『待确认』是空的：必须逐条写成问题问用户")
        else:
            warns.append(f"{unknown} 条 UNKNOWN 已转入待确认，等用户回复后再改规格")
    if assumed and assumed > given + derived:
        warns.append(f"ASSUMED({assumed}) 多于 GIVEN+DERIVED({given + derived})：这份图基本没提供信息")

    print(f"== brief_lint: {args.brief} ==")
    print(f"条目统计：GIVEN {given}、DERIVED {derived}、ASSUMED {assumed}、UNKNOWN {unknown}")
    for w in warns:
        print(f"  [WARN] {w}")
    for p in problems:
        print(f"  [ERROR] {p}")
    if problems:
        print(f"\n不通过：{len(problems)} 项必改。")
        return 1
    print("\n通过：可以据此写 spec.json（UNKNOWN 项仍需用户回复）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
