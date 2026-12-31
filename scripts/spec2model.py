#!/usr/bin/env python3
"""spec2model.py —— 把参数化规格（spec.json）转成规范模型（model.json）。

两层的分工：
    spec.json   参数化输入：档距、垂度、材料、卸载带。人写、可复核。
    model.json  规范模型：显式节点表 + 单元连接表 + 边界 + 质量 + 证据。
                契约见 schemas/model_spec.schema.json，是"生成 APDL 之前的唯一凭据"。
                APDL 由这套表生成，所以任何几何错误在这一层就已经可见。

用法:
    python3 spec2model.py spec.json -o run/case1
    python3 spec2model.py spec.json -o run/case1 --validate   # 有 jsonschema 时顺带校验
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_apdl import build_geometry, flatten, load_spec, node_control_mass  # noqa: E402


def ev(source, region=None, status="DERIVED", confidence="high", rationale=None):
    return {"status": status, "source": source, "region": region,
            "confidence": confidence, "rationale": rationale}


def build(spec, src_name):
    nodes, elems, sup_ids, top_ids = build_geometry(spec)
    geo = spec["geometry"]
    units = spec.get("units", {"length": "m", "force": "N", "mass": "kg", "time": "s"})

    model = {
        "project": {
            "id": spec["name"],
            "purpose": f"由 {src_name} 生成的连续索/覆冰/卸载模型",
            "target_release": spec.get("target_release", "2022R1"),
        },
        "units": units,
        "coordinate_systems": [{"id": "CSYS0", "type": "cartesian",
                                "note": "全局直角坐标系，竖向为 Y，Z 为横向"}],
        "nodes": [{"id": f"N{n['id']}",
                   "xyz": [round(n["x"], 6), round(n["y"], 6), round(n["z"], 6)],
                   "role": n["role"],
                   "evidence": ev(f"{src_name}:geometry（水平沿方位角走弦，竖向 y=y0+(y1-y0)t-4f·t(1-t)）",
                                  region=f"s={n['s']:.3f} m")}
                  for n in nodes],
        "members": [{"id": f"E{e['id']}", "node_i": f"N{e['n1']}", "node_j": f"N{e['n2']}",
                     "role": e["role"],
                     "evidence": ev(f"{src_name}:geometry，单元类型 role={e['role']}")}
                    for e in elems],
        "materials": [{"id": "MAT1", "role": "conductor",
                       "E": spec["material"]["E"], "rho": spec["material"]["rho"],
                       "alpha": spec["material"]["alpha"], "nu": spec["material"].get("nu", 0.3),
                       "evidence": ev(f"{src_name}:material")}],
        "sections": [{"id": "SEC1", "role": "conductor", "type": "LINK",
                      "area": spec["material"]["area"],
                      "note": "LINK180 面积必须走 SECTYPE/SECDATA",
                      "evidence": ev(f"{src_name}:material.area")}],
        "element_assignments": [{"type": "LINK180", "section": "SEC1", "members": "cable"},
                                {"type": "MASS21", "members": "ice mass"}],
        "supports": [],
        "loads": [],
        "mass": [],
        "analysis": {"type": spec["analysis"].get("type", "static")},
        "assumptions": [],
        "checks": [],
    }

    for k, sid in enumerate(sup_ids):
        top = top_ids[k]
        if top is not None:
            model["supports"].append({"node": f"N{top}", "dofs": ["UX", "UY", "UZ"],
                                      "kind": "insulator_top_fixed",
                                      "evidence": ev("生成器约定：有串时只固定串顶")})
        elif k in (0, len(sup_ids) - 1):
            model["supports"].append({"node": f"N{sid}", "dofs": ["UX", "UY", "UZ"],
                                      "kind": "dead_end",
                                      "evidence": ev("生成器约定：耐张端三向固定")})
        else:
            model["supports"].append({"node": f"N{sid}", "dofs": ["UY", "UZ"],
                                      "kind": "intermediate",
                                      "evidence": ev("生成器约定：中间支点约束 UY/UZ")})

    ice = spec.get("ice", {})
    if ice.get("enabled") and float(ice.get("kg_per_m", 0.0)) > 0:
        # 与 gen_apdl 同一函数、同一口径（v2.5.0 前这里另写了一套"名义 dx、支点取半份"，
        # 与生成器不一致，L1/L2 两套数据对不上）
        m = float(ice["kg_per_m"])
        lumps = node_control_mass(nodes, elems, m)
        for n in nodes:
            if n["role"] != "wire":
                continue
            model["mass"].append({"node": f"N{n['id']}", "value": round(lumps[n["id"]], 6),
                                  "unit": "kg", "kind": "ice",
                                  "evidence": ev(f"{src_name}:ice.kg_per_m × 节点控制体长度"
                                                 "（Σ相邻单元实长/2）")})

    for it in spec.get("insulators", []) or []:
        model["assumptions"].append({
            "item": "insulator_string", "value": {"length": it.get("length"),
                                                  "area": it.get("area")},
            "status": "ASSUMED", "impact": "串质量与摆动周期",
            "note": "单根 LINK180 等效钢杆；串自重已计入（MP,DENS + ACEL 产生，"
                    "并计入 W_TOTAL）；整串质量可用 insulators[].mass_kg 反算等效密度"})

    # ---- 拓扑与引用完整性（v2.5.0）：节点引用必须存在、连续索必须 1 个连通分量 ----
    ids = {n["id"] for n in nodes}
    bad_ref = [e["id"] for e in elems if e["n1"] not in ids or e["n2"] not in ids]
    if bad_ref:
        raise SystemExit(f"单元 {bad_ref[:5]} 引用了不存在的节点")
    adj = {n["id"]: set() for n in nodes if n["role"] == "wire"}
    for e in elems:
        if e["role"] == "cable":
            adj[e["n1"]].add(e["n2"])
            adj[e["n2"]].add(e["n1"])
    seen, comps = set(), 0
    for i in adj:
        if i in seen:
            continue
        comps += 1
        st = [i]
        seen.add(i)
        while st:
            u = st.pop()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    st.append(v)
    if comps != 1:
        raise SystemExit(f"导线被拆成 {comps} 个连通分量，连续索必须为 1（查多跨支点后首单元）")
    ncab = sum(1 for e in elems if e["role"] == "cable")
    if ncab != len(adj) - 1:
        raise SystemExit(f"导线单元 {ncab} ≠ 节点 {len(adj)} − 1，链式索必有缺环")
    model["checks"].extend([
        {"id": "TCP-01", "check": "member node references exist", "result": "PASS",
         "detail": f"{len(elems)} 个单元两端节点均在 nodes 中"},
        {"id": "TCP-02", "check": "wire topology single component", "result": "PASS",
         "detail": f"{len(adj)} 节点 / {ncab} 单元 / 1 个连通分量"},
        {"id": "TCP-03", "check": "chain consistency", "result": "PASS",
         "detail": f"单元数 = 节点数 − 1 = {ncab}"},
    ])

    model["assumptions"].append({"item": "geometry", "status": "DERIVED",
                                 "value": "parabola", "impact": "垂度大于 1/8 档距时偏差大",
                                 "note": "抛物线代替悬链线"})
    return model


def main(argv=None):
    ap = argparse.ArgumentParser(description="spec.json → model.json（规范模型）")
    ap.add_argument("spec")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--validate", action="store_true", help="有 jsonschema 时按 schema 校验")
    args = ap.parse_args(argv)

    ledger = []
    spec = load_spec(args.spec, ledger)
    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    model = build(spec, Path(args.spec).name)
    (out / "model.json").write_text(json.dumps(model, ensure_ascii=False, indent=1) + "\n",
                                    encoding="utf-8")
    print(f"model.json：节点 {len(model['nodes'])}、单元 {len(model['members'])}、"
          f"约束 {len(model['supports'])}、集中质量 {len(model['mass'])} → {out/'model.json'}")

    if args.validate:
        try:
            import jsonschema
        except ImportError:
            print("未装 jsonschema，跳过 schema 校验（pip install jsonschema 后可开 --validate）")
            return 0
        schema = json.loads((Path(__file__).resolve().parent.parent /
                             "schemas" / "model_spec.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(model, schema)
        print("schema 校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
