#!/usr/bin/env python3
"""frame_model.py —— 通用杆系/梁系的共用前端（被 gen_frame.py 与 frame_solve.py 共用）。

一条硬规矩（2.5.0 的教训）：几何、截面属性、等效节点荷载、约束这几件事**只写一遍**。
生成 APDL 的和做数值求解的必须调同一批函数，否则又会出现"两套口径各自算"。

输入 `structure.json` 字段见 references/general-structures.md。要点：
    nodes[]    id, x,y,z, fix:[UX,UY,UZ,ROTX,ROTY,ROTZ]
    members[]  id, i, j, kind: beam|truss, section, load:{w, dir}
    sections[] id, kind: rect|ctube|csolid|asec|link, material, 尺寸
    materials[] id, E, nu, rho, alpha

截面性质（A/Iy/Iz/J）与 ANSYS 的对应关系必须与手册一致：
    RECT   SECDATA,B,H        → A=B·H, Iz=B·H³/12, Iy=H·B³/12
    CTUBE  SECDATA,Ri,Ro      → A=π(Ro²−Ri²), I=π(Ro⁴−Ri⁴)/4, J=2I
    CSOLID SECDATA,R          → A=πR², I=πR⁴/4, J=2I
    ASEC   SECDATA,A,Iyy,Iyz,Izz,Iw,J,... → 直接给
    link   SECDATA,A          → 只有 A
（SECDATA 顺序依据 R12 Command Reference PDF 1481–1484；见 references/general-structures.md）
"""
import json
import math
from pathlib import Path

DOFS = ("UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ")
KINDS = ("beam", "truss")
SEC_KINDS = ("rect", "ctube", "csolid", "asec", "link")


class SpecError(SystemExit):
    pass


def load_structure(path):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"structure.json 不是合法 JSON：{path} 第 {e.lineno} 行第 {e.colno} 列 —— {e.msg}\n"
                         f"常见原因：记事本另存时带了 BOM（已兼容）、少逗号、用了中文引号。")
    st = dict(raw)
    st.setdefault("name", "frame_case")
    st.setdefault("materials", [{"id": "M1", "E": 2.1e11, "nu": 0.3, "rho": 7850.0, "alpha": 1.2e-5}])
    st.setdefault("sections", [])
    st.setdefault("nodes", [])
    st.setdefault("members", [])
    st.setdefault("analysis", {"type": "static"})
    st.setdefault("gravity", True)
    validate(st)
    return st


def validate(st):
    name = str(st["name"])
    if not name.replace("_", "").isalnum() or not name[:1].isalpha():
        raise SpecError(f"name='{name}' 不合法：只允许字母数字下划线，且以字母开头"
                        "（会写进 /FILNAME 与文件名）")
    if not st["nodes"]:
        raise SpecError("nodes 为空")
    if not st["members"]:
        raise SpecError("members 为空")
    mids = {m["id"] for m in st["materials"]}
    sids = {s["id"] for s in st["sections"]}
    nids = set()
    for n in st["nodes"]:
        if n["id"] in nids:
            raise SpecError(f"节点编号重复：{n['id']}")
        nids.add(n["id"])
        for d in n.get("fix", []):
            if d not in DOFS:
                raise SpecError(f"节点 {n['id']} 的固定自由度 '{d}' 不合法，只能是 {DOFS}")
    for s in st["sections"]:
        if s.get("kind") not in SEC_KINDS:
            raise SpecError(f"截面 {s['id']} 的 kind='{s.get('kind')}' 不合法，只能是 {SEC_KINDS}")
        if s.get("material") not in mids:
            raise SpecError(f"截面 {s['id']} 引用了不存在的材料 {s.get('material')}")
        sec_props(s)                                   # 尺寸非正会在这里报
    seen = set()
    for m in st["members"]:
        if m["id"] in seen:
            raise SpecError(f"单元编号重复：{m['id']}")
        seen.add(m["id"])
        if m["i"] not in nids or m["j"] not in nids:
            raise SpecError(f"单元 {m['id']} 引用了不存在的节点（{m['i']}→{m['j']}）")
        if m["i"] == m["j"]:
            raise SpecError(f"单元 {m['id']} 的 i 与 j 相同")
        if m.get("kind", "beam") not in KINDS:
            raise SpecError(f"单元 {m['id']} 的 kind='{m.get('kind')}' 不合法，只能是 {KINDS}")
        if m.get("section") not in sids:
            raise SpecError(f"单元 {m['id']} 引用了不存在的截面 {m.get('section')}")
    if len(st["nodes"]) and all(not n.get("fix") for n in st["nodes"]):
        raise SpecError("所有节点都没有约束（fix），模型会有刚体位移，必须先给边界条件")


