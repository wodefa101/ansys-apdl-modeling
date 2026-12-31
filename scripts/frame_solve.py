#!/usr/bin/env python3
"""frame_solve.py —— 3D 杆系/梁系的直接刚度法求解（纯 stdlib，不需要 ANSYS）。

用途：
    1) 与 gen_frame.py 生成的 APDL **同一份 structure.json**，给出独立算出的位移与反力；
       ANSYS 结果出来后拿它对照，量级与符号错一眼就能看出来。
    2) 没有 ANSYS 的机器上也能先判"模型给得对不对"（约束够不够、荷载传到哪、挠度量级）。

单元与假定（写清楚，别当成 BEAM188 的等价物）：
    beam  ：12 自由度 Euler-Bernoulli 梁（轴向 EA/L、扭转 GJ/L、两向弯曲 4×4），
            **不含横向剪切变形**，所以深梁/短粗杆会偏刚；BEAM188 是 Timoshenko 梁，两者在
            L/h > 10 时差别 <1%，深梁要用 ANSYS 结果为准。
    truss ：只有轴向刚度（等价 LINK180）；其节点转动自由度用 1e-6·EA/L 的弹簧正则化，
            避免全零行导致奇异——该值不影响有荷载的平动自由度。
    局部坐标：ex 沿 i→j；ey 取全局 Y 在垂直 ex 平面上的投影（与 BEAM188 默认取向一致）；
    ex ∥ Y 的竖杆改用全局 X 投影。

用法:
    python3 frame_solve.py structure.json
    python3 frame_solve.py structure.json --node 5        # 只看某节点的位移/反力
退出码: 不通过（位移 NaN、约束不足、残差大）为 1
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frame_model import (DOFS, SpecError, elem_axes, load_structure,  # noqa: E402
                        node_loads, props_mat, sec_props)


def beam_local_k(E, G, A, Iy, Iz, J, L):
    """12×12 局部刚度：DOF 顺序 UX,UY,UZ,ROTX,ROTY,ROTZ（i 端 0-5，j 端 6-11）。"""
    k = [[0.0] * 12 for _ in range(12)]
    ea, gj = E * A / L, G * J / L
    k[0][0] = k[6][6] = ea
    k[0][6] = k[6][0] = -ea
    k[3][3] = k[9][9] = gj
    k[3][9] = k[9][3] = -gj
    # 弯曲（局部 y 向位移 v、绕 z 转动 θz；局部 z 向位移 w、绕 y 转动 θy）
    c = E * Iz / L ** 3
    bend = [[12 * c, 6 * L * c, -12 * c, 6 * L * c],
            [6 * L * c, 4 * L * L * c, -6 * L * c, 2 * L * L * c],
            [-12 * c, -6 * L * c, 12 * c, -6 * L * c],
            [6 * L * c, 2 * L * L * c, -6 * L * c, 4 * L * L * c]]
    idx = [1, 5, 7, 11]                      # v_i, θz_i, v_j, θz_j
    for a in range(4):
        for b in range(4):
            k[idx[a]][idx[b]] += bend[a][b]
    cz = E * Iy / L ** 3
    bend2 = [[12 * cz, -6 * L * cz, -12 * cz, -6 * L * cz],
             [-6 * L * cz, 4 * L * L * cz, 6 * L * cz, 2 * L * L * cz],
             [-12 * cz, 6 * L * cz, 12 * cz, 6 * L * cz],
             [-6 * L * cz, 2 * L * L * cz, 6 * L * cz, 4 * L * L * cz]]
    idx2 = [2, 4, 8, 10]                     # w_i, θy_i, w_j, θy_j
    for a in range(4):
        for b in range(4):
            k[idx2[a]][idx2[b]] += bend2[a][b]
    return k


def truss_local_k(E, A, L):
    k = [[0.0] * 12 for _ in range(12)]
    ea = E * A / L
    k[0][0] = k[6][6] = ea
    k[0][6] = k[6][0] = -ea
    tiny = 1e-6 * ea
    for d in (3, 4, 5, 9, 10, 11):
        k[d][d] = tiny
    return k


def transform(ex, ey, ez):
    """12×12 变换矩阵 T：全局 = Tᵀ · 局部。"""
    t = [[0.0] * 12 for _ in range(12)]
    R = [ex, ey, ez]
    for blk in (0, 6):
        for i in range(3):
            for j in range(3):
                t[blk + i][blk + j] = R[i][j]
        for i in range(3):
            for j in range(3):
                t[blk + 3 + i][blk + 3 + j] = R[i][j]
    return t


def solve(st):
    nm = {n["id"]: n for n in st["nodes"]}
    order = [n["id"] for n in st["nodes"]]
    idx = {nid: i * 6 for i, nid in enumerate(order)}
    nd = 6 * len(order)
    K = [[0.0] * nd for _ in range(nd)]
    F = [0.0] * nd
    sp = {s["id"]: sec_props(s) for s in st["sections"]}
    mp = {m["id"]: m for m in st["materials"]}

    for m in st["members"]:
        props = sp[m["section"]]
        mat = mp[props_mat(st, m)]
        E = float(mat["E"])
        G = E / (2 * (1 + float(mat.get("nu", 0.3))))
        ex, ey, ez, L = elem_axes(st, m)
        if m.get("kind", "beam") == "truss" or props["subtype"] is None:
            kl = truss_local_k(E, props["A"], L)
        else:
            kl = beam_local_k(E, G, props["A"], props["Iy"], props["Iz"], props["J"], L)
        T = transform(ex, ey, ez)
        # 全局刚度 kg = Tᵀ · kl · T
        # kg = Tᵀ · kl · T（先乘左边再乘右边；写成 Tᵀ·(T·kl) 会因 T 正交而退化成 kl）
        tmp = [[sum(T[r][a] * kl[r][c] for r in range(12)) for c in range(12)] for a in range(12)]
        kg = [[sum(tmp[a][c] * T[c][b] for c in range(12)) for b in range(12)] for a in range(12)]
        off = [idx[m["i"]] + d for d in range(6)] + [idx[m["j"]] + d for d in range(6)]
        for a in range(12):
            for b in range(12):
                K[off[a]][off[b]] += kg[a][b]

    nl = node_loads(st)
    if st.get("gravity", True):
        # 自重：按杆件体积力，等效为两端各半（一致荷载，不含端弯矩）
        for m in st["members"]:
            props = sp[m["section"]]
            rho = float(mp[props_mat(st, m)]["rho"])
            _, _, _, L = elem_axes(st, m)
            w = -9.80665 * rho * props["A"] * L
            nl[m["i"]][1] += w / 2.0
            nl[m["j"]][1] += w / 2.0
    for nid, vec in nl.items():
        for d in range(6):
            F[idx[nid] + d] += vec[d]

    fixed = set()
    for n in st["nodes"]:
        for d in n.get("fix", []):
            fixed.add(idx[n["id"]] + DOFS.index(d))
    free = [i for i in range(nd) if i not in fixed]
    # 先逐个自由自由度查零刚度：这比"矩阵奇异"具体得多（平面模型漏约束 UZ 是常见事故）
    dmax = max((abs(K[i][i]) for i in range(nd)), default=0.0)
    dead = [i for i in free if abs(K[i][i]) < 1e-9 * max(dmax, 1e-30)]
    if dead:
        det = "、".join(f"节点 {order[i // 6]} 的 {DOFS[i % 6]}" for i in dead[:8])
        raise SpecError(f"这些自由度没有任何刚度，模型不能承载：{det}。"
                        "平面结构要把 UZ（及必要时 ROTX/ROTY）约束住，否则是机构")
    if not free:
        raise SpecError("所有自由度都被约束，没有可解的自由度")

    # 分块求解：K_ff · u_f = F_f − K_fc · u_c（u_c = 0）
    A = [[K[i][j] for j in free] for i in free]
    b = [F[i] for i in free]
    u = gauss(A, b)
    if u is None:
        raise SpecError("刚度矩阵奇异：约束不足（有刚体位移）或存在零刚度自由度。"
                        "查每个节点是否至少有一个方向被约束、truss 节点是否悬空")
    U = [0.0] * nd
    for k, i in enumerate(free):
        U[i] = u[k]
    R = [sum(K[i][j] * U[j] for j in range(nd)) - F[i] for i in range(nd)]
    return {"order": order, "U": U, "R": R, "F": F, "nd": nd, "idx": idx}


def gauss(A, b):
    """带部分主元的高斯消元（纯 stdlib，规模到几百自由度足够）。"""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-14:
            return None
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        for r in range(col + 1, n):
            f = M[r][col] / pv
            if f == 0.0:
                continue
            rowr, rowc = M[r], M[col]
            for c in range(col, n + 1):
                rowr[c] -= f * rowc[c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = M[r][n] - sum(M[r][c] * x[c] for c in range(r + 1, n))
        if abs(M[r][r]) < 1e-14:
            return None
        x[r] = s / M[r][r]
    return x


def main(argv=None):
    ap = argparse.ArgumentParser(description="3D 杆系/梁系直接刚度法（独立校核）")
    ap.add_argument("structure")
    ap.add_argument("--node", type=int, default=None, help="只详细打印该节点")
    ap.add_argument("--json", default=None, help="把位移/反力写成 JSON")
    args = ap.parse_args(argv)

    st = load_structure(args.structure)
    res = solve(st)
    order, U, R, idx = res["order"], res["U"], res["R"], res["idx"]
    nm = {n["id"]: n for n in st["nodes"]}

    umax, umax_node = 0.0, None
    for nid in order:
        d = math.sqrt(U[idx[nid]] ** 2 + U[idx[nid] + 1] ** 2 + U[idx[nid] + 2] ** 2)
        if d > umax:
            umax, umax_node = d, nid

    print(f"== {st['name']}：节点 {len(order)}、单元 {len(st['members'])} ==")
    print(f"最大合位移 {umax * 1e3:.4f} mm @ 节点 {umax_node}")
    print("\n约束点反力（N / N·m）:")
    for n in st["nodes"]:
        if not n.get("fix"):
            continue
        v = [R[idx[n["id"]] + d] for d in range(6)]
        act = [f"{DOFS[d]}={v[d]:+.6g}" for d in range(6) if DOFS[d] in n["fix"]]
        print(f"  节点 {n['id']:>4}  " + "  ".join(act))

    bad = [k for k, v in enumerate(U) if v != v or abs(v) > 1e6]
    if bad:
        print(f"\nERROR: {len(bad)} 个位移分量 NaN/异常大，模型或约束有问题")
        return 1

    show = [args.node] if args.node else order
    print("\n节点位移（mm / rad）:")
    for nid in show:
        if nid not in idx:
            print(f"  节点 {nid} 不存在")
            continue
        v = [U[idx[nid] + d] for d in range(6)]
        print(f"  {nid:>4}  " + "  ".join(f"{DOFS[d]}={v[d]*1e3:+.4f}" for d in range(6)))

    if args.json:
        out = {"name": st["name"],
               "nodes": [{"id": nid, "U": [U[idx[nid] + d] for d in range(6)],
                          "R": [R[idx[nid] + d] for d in range(6)]} for nid in order],
               "u_max": umax, "u_max_node": umax_node,
               "note": "frame_solve.py：Euler-Bernoulli 梁 + 轴向杆，独立于 ANSYS"}
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
        print(f"\nJSON: {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
