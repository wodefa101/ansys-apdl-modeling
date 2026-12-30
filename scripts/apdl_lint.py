#!/usr/bin/env python3
"""apdl_lint.py —— ANSYS APDL 宏的静态检查（建模前跑一遍）。

只做规则型检查，不解释 ANSYS 语义。发现的问题分两级：
  ERROR  一定会导致结果错误或求解失败
  WARN   大概率是陷阱，需人工确认

用法:
    python3 apdl_lint.py job.mac [more.mac ...]
退出码: 有 ERROR 时为 1，否则 0。
"""
import re
import sys
from pathlib import Path

SINGLE_LETTER_ASSIGN = re.compile(r"^\s*([A-Za-z])\s*=")
DO_START = re.compile(r"^\s*\*DO\s*,", re.I)
DO_END = re.compile(r"^\s*\*ENDDO\b", re.I)
IF_START = re.compile(r"^\s*\*IF\s*,", re.I)
IF_END = re.compile(r"^\s*\*ENDIF\b", re.I)
CFOPEN = re.compile(r"^\s*\*CFOPEN\b", re.I)
CFCLOS = re.compile(r"^\s*\*CFCLOS\b", re.I)
SELECT = re.compile(r"^\s*(ESEL|NSEL|LSEL|ASEL|VSEL|KSEL)\s*,", re.I)
ALLSEL = re.compile(r"^\s*ALLSEL\b", re.I)
SOLVE = re.compile(r"^\s*SOLVE\b", re.I)
STATUS = re.compile(r"^\s*\*STATUS\b", re.I)


def strip_comment(line: str) -> str:
    """去掉 ! 之后的注释；引号内的 ! 视为普通字符。"""
    out, in_quote = [], False
    for ch in line:
        if ch == "'":
            in_quote = not in_quote
        if ch == "!" and not in_quote:
            break
        out.append(ch)
    return "".join(out).rstrip()


def check_parens(code: str) -> bool:
    depth, in_quote = 0, False
    for ch in code:
        if ch == "'":
            in_quote = not in_quote
        elif not in_quote and ch == "(":
            depth += 1
        elif not in_quote and ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


MASS21_RC = {0: 6, 2: 1, 3: 2, 4: 1}   # KEYOPT(3) → 实常数个数（Element Reference 18.2）