def node_map(st):
    return {n["id"]: n for n in st["nodes"]}


def sec_props(s):
    """截面性质：A、Iy（绕局部 y，即 z 向弯曲）、Iz、J，以及 ANSYS SECDATA 值。"""
    k = s["kind"]
    if k == "rect":
        b, h = float(s["b"]), float(s["h"])
        if b <= 0 or h <= 0:
            raise SpecError(f"截面 {s['id']}: b/h 必须为正")
        return {"A": b * h, "Iy": h * b ** 3 / 12.0, "Iz": b * h ** 3 / 12.0,
                "J": b * h ** 3 * (1 / 3.0 - 0.21 * (h / b) * (1 - (h / b) ** 4 / 12.0)),
                "secd": f"{b:.6g},{h:.6g}", "subtype": "RECT"}
    if k == "ctube":
        ri, ro = float(s["ri"]), float(s["ro"])
        if not 0 < ri < ro:
            raise SpecError(f"截面 {s['id']}: 需要 0 < ri < ro")
        a = math.pi * (ro ** 2 - ri ** 2)
        i = math.pi * (ro ** 4 - ri ** 4) / 4.0
        return {"A": a, "Iy": i, "Iz": i, "J": 2 * i,
                "secd": f"{ri:.6g},{ro:.6g}", "subtype": "CTUBE"}
    if k == "csolid":
        r = float(s["r"])
        if r <= 0:
            raise SpecError(f"截面 {s['id']}: r 必须为正")
        a = math.pi * r ** 2
        i = math.pi * r ** 4 / 4.0
        return {"A": a, "Iy": i, "Iz": i, "J": 2 * i, "secd": f"{r:.6g}", "subtype": "CSOLID"}
    if k == "asec":
        need = ("A", "Iy", "Izz", "J")
        for f in need:
            if float(s.get(f, 0)) <= 0:
                raise SpecError(f"截面 {s['id']}: asec 必须给正的 {need}")
        val = [s["A"], s.get("Iyy", s["Iy"]), s.get("Iyz", 0.0), s["Izz"],
               s.get("Iw", 0.0), s["J"], s.get("CGy", 0.0), s.get("CGz", 0.0),
               s.get("SHy", 0.0), s.get("SHz", 0.0)]
        return {"A": float(s["A"]), "Iy": float(s.get("Iyy", s["Iy"])),
                "Iz": float(s["Izz"]), "J": float(s["J"]),
                "secd": ",".join(f"{float(v):.6g}" for v in val), "subtype": "ASEC"}
    if k == "link":
        a = float(s.get("area", 0.0))
        if a <= 0:
            raise SpecError(f"截面 {s['id']}: link 需要正的 area")
        return {"A": a, "Iy": 0.0, "Iz": 0.0, "J": 0.0,
                "secd": f"{a:.6g}", "subtype": None}
    raise SpecError(f"未知截面类型 {k}")


def elem_axes(st, m):
    """局部坐标：ex 沿 i→j；ey 取全局 Y 在垂直 ex 平面上的投影（BEAM188 默认取向）；
    若杆件竖直（ex ∥ Y），改用全局 X 投影，避免退化。"""
    nm = node_map(st)
    a, b = nm[m["i"]], nm[m["j"]]
    dx, dy, dz = b["x"] - a["x"], b["y"] - a["y"], b["z"] - a["z"]
    L = math.sqrt(dx * dx + dy * dy + dz * dz)
    if L <= 0:
        raise SpecError(f"单元 {m['id']} 长度为零")
    ex = (dx / L, dy / L, dz / L)
    ref = (0.0, 1.0, 0.0)
    d = sum(e * r for e, r in zip(ex, ref))
    if abs(d) > 0.999:
        ref = (1.0, 0.0, 0.0)
        d = sum(e * r for e, r in zip(ex, ref))
    ey = tuple(r - d * e for e, r in zip(ex, ref))
    n = math.sqrt(sum(c * c for c in ey))
    ey = tuple(c / n for c in ey)
    ez = (ex[1] * ey[2] - ex[2] * ey[1],
          ex[2] * ey[0] - ex[0] * ey[2],
          ex[0] * ey[1] - ex[1] * ey[0])
    return ex, ey, ez, L


