#!/usr/bin/env python3
"""crosscheck_l1l2.py —— 核对"规范模型 model.json（L1）"与"实际生成的 APDL（L3）"是否同一套模型。

为什么要这个脚本：
    gen_apdl.py 目前直接读 spec.json（L2）生成宏，model.json（L1）是旁路产物。
    两条路各算一遍，一旦某处口径改动只落到一边，就会出现"文档说 A、宏里是 B"。
    与其靠人眼，不如把两边的节点/单元/质量/材料逐项对拍。

用法:
    python3 crosscheck_l1l2.py <run 目录>        # 目录里要有 model.json 与 01_model.mac
退出码: 不一致为 1
"""
import argparse
import json
import re
import sys
from pathlib import Path


def parse_params(path):
    """params.mac 里的 NAME = 数值 行，供 MP,*,1,MAT_EX 这类符号值解析。"""
    out = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("!")[0]
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        try:
            out[k.strip()] = float(v.strip())
        except ValueError:
            pass
    return out


def parse_mac(path, params=None):
    nodes, elems, reals, mats, mat_at = {}, [], {}, [], {}
    cur_type = cur_real = cur_mat = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("!")[0].strip()
        if not line:
            continue
        up = line.upper()
        if up.startswith("N,"):
            p = [x.strip() for x in line.split(",")]
            nodes[int(p[1])] = (float(p[2]), float(p[3]), float(p[4]) if len(p) > 4 and p[4] else 0.0)
        elif up.startswith("E,"):
            p = [int(x) for x in line.split(",")[1:] if x.strip()]
            elems.append({"n": p, "type": cur_type, "real": cur_real, "mat": cur_mat})
        elif up.startswith("R,"):
            p = [x.strip() for x in line.split(",")]
            reals[int(p[1])] = float(p[2])
        elif up.startswith("MAT,"):
            cur_mat = int(line.split(",")[1])
        elif up.startswith("TYPE,"):
            cur_type = int(line.split(",")[1])
        elif up.startswith("REAL,"):
            cur_real = int(line.split(",")[1])
        elif up.startswith("MP,"):
            p = [x.strip() for x in line.split(",")]
            if len(p) >= 4:
                try:
                    val = float(p[3])
                except ValueError:
                    val = (params or {}).get(p[3], float("nan"))
                mats.append((p[1].upper(), p[2], val))
    return nodes, elems, reals, mats


def main(argv=None):
    ap = argparse.ArgumentParser(description="L1 model.json 与 L3 宏对拍")
    ap.add_argument("rundir")
    args = ap.parse_args(argv)
    d = Path(args.rundir)
    mj, mac = d / "model.json", d / "01_model.mac"
    if not mj.is_file() or not mac.is_file():
        print(f"ERROR: 需要 {mj.name} 与 {mac.name} 同时存在")
        return 1
    model = json.loads(mj.read_text(encoding="utf-8-sig"))
    nodes, elems, reals, mats = parse_mac(mac, parse_params(d / "params.mac"))
    bad = []

    l1n = {int(n["id"].lstrip("N")): tuple(n["xyz"]) for n in model["nodes"]}
    if set(l1n) != set(nodes):
        bad.append(f"节点编号集合不同：L1 {len(l1n)} 个 / 宏 {len(nodes)} 个")
    else:
        worst = max((max(abs(a - b) for a, b in zip(l1n[k], nodes[k])), k) for k in l1n)
        if worst[0] > 1e-6:
            bad.append(f"节点 {worst[1]} 坐标不一致：L1 {l1n[worst[1]]} vs 宏 {nodes[worst[1]]}")

    l1e = [tuple(int(x.lstrip("NE")) for x in (e["node_i"], e["node_j"]))
           for e in model["members"]]
    mac_e = [tuple(e["n"][:2]) for e in elems if len(e["n"]) >= 2]
    if len(l1e) != len(mac_e):
        bad.append(f"单元数不同：L1 {len(l1e)} / 宏 {len(mac_e)}")
    else:
        diff = [i for i, (a, b) in enumerate(zip(l1e, mac_e)) if a != b]
        if diff:
            bad.append(f"{len(diff)} 个单元连接关系不一致，首个 index={diff[0]}：L1 {l1e[diff[0]]} vs 宏 {mac_e[diff[0]]}")

    # 集中质量：L1 的 mass[] 与宏里按 REAL 挂到节点上的 MASS21 实常数
    l1m = {int(m["node"].lstrip("N")): m["value"] for m in model.get("mass", []) if m.get("kind") == "ice"}
    mac_m = {}
    for e in elems:
        if len(e["n"]) == 1 and e["real"] in reals:   # MASS21 单节点 + REAL
            mac_m[e["n"][0]] = reals[e["real"]]
    if set(l1m) != set(mac_m):
        bad.append(f"覆冰质量节点集合不同：L1 {len(l1m)} / 宏 {len(mac_m)}")
    else:
        dv = [(abs(l1m[k] - mac_m[k]), k) for k in l1m]
        s1, s2 = sum(l1m.values()), sum(mac_m.values())
        if s1 and abs(s1 - s2) / s1 > 1e-6:
            bad.append(f"覆冰总质量不同：L1 {s1:.6f} kg / 宏 {s2:.6f} kg")
        if dv and max(dv)[0] > 1e-6 * max(s1, 1):
            bad.append(f"节点 {max(dv)[1]} 覆冰质量不同：{l1m[max(dv)[1]]:.6f} vs {mac_m[max(dv)[1]]:.6f}")

    # 材料：L1 的 MAT1（导线）必须与宏里 MAT,1 的 E/ρ 一致
    l1mat = next((m for m in model["materials"] if m["id"] == "MAT1"), None)
    if l1mat:
        got = {(k, i): v for k, i, v in mats}
        for key, l1key in (("EX", "E"), ("DENS", "rho")):
            v = got.get((key, "1"))
            if v is None:
                bad.append(f"宏里没有 MP,{key},1")
            elif abs(v - l1mat[l1key]) / max(abs(l1mat[l1key]), 1e-30) > 1e-9:
                bad.append(f"MAT1 {l1key} 不同：L1 {l1mat[l1key]:g} / 宏 {v:g}")

    print(f"== L1/L3 对拍：{d} ==")
    n2 = sum(1 for e in elems if len(e["n"]) >= 2)
    print(f"  节点 {len(nodes)}、双节点单元 {n2}、集中质量单元 {len(elems) - n2}、"
          f"覆冰质量节点 {len(mac_m)}、Σm_ice={sum(mac_m.values()):.3f} kg")
    if bad:
        print("\n不一致:")
        for b in bad:
            print(f"  - {b}")
        return 1
    print("  一致：节点坐标、单元连接、覆冰质量、MAT1 参数逐项相同")
    return 0


if __name__ == "__main__":
    sys.exit(main())
