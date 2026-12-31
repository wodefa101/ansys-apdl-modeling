#!/usr/bin/env python3
"""gen_frame.py —— 通用杆系/梁系（桁架、刚架、支架、塔架）→ 成套 APDL 宏。

与 `gen_apdl.py`（索体系专项）并列的第二条生成链：
    索/导线/覆冰/卸载 → gen_apdl.py（含证据五态、验收门 4/5）
    梁/杆/刚架       → gen_frame.py（本脚本，通用结点-单元表驱动）

为什么做成"结点-单元表"：这是任何结构都能表达的最小公共形式，也正好是大模型从图纸上
读出来的东西（坐标 + 连接关系 + 截面 + 约束）。不需要先决定"这是桁架还是刚架"。

单元与截面的取法（全部有手册依据，见 references/general-structures.md）：
    kind=beam  → BEAM188 + SECTYPE,<n>,BEAM,<subtype>
    kind=truss → LINK180 + SECTYPE,<n>,LINK（只给面积）

用法:
    python3 gen_frame.py structure.json -o run/frame1
    python3 gen_frame.py structure.json -o run/frame1 --check     # 生成后跑 apdl_lint
先跑 `frame_solve.py structure.json` 看量级，再生成宏；两者读同一份 structure.json。
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frame_model import (DOFS, SpecError, elem_axes, load_structure,  # noqa: E402
                        node_loads, orientation_point, props_mat, sec_props)

G = 9.80665


class Buf:
    def __init__(self, header=None):
        self.lines = [header] if header else []

    def __call__(self, line=""):
        self.lines.append(line)

    def text(self):
        return "\n".join(self.lines).rstrip() + "\n"


ASCII_OUT = False


def check_ascii_dir(outdir: Path, allow: bool = False):
    if any(ord(c) > 127 for c in str(outdir)) and not allow:
        raise SystemExit(
            "输出目录含非 ASCII 字符，ANSYS 会静默失败：\n  " + str(outdir) +
            "\n请改用纯 ASCII 目录；只留档不求解时加 --allow-non-ascii。")


def asciify(text: str):
    out, dropped = [], 0
    for ln in text.splitlines():
        if any(ord(c) > 127 for c in ln):
            if ln.lstrip().startswith("!"):
                dropped += 1
                continue
            if "!" in ln:
                head = ln.split("!", 1)[0].rstrip()
                if head:
                    out.append(head)
                dropped += 1
                continue
            raise SystemExit(f"--ascii 无法自动处理含中文的数据行：{ln}")
        out.append(ln)
    return "\n".join(out).rstrip() + "\n", dropped


def num(x):
    return f"{float(x):.6g}"


def gen(st, outdir: Path):
    nm = {n["id"]: n for n in st["nodes"]}
    mats = st["materials"]
    secs = st["sections"]
    mat_idx = {m["id"]: i + 1 for i, m in enumerate(mats)}
    sec_idx = {s["id"]: i + 1 for i, s in enumerate(secs)}
    props = {s["id"]: sec_props(s) for s in secs}
    nl = node_loads(st)
    files = {}

    # ---------- params.mac ----------
    p = Buf("! params.mac —— 通用杆系/梁系；几何与连接在 01_model.mac，改这里只改数值")
    p(f"NNODE        = {len(st['nodes'])}")
    p(f"NELM         = {len(st['members'])}")
    p(f"NSEC         = {len(secs)}")
    p(f"NMAT         = {len(mats)}")
    total_mass = 0.0
    for m in st["members"]:
        pr = props[m["section"]]
        rho = float(next(x for x in mats if x["id"] == props_mat(st, m))["rho"])
        total_mass += rho * pr["A"] * elem_axes(st, m)[3]
    p(f"M_TOTAL      = {num(total_mass)}          ! kg，ΣρAL（自重对账基准）")
    p(f"W_TOTAL      = {num(total_mass * G)}      ! N，自重（gravity=false 时不施加，仅作参考）")
    fy_app = sum(v[1] for v in nl.values())
    # 反力 = 自重 - Σ外载（外载向下记为负，所以反力为正）
    fy_exp = (total_mass * G if st.get("gravity", True) else 0.0) - fy_app
    p(f"FY_APPLIED   = {num(fy_app)}          ! N，节点（含均布折算）FY 合计，向下为负")
    p(f"FY_EXPECT    = {num(fy_exp)}          ! N = 自重 - FY_APPLIED，即竖向反力合计")
    p()
    for m in mats:
        p(f"MAT_{mat_idx[m['id']]}_E   = {num(m['E'])}")
        p(f"MAT_{mat_idx[m['id']]}_NU  = {num(m.get('nu', 0.3))}")
        p(f"MAT_{mat_idx[m['id']]}_RHO = {num(m['rho'])}")
        p(f"MAT_{mat_idx[m['id']]}_ALP = {num(m.get('alpha', 1.2e-5))}")
    files["params.mac"] = p.text()

    # ---------- 01_model.mac ----------
    m = Buf("! 01_model.mac  节点/单元/截面/材料/约束/荷载")
    m("/PREP7")
    m("! ---- 单元类型：beam→BEAM188（Timoshenko 梁，6 DOF/节点）；truss→LINK180（只承轴力）----")
    kinds = {mm.get("kind", "beam") for mm in st["members"]}
    tid = {}
    nxt = 1
    for k in ("beam", "truss"):
        if k in kinds:
            tid[k] = nxt
            m(f"ET,{nxt},{'BEAM188' if k == 'beam' else 'LINK180'}")
            nxt += 1
    m()
    m("! ---- 截面：SECDATA 值顺序按 R12 Command Reference（RECT:B,H / CTUBE:Ri,Ro /"
      " CSOLID:R / ASEC:A,Iyy,Iyz,Izz,Iw,J,CGy,CGz,SHy,SHz / LINK:A）----")
    for s in secs:
        pr = props[s["id"]]
        sid = sec_idx[s["id"]]
        if pr["subtype"] is None:
            m(f"SECTYPE,{sid},LINK")
            m(f"SECDATA,{pr['secd']}")
        else:
            m(f"SECTYPE,{sid},BEAM,{pr['subtype']}")
            m(f"SECDATA,{pr['secd']}")
    m()
    for mat in mats:
        i = mat_idx[mat["id"]]
        m(f"MP,EX,{i},MAT_{i}_E")
        m(f"MP,PRXY,{i},MAT_{i}_NU")
        m(f"MP,DENS,{i},MAT_{i}_RHO")
        m(f"MP,ALPX,{i},MAT_{i}_ALP")
    m()
    m("! ---- 节点 ----")
    for n in st["nodes"]:
        m(f"N,{n['id']},{num(n['x'])},{num(n['y'])},{num(n['z'])}")
    m()
    # ---- BEAM188 定向节点：不写 K 时截面方位由默认规则定，接近全局 Z 的杆件会退化、斜杆可能绕错轴
    max_id = max(n["id"] for n in st["nodes"])
    k_of = {}
    for mb in st["members"]:
        if mb.get("kind", "beam") != "beam":
            continue
        if mb.get("k"):                      # 用户显式给的定向节点，直接用
            k_of[mb["id"]] = int(mb["k"])
            continue
        max_id += 1
        kx, ky, kz = orientation_point(st, mb)
        m(f"N,{max_id},{num(kx)},{num(ky)},{num(kz)}    ! 定向节点 K（单元 {mb['id']}）")
        k_of[mb["id"]] = max_id
    if k_of:
        m("! 上面这些 N 是定向节点：位于期望的截面局部 y 方向一侧，只用于定截面方位，不参与受力")
    m()
    m("! ---- 单元（TYPE/SECNUM/MAT 逐个显式给，不靠活动属性继承）----")
    for mb in st["members"]:
        k = mb.get("kind", "beam")
        s = next(x for x in secs if x["id"] == mb["section"])
        m(f"TYPE,{tid[k]}")
        m(f"SECNUM,{sec_idx[mb['section']]}")
        m(f"MAT,{mat_idx[s['material']]}")
        if k_of.get(mb["id"]):
            m(f"E,{mb['i']},{mb['j']},{k_of[mb['id']]}")
        else:
            m(f"E,{mb['i']},{mb['j']}")
    m()
    m("! ---- 约束 ----")
    any_fix = False
    for n in st["nodes"]:
        for d in n.get("fix", []):
            m(f"D,{n['id']},{d},0")
            any_fix = True
    if not any_fix:
        raise SpecError("没有任何约束，模型会有刚体位移")
    m()
    if st.get("gravity", True):
        m("! ---- 自重（体积力，材料密度已给）----")
        m("ACEL,0,9.80665,0")
        m()
    loads = {k: v for k, v in nl.items() if any(abs(x) > 0 for x in v)}
    if loads:
        m("! ---- 荷载：杆件均布荷载已折算为一致节点荷载（端弯矩一起给，否则挠度偏大）----")
        for nid, v in loads.items():
            fx, fy, fz, mx, my, mz = v
            if any(abs(x) > 0 for x in (fx, fy, fz)):
                m(f"F,{nid},FX,{num(fx)}")
                m(f"F,{nid},FY,{num(fy)}")
                m(f"F,{nid},FZ,{num(fz)}")
            if any(abs(x) > 0 for x in (mx, my, mz)):
                m(f"F,{nid},MX,{num(mx)}")
                m(f"F,{nid},MY,{num(my)}")
                m(f"F,{nid},MZ,{num(mz)}")
    files["01_model.mac"] = m.text()

    # ---------- 02_static.mac ----------
    s = Buf("! 02_static.mac  静力求解 + 反力对账")
    s("/SOLU")
    s("ANTYPE,0")
    s("PSTRES,OFF")
    s("! 大变形：位移/跨长 > 1/50 或结构靠几何刚度工作时才开；细长杆系建议开")
    s("NLGEOM,OFF")
    s("SOLVE")
    s(f"SAVE,{st['name']}_static,db")
    s("FINISH")
    s("/POST1")
    s("*GET,NDOF_N,ACTIVE,0,NODE,COUNT")
    fix_nodes = sorted({n["id"] for n in st["nodes"] if n.get("fix")})
    for j, nid in enumerate(fix_nodes):
        s(f"*GET,RY{j + 1},NODE,{nid},F,Y")
    s("RF_SUMY = " + "+".join(f"RY{j + 1}" for j in range(len(fix_nodes))))
    s("ERR_W = ABS(RF_SUMY-FY_EXPECT)/ABS(FY_EXPECT)")
    s("*STATUS,RF_SUMY")
    s("*STATUS,FY_EXPECT")
    s("*STATUS,ERR_W")
    s("! ---- 验收门（不是打印）：竖向反力对不上 自重+外载 的 1% 就判本次求解不可用 ----")
    s("*IF,ERR_W,GT,0.01,THEN")
    s("*MSG,ERROR,竖向反力合计与 FY_EXPECT 差超过 1%：荷载没加上、约束漏了，或重力方向反了")
    s("*ENDIF")
    s("FINISH")
    files["02_static.mac"] = s.text()

    # ---------- 04_post.mac ----------
    q = Buf("! 04_post.mac  逐节点位移与反力导出（字段名 <=8 字符）")
    q("FINISH")
    q("/POST1")
    q("*CFOPEN,out_nodes,CSV")
    q("T_NOW = 0.0            ! 静力单步：时间列恒 0，只为与 csv_selfcheck 的口径对齐")
    q("*VWRITE,'TIME_s','NODE','UX_m','UY_m','UZ_m','RX_rad','RY_rad','RZ_rad','FX_N','FY_N','FZ_N'")
    q("(A6,',',A6,',',A8,',',A8,',',A8,',',A8,',',A8,',',A8,',',A8,',',A8,',',A8)")
    for n in st["nodes"]:
        nid = n["id"]
        q(f"*GET,UX_{nid},NODE,{nid},U,X")
        q(f"*GET,UY_{nid},NODE,{nid},U,Y")
        q(f"*GET,UZ_{nid},NODE,{nid},U,Z")
        q(f"*GET,RX_{nid},NODE,{nid},ROT,X")
        q(f"*GET,RY_{nid},NODE,{nid},ROT,Y")
        q(f"*GET,RZ_{nid},NODE,{nid},ROT,Z")
        q(f"*GET,FX_{nid},NODE,{nid},F,X")
        q(f"*GET,FY_{nid},NODE,{nid},F,Y")
        q(f"*GET,FZ_{nid},NODE,{nid},F,Z")
        q(f"*VWRITE,T_NOW,{nid},UX_{nid},UY_{nid},UZ_{nid},RX_{nid},RY_{nid},RZ_{nid},"
          f"FX_{nid},FY_{nid},FZ_{nid}")
        q("(F10.4,',',I6,',',E16.8,',',E16.8,',',E16.8,',',E16.8,',',E16.8,',',E16.8,',',"
          "E16.8,',',E16.8,',',E16.8)")
    q("*CFCLOS")
    q("FINISH")
    files["04_post.mac"] = q.text()

    # ---------- run.mac ----------
    files["run.mac"] = ("! run.mac  顺序入口：建模 → 静力 → 导出\n"
                        "/CLEAR,NOSTART\n"
                        f"/FILNAME,{st['name']},1\n"
                        "*USE,01_model,mac\n"
                        "*USE,02_static,mac\n"
                        "*USE,04_post,mac\n")
    files["structure_used.json"] = json.dumps(st, ensure_ascii=False, indent=2) + "\n"

    outdir.mkdir(parents=True, exist_ok=True)
    managed = {"params.mac", "01_model.mac", "02_static.mac", "04_post.mac", "run.mac"}
    for n_ in sorted(n for n in managed - set(files) if (outdir / n).is_file()):
        (outdir / n_).unlink()
    if ASCII_OUT:
        n = 0
        for name in list(files):
            if name.endswith(".mac"):
                files[name], k = asciify(files[name])
                n += k
        print(f"  --ascii：丢弃中文注释 {n} 行")
    for name, text in files.items():
        (outdir / name).write_text(text, encoding="utf-8")
    return files, {"nodes": len(st["nodes"]), "members": len(st["members"]),
                   "mass": total_mass, "w": total_mass * G}


def main(argv=None):
    ap = argparse.ArgumentParser(description="通用杆系/梁系 → APDL")
    ap.add_argument("structure")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--check", action="store_true", help="生成后跑 apdl_lint")
    ap.add_argument("--ascii", action="store_true", help="宏里只留 ASCII（丢弃中文注释）")
    ap.add_argument("--allow-non-ascii", action="store_true", help="允许非 ASCII 输出目录")
    args = ap.parse_args(argv)

    st = load_structure(args.structure)
    out = Path(args.outdir)
    check_ascii_dir(out, args.allow_non_ascii)
    if args.ascii:
        global ASCII_OUT
        ASCII_OUT = True
    files, info = gen(st, out)
    print(f"== {st['name']} ==")
    for n_ in (st.get("_unit_notes") or []):
        print(f"  单位：{n_}")
    for w_ in (st.get("_scale_warns") or []):
        print(f"  [量级] {w_}")
    print(f"  文件：{', '.join(sorted(files))}")
    print(f"  规模：节点 {info['nodes']}、单元 {info['members']}、"
          f"总质量 {info['mass']:.1f} kg（自重 {info['w'] / 1e3:.2f} kN）")
    print("\n下一步：")
    print(f"  1) python3 apdl_lint.py {out}/*.mac")
    print(f"  2) python3 frame_solve.py {args.structure} --json {out}/ref.json   # 独立校核")
    print(f"  3) python3 run_ansys.py {out}/run.mac --dry-run        # 确认后去掉 --dry-run 真跑")
    print(f"  4) python3 frame_check.py {out} --ref {out}/ref.json     # 验收门（反力/位移/空 CSV）")

    if args.check:
        r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "apdl_lint.py")]
                           + [str(p) for p in sorted(out.glob("*.mac"))],
                           capture_output=True, text=True)
        print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:])
        return r.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