def consistent_loads(st, m, props):
    """杆件均布荷载 → 一致节点荷载（等效节点力 + 端弯矩）。

    load: {"w": 值, "dir": "UY"|"UX"|"UZ"|"-Y"...}，默认 -Y（竖向向下）。
    只支持沿全局坐标轴的均布荷载；给的不是轴方向就直接报错，不猜。
    """
    ld = m.get("load")
    if not ld:
        return {}
    nm = node_map(st)
    w = float(ld.get("w", 0.0))
    if w == 0:
        return {}
    d = str(ld.get("dir", "-Y")).upper().replace("GLOBAL", "").strip("-+")
    sign = -1.0 if str(ld.get("dir", "-Y")).strip().startswith("-") else 1.0
    axis = {"X": 0, "Y": 1, "Z": 2}.get(d[-1:] if d else "")
    if axis is None:
        raise SpecError(f"单元 {m['id']} 的 load.dir='{ld.get('dir')}' 不支持，只接受 ±X/±Y/±Z")
    ex, ey, ez, L = elem_axes(st, m)
    base = [ex, ey, ez]
    # 全局方向在局部系的分量
    comp = [base[i][axis] * sign * w for i in range(3)]
    # 一致荷载：轴向均布按 L/2 分到两端；横向均布给 L/2 与 L²/12 端弯矩
    out = {m["i"]: [0.0] * 6, m["j"]: [0.0] * 6}
    out[m["i"]][0:3] = [c * L / 2.0 for c in comp]
    out[m["j"]][0:3] = [c * L / 2.0 for c in comp]
    # 横向均布在局部 y/z 上产生端弯矩：qy → 绕 local z 的 ±qL²/12，qz → 绕 local y 的 ±qL²/12
    qy, qz = comp[1], comp[2]
    mi = [0.0, -qz * L * L / 12.0, +qy * L * L / 12.0]     # (绕 ex, ey, ez)
    mj = [0.0, +qz * L * L / 12.0, -qy * L * L / 12.0]
    for key, mloc in ((m["i"], mi), (m["j"], mj)):
        out[key][3] = mloc[0] * ex[0] + mloc[1] * ey[0] + mloc[2] * ez[0]
        out[key][4] = mloc[0] * ex[1] + mloc[1] * ey[1] + mloc[2] * ez[1]
        out[key][5] = mloc[0] * ex[2] + mloc[1] * ey[2] + mloc[2] * ez[2]
    return out


def node_loads(st):
    """所有节点的等效荷载（杆件均布荷载 + gravity 自重按体积力交给 ACEL，不在此重复）。"""
    nm = node_map(st)
    total = {nid: [0.0] * 6 for nid in nm}
    sp = {s["id"]: sec_props(s) for s in st["sections"]}
    for m in st["members"]:
        for nid, vec in consistent_loads(st, m, sp[m["section"]]).items():
            for i in range(6):
                total[nid][i] += vec[i]
    for ld in st.get("loads", []):
        nid = ld["node"]
        if nid not in total:
            raise SpecError(f"loads 引用了不存在的节点 {nid}")
        for i, k in enumerate(("FX", "FY", "FZ", "MX", "MY", "MZ")):
            total[nid][i] += float(ld.get(k, 0.0))
    return total


def beam_mass(st):
    """梁系总质量（用于自重对账）：Σ ρ·A·L。"""
    sp = {s["id"]: sec_props(s) for s in st["sections"]}
    mp = {m["id"]: m for m in st["materials"]}
    tot = 0.0
    for m in st["members"]:
        _, _, _, L = elem_axes(st, m)
        props = sp[m["section"]]
        rho = float(mp[props_mat(st, m)]["rho"])
        tot += rho * props["A"] * L
    return tot


def props_mat(st, m):
    for s in st["sections"]:
        if s["id"] == m["section"]:
            return s["material"]
    raise SpecError(f"单元 {m['id']} 的截面 {m['section']} 没有 material")