def lint(path: Path):
    issues = []  # (line, level, msg)

    if any(ord(c) > 127 for c in str(path.resolve())):
        issues.append((0, "ERROR", f"路径含非 ASCII 字符，ANSYS 会静默失败: {path}"))

    raw = path.read_bytes()
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover
        return [((0), "ERROR", "无法解码文件")]

    if any(ord(c) > 127 for c in text):
        issues.append((0, "WARN", "文件含非 ASCII 字符（中文注释）。部分 ANSYS 版本对编码敏感，"
                                  "报错时先把注释改成英文再试"))

    lines = text.splitlines()
    code = [strip_comment(l) for l in lines]

    depth_do = depth_if = 0
    cf_open = 0
    saw_transient = False
    saw_link180 = False
    mass21_types, mass21_k3, r_counts, type_at_real, real_uses = {}, {}, {}, {}, []
    cur_type = None
    saw_sectype = False
    saw_outres = False
    saw_kbc0 = False
    saw_clear = None
    resume_lines = []
    selection_since_sel = []

    for idx, (orig, c) in enumerate(zip(lines, code), start=1):
        cu = c.strip()
        if not cu:
            continue

        # 括号配对（*GET / *VWRITE / 表达式）
        if not check_parens(c):
            issues.append((idx, "ERROR", "括号不配对，容易漏掉右括号"))

        if SINGLE_LETTER_ASSIGN.match(c):
            name = SINGLE_LETTER_ASSIGN.match(c).group(1)
            issues.append((idx, "WARN", f"单字母参数 '{name}' 可能与命令/循环变量冲突，改用 GEO_/MAT_/SOL_ 前缀"))

        if DO_START.match(cu):
            depth_do += 1
            parts = [p.strip() for p in cu.split(",")]
            if len(parts) >= 5:
                inc = parts[4]
                if inc and "." in inc and "NINT" not in inc.upper():
                    issues.append((idx, "ERROR",
                                   f"*DO 增量为非整数 '{inc}'：循环变量会取 1、1.5、2…，"
                                   f"拿它当实体编号时会被截断并重复覆盖，且不报错"))
            if len(parts) >= 4:
                upper = parts[3]
                if "." in upper and "NINT" not in upper.upper():
                    issues.append((idx, "WARN",
                                   f"*DO 上限为浮点 '{upper}'：循环停在不超过它的值，"
                                   f"确认边界是你想要的那个"))
        elif DO_END.match(cu):
            depth_do -= 1
            if depth_do < 0:
                issues.append((idx, "ERROR", "多余的 *ENDDO"))
                depth_do = 0

        if IF_START.match(cu):
            depth_if += 1
        elif IF_END.match(cu):
            depth_if -= 1
            if depth_if < 0:
                issues.append((idx, "ERROR", "多余的 *ENDIF"))
                depth_if = 0

        if CFOPEN.match(cu):
            cf_open += 1
            if any(ord(ch) > 127 for ch in cu):
                issues.append((idx, "ERROR", "*CFOPEN 文件名含非 ASCII 字符，写不出文件"))
            parts = [p.strip() for p in cu.split(",")]
            if len(parts) < 3 or not parts[2]:
                issues.append((idx, "WARN",
                               "*CFOPEN 未给扩展名（Ext 只在 Fname 为空时才默认成 CMD），"
                               "会生成无后缀文件；显式写 *CFOPEN,fname,CSV"))
        elif CFCLOS.match(cu):
            cf_open -= 1

        if re.match(r"^\s*ANTYPE\s*,\s*4\b", cu, re.I):
            saw_transient = True
        if re.match(r"^\s*OUTRES\b", cu, re.I):
            saw_outres = True
        if re.match(r"^\s*KBC\s*,\s*0\b", cu, re.I):
            saw_kbc0 = True
        if re.search(r"\bLINK180\b", cu, re.I):
            saw_link180 = True
        if re.match(r"^\s*SECTYPE\b", cu, re.I):
            saw_sectype = True
        if saw_link180 and re.match(r"^\s*R\s*,", cu, re.I) and not saw_sectype:
            issues.append((idx, "ERROR",
                           "LINK180 的截面积要用 SECTYPE,LINK + SECDATA 定义；"
                           "R,AREA 自 v14.5 起不再是文档接口，面积可能静默取默认值"))
        mm21 = re.match(r"^\s*ET\s*,\s*(\d+)\s*,\s*MASS21\b", cu, re.I)
        if mm21:
            mass21_types[int(mm21.group(1))] = idx
        mk3 = re.match(r"^\s*KEYOPT\s*,\s*(\d+)\s*,\s*3\s*,\s*(-?\d+)", cu, re.I)
        if mk3:
            mass21_k3[int(mk3.group(1))] = int(mk3.group(2))
        mt = re.match(r"^\s*TYPE\s*,\s*(\d+)", cu, re.I)
        if mt:
            cur_type = int(mt.group(1))
        mr = re.match(r"^\s*R\s*,\s*(\d+)\s*,(.*)$", cu, re.I)
        if mr:
            fields = [f for f in mr.group(2).split(",") if f.strip()]
            r_counts[int(mr.group(1))] = len(fields)
        mreal = re.match(r"^\s*REAL\s*,\s*(\d+)", cu, re.I)
        if mreal:
            setid = int(mreal.group(1))
            real_uses.append((idx, setid))
            type_at_real[setid] = cur_type
        if re.match(r"^\s*ESTIF\s*,\s*0(\.0*)?\s*$", cu, re.I):
            issues.append((idx, "ERROR", "ESTIF,0 会让被杀单元完全失去刚度，孤立节点处触发近零主元；保持默认值"))
        if re.match(r"^\s*RESUME\b", cu, re.I):
            resume_lines.append(idx)
        if re.match(r"^\s*/CLEAR\b", cu, re.I):
            if saw_clear is None:
                saw_clear = idx
            if depth_do > 0:
                issues.append((idx, "ERROR",
                               "/CLEAR 在 *DO 块内：会删掉全部参数（含循环变量），循环立刻失效"))

        if SELECT.match(cu):
            selection_since_sel.append(idx)
        elif ALLSEL.match(cu):
            selection_since_sel = []
        elif SOLVE.match(cu) and selection_since_sel:
            issues.append((idx, "WARN",
                           f"第 {selection_since_sel[0]} 行起改过选择集，SOLVE 前没有 ALLSEL，"
                           f"可能只解了子集"))
            selection_since_sel = []

        if re.match(r"^\s*\*VWRITE\b", cu, re.I):
            nxt = code[idx] if idx < len(code) else ""
            if not nxt.strip().startswith("("):
                issues.append((idx, "ERROR", "*VWRITE 下一行必须是格式串（以 ( 开头）"))
            else:
                fmt = nxt.strip()
                if len(fmt) > 80:
                    issues.append((idx, "WARN", "格式串超过 80 字符，手册限定上限 80"))
                for m in re.finditer(r"(?<![A-Za-z])A\s*(\d+)", fmt):
                    if int(m.group(1)) > 8:
                        issues.append((idx, "ERROR",
                                       f"字符串字段 {m.group(0)} 超过 A8：手册限定字符段最长 "
                                       f"8 个字符，表头会被截断/错位"))
                # 字段数必须与格式串一致，且字段之间要有 ,',', 分隔（写成 A8'A8 会错位且不报错）
                nf = _count_fields(cu)
                sep = fmt.count(",',',")
                if nf and sep != nf - 1:
                    issues.append((idx, "ERROR",
                                   f"*VWRITE 有 {nf} 个字段，但格式串里有 {sep} 个 ,',', 分隔"
                                   f"（应为 {max(nf-1, 0)} 个）：列会串位，ANSYS 不报错"))

    # MASS21：KEYOPT(3) 与实常数个数必须配套，否则质量只落到部分方向
    if mass21_types:
        for tid, where in mass21_types.items():
            k3 = mass21_k3.get(tid)
            if k3 is None:
                issues.append((where, "ERROR",
                               f"ET,{tid},MASS21 后没有 KEYOPT,{tid},3,<v>：默认 KEYOPT(3)=0 需要 6 个实常数"
                               f"（MASSX,MASSY,MASSZ,IXX,IYY,IZZ）。若只写 R,{tid},m，"
                               f"质量只等于 MASSX，另两向与转动惯量为 0；平面/三维索模型一般取 KEYOPT(3)=2"))
            elif k3 not in MASS21_RC:
                issues.append((where, "ERROR", f"KEYOPT(3)={k3} 不是 MASS21 的合法值（0/2/3/4）"))
    for idx, setid in real_uses:
        tid = type_at_real.get(setid)
        if tid not in mass21_types:
            continue
        k3 = mass21_k3.get(tid, 0)
        need = MASS21_RC.get(k3, 0)
        got = r_counts.get(setid, 0)
        if got != need:
            issues.append((idx, "ERROR",
                           f"MASS21（TYPE {tid}, KEYOPT(3)={k3}）应有 {need} 个实常数，"
                           f"R,{setid} 给了 {got} 个；个数不符时缺失项按 0 处理"))

    if depth_do > 0:
        issues.append((len(lines), "ERROR", f"*DO 与 *ENDDO 不配对，缺 {depth_do} 个 *ENDDO"))
    if depth_if > 0:
        issues.append((len(lines), "ERROR", f"*IF 与 *ENDIF 不配对，缺 {depth_if} 个 *ENDIF"))
    if cf_open > 0:
        issues.append((len(lines), "ERROR", f"*CFOPEN 未配 *CFCLOS，CSV 不会落盘（差 {cf_open} 个）"))

    if saw_transient and not saw_outres:
        issues.append((0, "WARN", "瞬态分析未显式 OUTRES，默认只存最后子步，事后取不到时程"))
    if saw_transient and saw_kbc0:
        issues.append((0, "WARN", "瞬态中出现 KBC,0（斜坡）；若是突变卸载，力会被摊开，改用 KBC,1"))
    if resume_lines and saw_clear and resume_lines[0] < saw_clear:
        issues.append((resume_lines[0], "ERROR",
                       "RESUME 出现在 /CLEAR 之前，/CLEAR 会清掉刚读入的模型；调整为先 /CLEAR 再 RESUME"))

    return issues


def _count_fields(line):
    """数 *VWRITE 的字段个数：逗号在引号外才算分隔。"""
    body = re.sub(r"^\*\s*\w+\s*,?\s*", "", line.strip())
    n, inq = 1, False
    for ch in body:
        if ch == "'":
            inq = not inq
        elif ch == "," and not inq:
            n += 1
    return n


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    total_err = 0
    for name in argv[1:]:
        p = Path(name)
        if not p.is_file():
            print(f"[跳过] 找不到文件: {p}")
            continue
        issues = lint(p)
        errs = [i for i in issues if i[1] == "ERROR"]
        total_err += len(errs)
        print(f"\n== {p} ==")
        if not issues:
            print("  未发现规则性问题。仍需人工过 references/verification-checklist.md")
            continue
        for line, level, msg in sorted(issues, key=lambda x: (x[0], x[1])):
            loc = f"L{line}" if line else "文件级"
            print(f"  [{level}] {loc}: {msg}")
        print(f"  -> ERROR {len(errs)} 项, WARN {len(issues) - len(errs)} 项")
    return 1 if total_err else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
