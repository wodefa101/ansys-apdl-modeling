#!/usr/bin/env python3
"""run_regression.py —— 改完脚本先跑这个。

对应 tests/acceptance_matrix.md 的回归用例，只覆盖本仓库真能自动判的部分；
做不到的（R01 梁、R02 桁架、真 ANSYS 求解）显式 SKIP 并写原因，不假装通过。

用法:
    python3 tests/run_regression.py            # 全跑
    python3 tests/run_regression.py --keep     # 保留生成的 _regress/ 目录
退出码: 有 FAIL 为 1
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
RESULTS = []


def run(cmd, cwd=None, env=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)


def rec(cid, name, ok, detail, skipped=False):
    RESULTS.append((cid, name, "SKIP" if skipped else ("PASS" if ok else "FAIL"), detail))


def case(cid, name, spec, work: Path, expect_transient=True):
    spec_path = ROOT / "assets" / "specs" / spec
    out = work / cid
    out.mkdir(parents=True, exist_ok=True)
    notes = []

    r = run([PY, str(ROOT / "scripts/model_check.py"), str(spec_path), "--out", str(out / "pf.json")])
    if r.returncode != 0:
        return rec(cid, name, False, f"model_check rc={r.returncode}: {r.stdout.strip()[-300:]}")
    status = json.loads((out / "pf.json").read_text(encoding="utf-8"))["status"]
    notes.append(f"preflight={status}")

    r = run([PY, str(ROOT / "scripts/spec2model.py"), str(spec_path), "-o", str(out), "--validate"])
    if r.returncode != 0:
        return rec(cid, name, False, f"spec2model rc={r.returncode}: {r.stdout.strip()[-300:]}")
    m = json.loads((out / "model.json").read_text(encoding="utf-8"))
    notes.append(f"nodes={len(m['nodes'])} members={len(m['members'])} sup={len(m['supports'])}")

    r = run([PY, str(ROOT / "scripts/gen_apdl.py"), str(spec_path), "-o", str(out), "--strict"])
    if r.returncode != 0:
        return rec(cid, name, False, f"gen rc={r.returncode}: {r.stdout.strip()[-300:]}")
    for f in ("params.mac", "01_model.mac", "02_static.mac", "run.mac", "evidence_ledger.csv"):
        if not (out / f).is_file():
            return rec(cid, name, False, f"缺产物 {f}")
    hdr = (out / "evidence_ledger.csv").read_text(encoding="utf-8").splitlines()[0]
    if hdr != ("item_id,entity_type,value,unit,status,source_image,source_region,"
               "confidence,derivation_or_rationale,impact_if_wrong"):
        return rec(cid, name, False, "evidence_ledger 表头与 templates 不一致")
    if expect_transient and not (out / "03_transient.mac").is_file():
        return rec(cid, name, False, "缺 03_transient.mac")

    r = run([PY, str(ROOT / "scripts/apdl_lint.py")] + [str(p) for p in out.glob("*.mac")])
    tail = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    if "ERROR 0 项" not in tail:
        return rec(cid, name, False, f"lint: {tail}")
    notes.append(tail.replace("->", "").strip())

    r = run([PY, str(ROOT / "scripts/run_ansys.py"), str(out / "run.mac"), "--dry-run"])
    man = out / "run_manifest.json"
    if r.returncode != 0 or not man.is_file():
        return rec(cid, name, False, "run_ansys --dry-run 未产出 run_manifest.json")
    st = json.loads(man.read_text(encoding="utf-8"))["status"]
    if st != "NOT_EXECUTED":
        return rec(cid, name, False, f"dry-run 状态应为 NOT_EXECUTED，实为 {st}")
    notes.append("manifest=NOT_EXECUTED")

    rec(cid, name, True, "；".join(notes))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="apdl-regress-")) if not args.keep else ROOT / "_regress"
    work.mkdir(parents=True, exist_ok=True)

    # 模板未填必须不通过
    r = run([PY, str(ROOT / "scripts/brief_lint.py"), str(ROOT / "assets" / "brief_template.md")])
    rec("R00", "任务书模板未填 → 必须拦截", r.returncode != 0,
        "已拦截" if r.returncode != 0 else "模板被误判为通过")

    case("R03", "索静力（180 m，无冰）", "static_only.json", work, expect_transient=False)
    case("R04", "覆冰索（200 m + 冰质量）", "single_span_ice.json", work)
    case("R06", "瞬态卸载（同 R04，含 03_transient）", "single_span_ice.json", work)
    case("R08", "多跨 + 绝缘子串拓扑（235+300 m）", "two_span_insulator_ice.json", work)

    # R12 三维折线：z 真非零、弧长守恒、卸载带落成连续单元区间、二维仍为平面
    spec3 = ROOT / "assets" / "specs" / "three_span_turn_ice.json"
    out3 = work / "R12"
    out3.mkdir(parents=True, exist_ok=True)
    r1 = run([PY, str(ROOT / "scripts" / "model_check.py"), str(spec3), "--out", str(out3 / "pf.json")])
    r2 = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(spec3), "-o", str(out3), "--strict", "--check"])
    if r1.returncode != 0 or r2.returncode != 0:
        rec("R12", "三维折线（转角线路）", False,
            f"model_check rc={r1.returncode} / gen rc={r2.returncode}")
    else:
        sys.path.insert(0, str(ROOT / "scripts"))
        from gen_apdl import build_geometry, load_spec
        sp = load_spec(spec3)
        nodes, elems, _sup, _top = build_geometry(sp)
        spans = sp["geometry"]["spans"]
        bears = sp["geometry"]["bearings"]
        zmax = max(abs(n["z"]) for n in nodes)
        s_end = max(n["s"] for n in nodes)
        # 支点坐标必须落在方位角折线上
        ok_chain = True
        x = z = 0.0
        sup_s = {round(n["s"], 6): (n["x"], n["z"]) for n in nodes if n["role"] == "wire"}
        s_acc = 0.0
        for L, b in zip(spans, bears):
            x += L * math.cos(math.radians(b))
            z += L * math.sin(math.radians(b))
            s_acc += L
            got = sup_s.get(round(s_acc, 6))
            if got and (abs(got[0] - x) > 1e-6 or abs(got[1] - z) > 1e-6):
                ok_chain = False
        mac = (out3 / "03_transient.mac").read_text(encoding="utf-8")
        cont = "ESEL,R,ELEM,,UNL_E1,UNL_E2" in mac and "UNL_N  =" in mac
        # 二维算例一个 z 都不许动
        sp2 = load_spec(ROOT / "assets" / "specs" / "two_span_insulator_ice.json")
        n2, _e2, _s2, _t2 = build_geometry(sp2)
        flat2 = all(abs(n["z"]) < 1e-12 for n in n2)
        ok = zmax > 1.0 and abs(s_end - sum(spans)) < 1e-6 and cont and ok_chain and flat2
        rec("R12", "三维折线（转角线路）", ok,
            f"z_max={zmax:.1f} m；弧长 {s_end:.1f}/{sum(spans):.1f} m；"
            f"支点落在折线上={ok_chain}；卸载区间={cont}；二维仍平面={flat2}")

    # R13 有悬垂串的算例：弦长求和必须与抛物线弧长理论值一致（防"端点被下拉、末段被拉长"复发）
    sys.path.insert(0, str(ROOT / "scripts"))
    from gen_apdl import build_geometry as _bg
    from gen_apdl import cable_length as _cl
    from gen_apdl import load_spec as _ls
    sp2 = _ls(ROOT / "assets" / "specs" / "two_span_insulator_ice.json")
    n2, e2, _s2, _t2 = _bg(sp2)
    arc = _cl(n2, e2)
    theo = sum(L * (1.0 + 8.0 / 3.0 * (f / L) ** 2)
               for L, f in zip(sp2["geometry"]["spans"], sp2["geometry"]["sag"]))
    dev = abs(arc - theo) / theo
    rec("R13", "有串算例：弧长/自重不被端点下拉污染", dev < 0.005,
        f"弦长和 {arc:.2f} m vs 理论弧长 {theo:.2f} m，偏差 {dev*100:.2f}%"
        + ("" if dev < 0.005 else "；端点被直接下拉会造成折角与额外长度"))

    # lint 反例：MASS21 缺 KEYOPT(3) 必须被拦下
    bad = work / "bad_mass21.mac"
    bad.write_text("PREP7\nET,2,MASS21\nR,1,10\nTYPE,2\nREAL,1\nE,1\n", encoding="utf-8")
    r = run([PY, str(ROOT / "scripts" / "apdl_lint.py"), str(bad)])
    rec("R10", "lint 反例：MASS21 缺 KEYOPT(3)", r.returncode != 0,
        "已拦住" if r.returncode != 0 else "漏报：只给一个实常数的 MASS21 被判为合规")

    # 打包产物结构：zip 根下就是技能目录，且带 manifest
    import json as _json
    import zipfile as _zip
    dist = work / "dist"
    r = run([PY, str(ROOT / "scripts" / "build_package.py"), "--outdir", str(dist)])
    zips = sorted(dist.glob("*.zip")) if dist.is_dir() else []
    if r.returncode != 0 or not zips:
        rec("R11", "打包：zip + manifest", False, f"build_package rc={r.returncode}")
    else:
        names = _zip.ZipFile(zips[0]).namelist()
        roots = {n.split("/")[0] for n in names}
        has_root_skill = any(n.count("/") == 1 and n.endswith("/SKILL.md") for n in names)
        man = dist / "manifest.json"
        ok = len(roots) == 1 and has_root_skill and man.is_file() and \
            _json.loads(man.read_text(encoding="utf-8"))["package"]["sha256"]
        rec("R11", "打包：zip + manifest", ok,
            f"{len(names)} 项，根目录 {sorted(roots)}，manifest 有 sha256"
            if ok else "zip 结构或 manifest 不合规")

    # R14 图纸 → 规格：导线参数卡必须推出与手算一致的 H/ΔT/垂度，且产物能过生成闸门
    out14 = work / "R14"
    out14.mkdir(parents=True, exist_ok=True)
    # 本用例只验"推导数学对不对"，所以先把呼高矛盾显式解封（写 call_height_resolved）。
    # 矛盾阻断本身由 R33 守：同一张卡原样跑必须 rc=2。
    card = work / "card_r14.json"
    _c = json.loads((ROOT / "assets" / "cards" / "liupanshui_n1n4.json").read_text(encoding="utf-8-sig"))
    for _tw in _c["towers"]:
        _tw.setdefault("call_height_resolved",
                       "R14 用：本例只验推导数学，呼高以明细表为准（真值核对见 R33/待确认①）")
    card.write_text(json.dumps(_c, ensure_ascii=False, indent=2), encoding="utf-8")
    r = run([PY, str(ROOT / "scripts" / "derive_spec.py"), str(card), "-o", str(out14)])
    if r.returncode != 0:
        rec("R14", "图纸 → 规格（控制条件/H/垂度）", False, f"derive_spec rc={r.returncode}: {r.stdout[-300:]}")
    else:
        sp14 = json.loads((out14 / "spec.json").read_text(encoding="utf-8-sig"))
        H = sp14["initial_tension"]["dT"]["value"] * sp14["material"]["E"]["value"] \
            * sp14["material"]["area"]["value"] * sp14["material"]["alpha"]["value"]
        sags = [v["value"] for v in sp14["geometry"]["sag"]]
        # 手算基准：Tp/n=85781.3 N；ΔT=120.84 K；斜抛物线 f=4.809/21.703/7.249 m
        ok_H = abs(H - 85781.3) / 85781.3 < 0.002
        ok_dT = abs(sp14["initial_tension"]["dT"]["value"] - 120.84) < 0.05
        ok_f = (abs(sags[0] - 4.809) < 0.01 and abs(sags[1] - 21.703) < 0.02
                and abs(sags[2] - 7.249) < 0.01)
        pf = run([PY, str(ROOT / "scripts" / "model_check.py"), str(out14 / "spec.json"),
                  "--out", str(out14 / "pf.json")])
        gen = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(out14 / "spec.json"),
                   "-o", str(out14), "--strict", "--check"])
        ok = ok_H and ok_dT and ok_f and pf.returncode == 0 and gen.returncode == 0
        rec("R14", "图纸 → 规格（控制条件/H/垂度）", ok,
            f"H={H/1e3:.2f} kN、ΔT={sp14['initial_tension']['dT']['value']:.2f} K、"
            f"f={'/'.join(f'{x:.3f}' for x in sags)} m；preflight rc={pf.returncode}、"
            f"gen --strict rc={gen.returncode}"
            + ("" if ok else "；与手算基准不符或闸门未过"))

    # R15 多段卸载：阶段边界必须落在 dt 整数倍上、按时刻分块生成；非整数倍必须被拒
    spec15 = ROOT / "assets" / "specs" / "multistage_release.json"
    out15 = work / "R15"
    out15.mkdir(parents=True, exist_ok=True)
    r = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(spec15), "-o", str(out15), "--strict"])
    if r.returncode != 0:
        rec("R15", "多段卸载（继发脱冰时刻表）", False, f"gen rc={r.returncode}: {r.stdout[-300:]}")
    else:
        mac = (out15 / "03_transient.mac").read_text(encoding="utf-8")
        ok_stage = all(k in mac for k in ("阶段 1/3", "阶段 2/3", "阶段 3/3",
                                          "*DO,IS1,1,1200", "*DO,IS2,1,1200", "*DO,IS3,1,1600",
                                          "UNL1_E1", "UNL2_E1", "UNL3_E1"))
        # 负例：t 不是 dt 整数倍 → 必须拒绝
        bad15 = work / "bad_stage.json"
        d = json.loads(spec15.read_text(encoding="utf-8"))
        d["analysis"]["unload"]["stages"][1]["t"] = {"value": 1.2005, "state": "ASSUMED",
                                                     "source": "负例", "confirmed": True}
        bad15.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        rb = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(bad15), "-o", str(work / "bad15")])
        ok_guard = rb.returncode != 0 and "整数倍" in (rb.stdout + rb.stderr)
        rec("R15", "多段卸载（继发脱冰时刻表）", ok_stage and ok_guard,
            f"三段分块={ok_stage}；非 dt 整数倍被拒={ok_guard}")

    # R16 摆角列：有串时 04_post 必须出 SWAY_deg，且格式串字段数与 *VWRITE 一致
    out16 = work / "R16"
    out16.mkdir(parents=True, exist_ok=True)
    r = run([PY, str(ROOT / "scripts" / "gen_apdl.py"),
             str(ROOT / "assets" / "specs" / "two_span_insulator_ice.json"),
             "-o", str(out16), "--strict"])
    post16 = (out16 / "04_post.mac").read_text(encoding="utf-8") if r.returncode == 0 else ""
    ok_sway = ("'SWAY_deg'" in post16 and "ATAN2(STH,STV)" in post16
               and "OUT_ST_LEN + UYE - UYT" in post16
               and "OUT_ST_TOP" in (out16 / "params.mac").read_text(encoding="utf-8"))
    bad16 = work / "bad_vwrite.mac"
    bad16.write_text("FINISH\n*CFOPEN,o,CSV\n*VWRITE,TT,UYV,RFV\n(A8,A8,A8)\n*CFCLOS\n",
                     encoding="utf-8")
    rl = run([PY, str(ROOT / "scripts" / "apdl_lint.py"), str(bad16)])
    ok_lint = rl.returncode != 0
    rec("R16", "摆角输出 + *VWRITE 格式串守门", ok_sway and ok_lint,
        f"SWAY/串长参数={ok_sway}；漏分隔符被 lint 拦住={ok_lint}")

    # R17 动力指标口径：合成时程（已知 T_d / J_s / J_d）必须被复现
    fx = work / "R17"
    fx.mkdir(parents=True, exist_ok=True)
    T_f, S_f, u_post_f, Js_f = 2.4, 0.3, -18.0, 2.0
    t_end_f, dt_f = 12.0, 0.001
    rows_f = ["TIME_s,UY_MID_m,RF_X1_N,RF_SY_N"]
    n_f = int(round(t_end_f / dt_f))
    for i in range(n_f + 1):
        tt = 1e-6 + i * dt_f
        uu = u_post_f - Js_f * math.exp(-S_f * tt) * math.cos(2 * math.pi * tt / T_f)
        rows_f.append(f"{tt:.7g},{uu:.7g},{-85781.0:.7g},76000")
    (fx / "out_time.csv").write_text("\n".join(rows_f) + "\n", encoding="utf-8")
    r = run([PY, str(ROOT / "scripts" / "post_metrics.py"), str(fx / "out_time.csv"),
             "--alpha", "0.05"])
    mf = fx / "out_time_metrics.json"
    if r.returncode != 0 or not mf.is_file():
        rec("R17", "动力指标（J_s/J_d/K_d/T_d/ζ）", False, f"post_metrics rc={r.returncode}")
    else:
        m17 = json.loads(mf.read_text(encoding="utf-8"))
        Js_hat, Jd_hat = m17["J_s"]["v"], m17["J_d"]["v"]
        Kd_hat, Td_hat = m17["K_d"]["v"], m17["T_d"]["v"]
        Kd_true = math.exp(-S_f * T_f / 2)
        zeta_true = 0.05 / math.sqrt(0.05 ** 2 + (4 * math.pi / T_f) ** 2)
        ok17 = (abs(Js_hat - Js_f) / Js_f < 0.02 and abs(Kd_hat - Kd_true) / Kd_true < 0.05
                and abs(Td_hat - T_f) / T_f < 0.02
                and abs(m17["zeta"]["v"] - zeta_true) / zeta_true < 0.03)
        rec("R17", "动力指标（J_s/J_d/K_d/T_d/ζ）", ok17,
            f"J_s={Js_hat:.3f}/{Js_f:.3f} m、K_d={Kd_hat:.3f}/{Kd_true:.3f}、"
            f"T_d={Td_hat:.3f}/{T_f:.3f} s、ζ={m17['zeta']['v']:.5f}/{zeta_true:.5f}")

    # R18 门 4/门 5 机器判据：一致数据 PASS，质量对不上必须 BLOCK
    def make_case(dirpath, w_total, w_unl, sag, t_end=0.2, dt=0.001):
        dirpath.mkdir(parents=True, exist_ok=True)
        (dirpath / "params.mac").write_text(
            f"W_CABLE      = {w_total - w_unl}\nW_TOTAL      = {w_total}\n", encoding="utf-8")
        spec = {"geometry": {"spans": [{"value": 100.0}], "sag": [{"value": sag}]},
                "ice": {"enabled": True, "kg_per_m": {"value": 2.0}},
                "analysis": {"type": "transient", "t_end": t_end, "dt": dt,
                             "unload": {"target": "ice", "s_from": {"value": 40.0},
                                        "s_to": {"value": 60.0}}}}
        (dirpath / "spec_used.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        rows = ["TIME_s,UY_MID_m,RF_X1_N,RF_SY_N"]
        n = int(round(t_end / dt))
        for i in range(n + 1):
            tt = 1e-6 + i * dt
            uu = -sag + 0.2 * math.exp(-2.0 * tt) * (1 - math.cos(20 * tt))
            rows.append(f"{tt:.7g},{uu:.7g},{-80000:.7g},{w_total - w_unl:.7g}")
        (dirpath / "out_time.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        # 顺带造一份最小 job.out：无 ERROR、带卸载前静力残差
        (dirpath / "job.out").write_text(
            " ***** ANSYS SOLUTION *****\n SOLVE\n"
            " PARAMETER STATUS-  (  4 PARAMETERS DEFINED)\n"
            "      RF_SUMY          -4.6077000E+03   SCALAR\n"
            "      ERR_W            2.30000E-03      SCALAR\n", encoding="utf-8")

    ok_case = work / "R18_ok"
    bad_case = work / "R18_bad"
    make_case(ok_case, w_total=5000.0, w_unl=40 * 9.80665, sag=5.0)
    make_case(bad_case, 5000.0, 40 * 9.80665, sag=5.0)
    # 把 bad 的 ΣRF_Y 改成只扣掉一半冰重
    txt = (bad_case / "out_time.csv").read_text(encoding="utf-8").splitlines()
    half = f"{5000.0 - 0.5 * 40 * 9.80665:.7g}"
    (bad_case / "out_time.csv").write_text(
        "\n".join([txt[0]] + [ln.rsplit(",", 1)[0] + "," + half for ln in txt[1:]]) + "\n",
        encoding="utf-8")
    r_ok = run([PY, str(ROOT / "scripts" / "check_results.py"), str(ok_case)])
    r_bad = run([PY, str(ROOT / "scripts" / "check_results.py"), str(bad_case)])
    st_ok = json.loads((ok_case / "accept.json").read_text(encoding="utf-8"))["status"]
    st_bad = json.loads((bad_case / "accept.json").read_text(encoding="utf-8"))["status"]
    rec("R18", "门4/门5 判据（质量对账）", st_ok == "PASS" and st_bad == "BLOCK"
        and r_ok.returncode == 0 and r_bad.returncode == 1
        and (ok_case / "accept.txt").is_file(),
        f"一致数据 {st_ok}（rc={r_ok.returncode}）、冰重只扣一半 {st_bad}（rc={r_bad.returncode}）")

    # R19 拓扑连通性（v2.5.0 引入的真缺陷）：多跨必须连成 1 个连通分量，
    # 中间支点各接左右两跨；并验证"漏一个支点后首单元"能被同一指标抓住。
    sys.path.insert(0, str(ROOT / "scripts"))
    from gen_apdl import build_geometry as _bg19
    from gen_apdl import load_spec as _ls19

    def comps_of(nodes, elems):
        wire = [n["id"] for n in nodes if n["role"] == "wire"]
        adj = {i: set() for i in wire}
        for e in elems:
            if e["role"] != "cable":
                continue
            adj[e["n1"]].add(e["n2"])
            adj[e["n2"]].add(e["n1"])
        seen, comps = set(), []
        for i in wire:
            if i in seen:
                continue
            st, c = [i], 0
            seen.add(i)
            while st:
                u = st.pop()
                c += 1
                for v in adj[u]:
                    if v not in seen:
                        seen.add(v)
                        st.append(v)
            comps.append(c)
        return wire, adj, comps

    ok19, det19 = True, []
    for nm in ("two_span_insulator_ice.json", "three_span_turn_ice.json", "multistage_release.json"):
        sp = _ls19(ROOT / "assets" / "specs" / nm)
        nd, el, sup, _tp = _bg19(sp)
        wire, adj, comps = comps_of(nd, el)
        cab = [e for e in el if e["role"] == "cable"]
        inner = sup[1:-1]
        good = (len(comps) == 1 and len(cab) == len(wire) - 1
                and all(len(adj[k]) == 2 for k in inner))
        det19.append(f"{nm.split('_')[0]}: comps={comps} elems={len(cab)}/{len(wire)-1}")
        ok19 = ok19 and good
    # 敏感性：人为删掉中间支点后首个单元，同一指标必须变成 2 个分量
    sp = _ls19(ROOT / "assets" / "specs" / "two_span_insulator_ice.json")
    nd, el, sup, _tp = _bg19(sp)
    cut = [e for e in el if e["role"] == "cable" and e["n1"] == sup[1] or
           e["role"] == "cable" and e["n2"] == sup[1]][:1]
    broke = [e for e in el if e not in cut]
    _, _, comps_bad = comps_of(nd, broke)
    sens = len(comps_bad) == 2
    rec("R19", "多跨拓扑连通性（含敏感性反例）", ok19 and sens,
        "；".join(det19) + f"；删支点后首单元→comps={comps_bad}（敏感性={sens}）")

    # R20 悬垂串材料号与质量账：MAT,2 必须紧贴串单元之前，串重必须进 W_TOTAL
    out20 = work / "R20"
    out20.mkdir(parents=True, exist_ok=True)
    r = run([PY, str(ROOT / "scripts" / "gen_apdl.py"),
             str(ROOT / "assets" / "specs" / "two_span_insulator_ice.json"),
             "-o", str(out20), "--strict"])
    ok20, det20 = False, f"gen rc={r.returncode}"
    if r.returncode == 0:
        mdl = (out20 / "01_model.mac").read_text(encoding="utf-8").splitlines()
        i_str = next((i for i, l in enumerate(mdl) if l.startswith("E,") and
                      "悬垂串单元" in "\n".join(mdl[max(0, i - 6):i])), None)
        i_mat2 = next((i for i, l in enumerate(mdl) if l.startswith("MAT,2")), None)
        i_mat1 = next((i for i, l in enumerate(mdl) if l.startswith("MAT,1")), None)
        ok_mat = (i_mat2 is not None and i_str is not None and i_mat2 < i_str
                  and i_mat1 is not None and i_mat1 > i_str)
        par = {k.strip(): v for k, v in
               (l.split("=", 1) for l in
                (out20 / "params.mac").read_text(encoding="utf-8").splitlines()
                if "=" in l and not l.strip().startswith("!"))}
        num = lambda k: float(par[k].split("!")[0])
        wc, wi, ws, wt = num("W_CABLE"), num("W_ICE"), num("W_STRING"), num("W_TOTAL")
        ok_w = ws > 0 and abs(wc + wi + ws - wt) < 1e-6 * wt
        # 覆冰质量单元实常数之和必须等于 W_ICE/g
        masses = [float(l.split(",")[2]) for l in mdl if l.startswith("R,")]
        ok_ice = abs(sum(masses) * 9.80665 - wi) < 1e-4 * wi
        ok20 = ok_mat and ok_w and ok_ice
        det20 = (f"MAT,2 在串单元前={ok_mat}；W_STRING={ws:.1f} N、"
                 f"W 合计自洽={ok_w}；Σm_ice={sum(masses):.1f} kg 对 W_ICE={wi:.1f} N={ok_ice}")
    rec("R20", "悬垂串材料号 + 质量账（含串重）", ok20, det20)

    # R21 默认值必须进台账、--strict 必须拒：缺材料/初张力的最小规格不许出模型
    min_spec = work / "min.json"
    min_spec.write_text(json.dumps({"name": "minimal",
                                    "geometry": {"spans": [{"value": 200.0, "state": "GIVEN", "source": "测试"}]}},
                                   ensure_ascii=False), encoding="utf-8")
    r_strict = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(min_spec),
                    "-o", str(work / "min_strict"), "--strict"])
    ok_guard = r_strict.returncode != 0 and "ASSUMED" in (r_strict.stdout + r_strict.stderr)
    r_lax = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(min_spec), "-o", str(work / "min_lax")])
    led = (work / "min_lax" / "evidence_ledger.csv").read_text(encoding="utf-8")
    n_assumed = led.count(",ASSUMED,")
    rec("R21", "默认值入台账 / --strict 拒绝缺参数", ok_guard and r_lax.returncode == 0 and n_assumed >= 5,
        f"--strict 拒绝={ok_guard}；非 strict 台账 ASSUMED 行={n_assumed}（旧版为 0）")

    # R22 输入白名单：模型名注入、卸载目标拼错、未识别字段，三者都必须拒绝
    base22 = json.loads((ROOT / "assets" / "specs" / "two_span_insulator_ice.json").read_text(encoding="utf-8"))
    def bad22(tag, mut):
        d = json.loads(json.dumps(base22))
        mut(d)
        fp = work / f"bad22_{tag}.json"
        fp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        rr = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(fp), "-o", str(work / f"bad22_{tag}")])
        return rr.returncode != 0
    ok_a = bad22("name", lambda d: d.__setitem__("name", "bad\n/EXIT,NOSAVE"))
    ok_b = bad22("target", lambda d: d["analysis"]["unload"].__setitem__("target", "typo"))
    ok_c = bad22("key", lambda d: d["analysis"]["unload"].__setitem__("x_begin", 1.0))
    mac_ok = not any((work / "bad22_name" / "01_model.mac").is_file() for _ in [0])
    rec("R22", "输入白名单（名称注入/目标拼错/未知字段）", ok_a and ok_b and ok_c and mac_ok,
        f"名称注入被拒={ok_a}；target 拼错被拒={ok_b}；未知字段被拒={ok_c}；未落盘宏={mac_ok}")

    # R23 执行状态真实性：exit 0 但没有日志/结果，不许标 COMPLETED
    # 假求解器是 #!/bin/sh 脚本，Windows 上根本执行不了（以前不守卫 → 整个回归在 Windows 崩掉，
    # 官方基线永远拿不到）。非 POSIX 平台显式 SKIP，等价覆盖看 R30。
    if os.name == "posix":
        fake = work / "fake_solver"
        fake.mkdir(parents=True, exist_ok=True)
        sh = fake / "ansys999"
        sh.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        sh.chmod(0o755)
        fd = work / "fake_run"
        fd.mkdir(parents=True, exist_ok=True)
        (fd / "run.mac").write_text("! nothing\n", encoding="utf-8")
        r23 = run([PY, str(ROOT / "scripts" / "run_ansys.py"), str(fd / "run.mac"), "--exe", str(sh)])
        st23 = json.loads((fd / "run_manifest.json").read_text(encoding="utf-8-sig"))["status"]
        # 正例：写日志 + 新结果文件，应判 COMPLETED
        good_sh = fake / "ansys998"
        good_sh.write_text('#!/bin/sh\necho "*** ANSYS LOG ***" > run.out\n'
                           'head -1 run.mac > out_time.csv\nexit 0\n', encoding="utf-8")
        good_sh.chmod(0o755)
        gd = work / "good_run"
        gd.mkdir(parents=True, exist_ok=True)
        (gd / "run.mac").write_text("TIME_s,UY\n", encoding="utf-8")
        r23g = run([PY, str(ROOT / "scripts" / "run_ansys.py"), str(gd / "run.mac"), "--exe", str(good_sh)])
        st23g = json.loads((gd / "run_manifest.json").read_text(encoding="utf-8-sig"))["status"]
        rec("R23", "执行状态真实性（假求解器不许 COMPLETED）",
            st23 == "FAILED" and r23.returncode == 1 and st23g == "COMPLETED" and r23g.returncode == 0,
            f"无日志无结果→{st23}(rc={r23.returncode})；有日志有新结果→{st23g}(rc={r23g.returncode})")
    else:
        rec("R23", "执行状态真实性（假求解器不许 COMPLETED）", False,
            "假求解器是 sh 脚本，Windows 跳过；由 R30 覆盖同一判定路径", skipped=True)

    # R30 给错 exe：必须落 FAILED 清单，不许崩（Linux 的 Exec format error 与 Windows 的
    # WinError 193 都是 OSError，走的同一条分支）
    bad_exe = work / "not_an_exe"
    bad_exe.write_bytes(b"\x00\x01\x02 not executable")
    try:
        bad_exe.chmod(0o755)
    except OSError:
        pass
    d30 = work / "R30"
    d30.mkdir(parents=True, exist_ok=True)
    (d30 / "run.mac").write_text("! nothing\n", encoding="utf-8")
    r30 = run([PY, str(ROOT / "scripts" / "run_ansys.py"), str(d30 / "run.mac"), "--exe", str(bad_exe)])
    mf30 = d30 / "run_manifest.json"
    st30 = json.loads(mf30.read_text(encoding="utf-8-sig"))["status"] if mf30.is_file() else "NO_MANIFEST"
    ok30 = (r30.returncode == 1 and st30 == "FAILED" and "启动失败" in (r30.stdout + r30.stderr)
            and "Traceback" not in (r30.stdout + r30.stderr))
    rec("R30", "坏 exe：落 FAILED 清单且不打栈", ok30, f"status={st30}、rc={r30.returncode}")

    # R31 记事本 UTF-8 BOM：必须照常读取，不许 traceback
    src = (ROOT / "assets" / "specs" / "single_span_ice.json").read_text(encoding="utf-8-sig")
    bom_spec = work / "bom_spec.json"
    bom_spec.write_bytes(b"\xef\xbb\xbf" + src.encode("utf-8"))
    r31 = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(bom_spec), "-o", str(work / "R31")])
    ok31 = r31.returncode == 0 and (work / "R31" / "01_model.mac").is_file()
    # 半角引号/少逗号这类坏 JSON 必须给友好提示，不许 traceback
    broken = work / "broken.json"
    broken.write_text('{"name": "x", }', encoding="utf-8")
    r31b = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(broken), "-o", str(work / "R31b")])
    ok31b = r31b.returncode != 0 and "Traceback" not in (r31b.stdout + r31b.stderr)
    rec("R31", "UTF-8 BOM 可读 + 坏 JSON 友好报错", ok31 and ok31b,
        f"BOM 生成成功={ok31}；坏 JSON 无栈={ok31b}")

    # R32 非 ASCII 输出目录：必须在生成阶段就拒（以前只到 run_ansys 才算）
    cn_dir = work / "中文目录"
    r32 = run([PY, str(ROOT / "scripts" / "gen_apdl.py"),
               str(ROOT / "assets" / "specs" / "single_span_ice.json"), "-o", str(cn_dir)])
    r32b = run([PY, str(ROOT / "scripts" / "gen_frame.py"),
                str(ROOT / "assets" / "structures" / "beam_simple.json"), "-o", str(cn_dir)])
    wrote = cn_dir.is_dir() and any(cn_dir.glob("*.mac"))
    ok32 = r32.returncode == 1 and r32b.returncode == 1 and not wrote
    rec("R32", "非 ASCII 输出目录在生成阶段即拒", ok32,
        f"gen_apdl rc={r32.returncode}、gen_frame rc={r32b.returncode}、未落盘={not wrote}")

    # R33 输入矛盾阻断：反算呼高超 5% → derive rc=2 + blocked；门2 BLOCK；--strict 拒生成
    r33 = run([PY, str(ROOT / "scripts" / "derive_spec.py"),
               str(ROOT / "assets" / "cards" / "liupanshui_n1n4.json"), "-o", str(work / "R33")])
    sp33 = work / "R33" / "spec.json"
    blocked33 = json.loads(sp33.read_text(encoding="utf-8-sig")).get("blocked", []) if sp33.is_file() else []
    mc33 = run([PY, str(ROOT / "scripts" / "model_check.py"), str(sp33)])
    g33 = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(sp33), "-o", str(work / "R33g"), "--strict"])
    ok33 = (r33.returncode == 2 and len(blocked33) >= 2 and mc33.returncode == 1
            and g33.returncode == 1 and not (work / "R33g" / "01_model.mac").is_file())
    # R34 未装 jsonschema 时不许静默跳过：要走内置最小校验并把"未用 jsonschema"写进 model.json
    shadow = work / "no_jsonschema"
    shadow.mkdir(parents=True, exist_ok=True)
    (shadow / "jsonschema.py").write_text('raise ImportError("blocked by R34")\n', encoding="utf-8")
    env34 = dict(os.environ, PYTHONPATH=str(shadow))
    d34 = work / "R34"
    r34 = run([PY, str(ROOT / "scripts" / "spec2model.py"),
               str(ROOT / "assets" / "specs" / "single_span_ice.json"),
               "-o", str(d34), "--validate"], env=env34)
    md34 = json.loads((d34 / "model.json").read_text(encoding="utf-8-sig")) if (d34 / "model.json").is_file() else {}
    tag34 = str(md34.get("_validated_by", ""))
    # 负例：把一条单元的节点改成不存在的 id，内置校验必须报出来
    probe = ("import sys,json;sys.path.insert(0,r'%s/scripts');import spec2model as m;"
             "sch=json.load(open(r'%s/schemas/model_spec.schema.json'));"
             "mo=json.load(open(r'%s/model.json'));mo['members'][0]['n2']=999999;"
             "print(len(m.mini_validate(mo,sch)))" % (ROOT, ROOT, d34))
    r34b = run([PY, "-c", probe], env=env34)
    neg34 = r34b.returncode == 0 and int((r34b.stdout.strip().splitlines() or ["0"])[-1]) >= 1
    ok34 = r34.returncode == 0 and "mini_validate" in tag34 and "jsonschema）" not in tag34 and neg34
    rec("R34", "无 jsonschema 时走内置最小校验且不谎报", ok34,
        f"rc={r34.returncode}、_validated_by={tag34[:28] or '缺失'}、负例被抓={neg34}")

    rec("R33", "输入矛盾（反算呼高超阈值）一路阻断", ok33,
        f"derive rc={r33.returncode}、blocked {len(blocked33)} 项、门2 rc={mc33.returncode}、"
        f"gen --strict rc={g33.returncode}")

    # R24 CSV 自检：空数据/Inf 必须报错
    e24 = work / "empty.csv"
    e24.write_text("TIME_s,UY_M\n", encoding="utf-8")
    r24a = run([PY, str(ROOT / "scripts" / "csv_selfcheck.py"), str(e24), "--time", "TIME_s"])
    i24 = work / "inf.csv"
    i24.write_text("TIME_s,UY_M\n0,1.0\n0.001,inf\n", encoding="utf-8")
    r24b = run([PY, str(ROOT / "scripts" / "csv_selfcheck.py"), str(i24), "--time", "TIME_s",
                "--field", "UY_M"])
    rec("R24", "CSV 自检（空数据/Inf）", r24a.returncode != 0 and r24b.returncode != 0,
        f"空数据 rc={r24a.returncode}；Inf rc={r24b.returncode}")

    # R25 L1（model.json）与 L3（宏）必须同一套模型：正常一致，改一个节点坐标必须被抓
    out25 = work / "R25"
    out25.mkdir(parents=True, exist_ok=True)
    spec25 = ROOT / "assets" / "specs" / "two_span_insulator_ice.json"
    a = run([PY, str(ROOT / "scripts" / "spec2model.py"), str(spec25), "-o", str(out25)])
    b = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(spec25), "-o", str(out25), "--strict"])
    c = run([PY, str(ROOT / "scripts" / "crosscheck_l1l2.py"), str(out25)])
    # 负例：把 L1 里某节点抬高 1 mm，对拍必须失败
    mj = json.loads((out25 / "model.json").read_text(encoding="utf-8"))
    mj["nodes"][10]["xyz"][1] += 0.001
    (out25 / "model.json").write_text(json.dumps(mj, ensure_ascii=False), encoding="utf-8")
    c_bad = run([PY, str(ROOT / "scripts" / "crosscheck_l1l2.py"), str(out25)])
    rec("R25", "L1/L3 一致性对拍（含负例）",
        a.returncode == 0 and b.returncode == 0 and c.returncode == 0 and c_bad.returncode == 1,
        f"一致时 rc={c.returncode}；改 1 mm 后 rc={c_bad.returncode}"
        + ("" if c_bad.returncode == 1 else "（对拍不敏感，等于没查）"))

    # R26 换分析类型时旧宏必须清掉；output.fields 必须真控列且格式串字段数同步
    d26 = work / "R26"
    d26.mkdir(parents=True, exist_ok=True)
    spec_tr = ROOT / "assets" / "specs" / "single_span_ice.json"
    spec_st = ROOT / "assets" / "specs" / "static_only.json"
    run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(spec_tr), "-o", str(d26), "--strict"])
    had = (d26 / "03_transient.mac").is_file()
    r26 = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(spec_st), "-o", str(d26), "--strict"])
    gone = not (d26 / "03_transient.mac").is_file()
    ok_clean = had and gone and r26.returncode == 0 and "删除" in r26.stdout

    d26b = json.loads((ROOT / "assets" / "specs" / "two_span_insulator_ice.json").read_text(encoding="utf-8"))
    d26b["output"] = {"fields": ["UY_MID_m", "SWAY_deg"]}
    f26 = work / "fields.json"
    f26.write_text(json.dumps(d26b, ensure_ascii=False), encoding="utf-8")
    r26b = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(f26), "-o", str(work / "R26b"), "--strict"])
    post26 = (work / "R26b" / "04_post.mac").read_text(encoding="utf-8") if r26b.returncode == 0 else ""
    got = [ln for ln in post26.splitlines() if ln.startswith("*VWRITE")]
    fmt = [ln for ln in post26.splitlines() if ln.strip().startswith("(A8")]
    ok_fld = (r26b.returncode == 0 and got and got[0].count("'") == 6
              and fmt and fmt[0].count("A8") == 3)
    # 未知列名必须报错
    d26c = json.loads((ROOT / "assets" / "specs" / "single_span_ice.json").read_text(encoding="utf-8"))
    d26c["output"] = {"fields": ["UY_MID_m", "NO_SUCH_COL"]}
    f26c = work / "fields_bad.json"
    f26c.write_text(json.dumps(d26c, ensure_ascii=False), encoding="utf-8")
    r26c = run([PY, str(ROOT / "scripts" / "gen_apdl.py"), str(f26c), "-o", str(work / "R26c")])
    ok_unknown = r26c.returncode != 0
    rec("R26", "旧宏清理 + output.fields 真控列", ok_clean and ok_fld and ok_unknown,
        f"切 static 删 03_transient={ok_clean}；列筛选后 *VWRITE 3 列={bool(ok_fld)}；"
        f"未知列被拒={ok_unknown}")

    # R27 通用梁：简支梁挠度对解析解 5qL^4/(384EI)；gen_frame 产物必须过 lint
    S = ROOT / "scripts"
    A = ROOT / "assets" / "structures"
    r27 = run([PY, str(S / "frame_solve.py"), str(A / "beam_simple.json"),
               "--json", str(work / "beam_ref.json")])
    beam_ok, beam_d = False, (r27.stderr or r27.stdout)[-200:]
    if r27.returncode == 0:
        ref = json.loads((work / "beam_ref.json").read_text(encoding="utf-8"))
        th = 5 * 10000.0 * 6 ** 4 / (384 * 2.1e11 * (0.2 * 0.4 ** 3 / 12))
        beam_ok = abs(ref["u_max"] - th) / th < 0.01
        beam_d = f"{ref['u_max'] * 1e3:.4f} mm vs 理论 {th * 1e3:.4f} mm"
    g27 = run([PY, str(S / "gen_frame.py"), str(A / "beam_simple.json"),
               "-o", str(work / "R27"), "--check"])
    t27 = (work / "R27" / "01_model.mac").read_text(encoding="utf-8") if g27.returncode == 0 else ""
    ok27 = g27.returncode == 0 and "ET,1,BEAM188" in t27 and "SECDATA,0.2,0.4" in t27
    rec("R27", "通用梁：挠度对解析解 + 建模产物", beam_ok and ok27, f"{beam_d}；GEN+LINT={ok27}")

    # R28 通用桁架：合位移对 P*Σ(n^2L)/(EA)；LINK180 + SECDATA(A)
    r28 = run([PY, str(S / "frame_solve.py"), str(A / "truss_triangle.json"),
               "--json", str(work / "truss_ref.json")])
    tr_ok, tr_d = False, (r28.stderr or r28.stdout)[-200:]
    if r28.returncode == 0:
        ref = json.loads((work / "truss_ref.json").read_text(encoding="utf-8"))
        Ld = (2.0 ** 2 + 3.0 ** 2) ** 0.5           # 斜杆长 sqrt(13)=3.6056 m（半跨2、高3）
        sin_t = 3.0 / Ld                            # 0.8321
        n_d = 1.0 / (2.0 * sin_t)                    # 斜杆轴力系数 0.6009
        n_b = n_d * (2.0 / Ld)                       # 下弦（压）系数 0.3333
        sig = 2 * n_d ** 2 * Ld + n_b ** 2 * 4.0
        th = 20000.0 * sig / (2.1e11 * 1.0e-3)
        # 单位荷载法给的是**竖向**位移，取顶点 UY 比，不比合位移（合位移含水平分量）
        apex = next(n for n in ref["nodes"] if n["id"] == 3)
        uy = abs(apex["U"][1])
        tr_ok = abs(uy - th) / th < 0.01
        tr_d = (f"顶点 UY {uy * 1e3:.4f} mm vs 理论 {th * 1e3:.4f} mm"
                f"（合位移 {ref['u_max'] * 1e3:.4f} mm 含水平分量）")
    g28 = run([PY, str(S / "gen_frame.py"), str(A / "truss_triangle.json"),
               "-o", str(work / "R28"), "--check"])
    t28 = (work / "R28" / "01_model.mac").read_text(encoding="utf-8") if g28.returncode == 0 else ""
    ok28 = g28.returncode == 0 and "ET,1,LINK180" in t28 and "SECTYPE,1,LINK" in t28
    rec("R28", "通用桁架：位移对解析解 + LINK180 建模", tr_ok and ok28, f"{tr_d}；GEN+LINT={ok28}")

    # R29 竖向杆件坐标变换（ex 不沿全局 X）+ 无约束必须被两条链都拒
    r29 = run([PY, str(S / "frame_solve.py"), str(A / "cantilever_y.json"),
               "--json", str(work / "cant_ref.json")])
    c_ok, c_d = False, (r29.stderr or r29.stdout)[-200:]
    if r29.returncode == 0:
        import math as _m
        ref = json.loads((work / "cant_ref.json").read_text(encoding="utf-8"))
        I = _m.pi * (0.06 ** 4 - 0.05 ** 4) / 4
        th = 5000.0 * 3.0 ** 3 / (3 * 2.1e11 * I)
        c_ok = abs(ref["u_max"] - th) / th < 0.01
        c_d = f"竖杆悬臂 {ref['u_max'] * 1e3:.3f} mm vs 理论 {th * 1e3:.3f} mm"
    bad = json.loads((A / "beam_simple.json").read_text(encoding="utf-8"))
    for n in bad["nodes"]:
        n["fix"] = []
    fb = work / "no_fix.json"
    fb.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    rb = run([PY, str(S / "frame_solve.py"), str(fb)])
    rg = run([PY, str(S / "gen_frame.py"), str(fb), "-o", str(work / "R29b")])
    rej = rb.returncode != 0 and rg.returncode != 0
    rec("R29", "竖杆坐标变换 + 无约束必拒", c_ok and rej,
        f"{c_d}；无约束被拒 solve={rb.returncode != 0} gen={rg.returncode != 0}")

    # R35 三维梁的定向节点：每根 beam 必须带 K，K 点在 ey 一侧、距中点为 0.1L
    A2 = ROOT / "assets" / "structures"
    g35 = run([PY, str(ROOT / "scripts" / "gen_frame.py"), str(A2 / "frame3d.json"),
               "-o", str(work / "R35"), "--check"])
    t35 = (work / "R35" / "01_model.mac").read_text(encoding="utf-8-sig") if g35.returncode == 0 else ""
    e_lines = [ln for ln in t35.splitlines() if ln.startswith("E,")]
    three = [ln for ln in e_lines if len(ln.split(",")) == 4]
    probe = (
        "import sys,json,math;sys.path.insert(0,r'%s/scripts');"
        "from frame_model import load_structure, orientation_point, elem_axes;"
        "st=load_structure(r'%s');"
        "out=[]\n"
        "for m in st['members']:\n"
        "    nm={n['id']:n for n in st['nodes']}\n"
        "    _,ey,_,L=elem_axes(st,m);k=orientation_point(st,m)\n"
        "    a,b=nm[m['i']],nm[m['j']]\n"
        "    mid=[0.5*(a[c]+b[c]) for c in 'xyz']\n"
        "    d=[k[i]-mid[i] for i in range(3)]\n"
        "    out.append([round(sum(d[i]*ey[i] for i in range(3)),9), round(math.dist(k,mid)/L,9)])\n"
        "print(json.dumps(out))" % (ROOT, A2 / "frame3d.json"))
    r35b = run([PY, "-c", probe])
    try:
        chk = json.loads((r35b.stdout.strip().splitlines() or ["[]"])[-1])
        k_ok = bool(chk) and all(abs(c[0] - 0.1 * 1.0) < 1e-6 or abs(c[1] - 0.1) < 1e-6 for c in chk)
        k_ok = bool(chk) and all(c[0] > 0 and abs(c[1] - 0.1) < 1e-6 for c in chk)
    except Exception:
        k_ok = False
    sv35 = run([PY, str(ROOT / "scripts" / "frame_solve.py"), str(A2 / "frame3d.json")])
    ok35 = (g35.returncode == 0 and len(three) == 2 and k_ok and sv35.returncode == 0
            and "最大合位移" in sv35.stdout)
    rec("R35", "三维梁定向节点（沿 Z 的杆件不再退化）", ok35,
        f"E 三节点 {len(three)}/2；K 在 ey 一侧且 =0.1L：{k_ok}；frame_solve 收敛={sv35.returncode == 0}")

    # R36 通用链验收门：正例通过，反力错 30% / 位移错 5% / 空 CSV 必须 BLOCK
    d36 = work / "R36"
    d36.mkdir(parents=True, exist_ok=True)
    (d36 / "structure_used.json").write_text(
        (ROOT / "assets" / "structures" / "beam_simple.json").read_text(encoding="utf-8-sig"),
        encoding="utf-8")
    ref36 = work / "ref36.json"
    run([PY, str(ROOT / "scripts" / "frame_solve.py"),
         str(ROOT / "assets" / "structures" / "beam_simple.json"), "--json", str(ref36)])
    hdr = ["TIME_s", "NODE", "UX_m", "UY_m", "UZ_m", "RX_rad", "RY_rad", "RZ_rad",
           "FX_N", "FY_N", "FZ_N"]

    def write_csv(path, fy_scale=1.0, uy_scale=1.0, rows=7):
        lines = [",".join(hdr)]
        for nid in range(1, rows + 1):
            uy = (-0.7533e-3 if nid == 4 else 0.0) * uy_scale
            fy = (30000.0 if nid in (1, 7) else 0.0) * fy_scale
            lines.append(f"0.0,{nid},0.0,{uy},0.0,0,0,0,0,{fy},0")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def gate(path, name, **kw):
        d = d36 / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "structure_used.json").write_text(
            (d36 / "structure_used.json").read_text(encoding="utf-8-sig"), encoding="utf-8")
        if kw.get("empty"):
            (d / "out_nodes.csv").write_text(",".join(hdr) + "\n", encoding="utf-8")
        else:
            write_csv(d / "out_nodes.csv", kw.get("fy", 1.0), kw.get("uy", 1.0))
        return run([PY, str(ROOT / "scripts" / "frame_check.py"), str(d), "--ref", str(ref36)])

    r36a = gate("/ok", "ok")
    r36b = gate("/fy_low", "fy_low", fy=0.7)
    r36c = gate("/uy_off", "uy_off", uy=1.05)
    r36d = gate("/empty", "empty", empty=True)
    ok36 = (r36a.returncode == 0 and r36b.returncode == 1 and r36c.returncode == 1
            and r36d.returncode == 1)
    rec("R36", "通用链验收门（反力/位移/空 CSV）", ok36,
        f"正例 rc={r36a.returncode}；反力×0.7 rc={r36b.returncode}；位移×1.05 rc={r36c.returncode}；"
        f"只有表头 rc={r36d.returncode}")

    # R37 单位换算：mm/N/MPa 写法必须与 SI 写法算出同一结果
    si = json.loads((A2 / "beam_simple.json").read_text(encoding="utf-8-sig"))
    mm = json.loads((A2 / "beam_simple.json").read_text(encoding="utf-8-sig"))
    mm["units"] = {"length": "mm", "force": "N", "stress": "MPa"}
    for n_ in mm["nodes"]:
        for c in ("x", "y", "z"):
            n_[c] = n_[c] * 1000.0
    for sec in mm["sections"]:
        for c in ("b", "h"):
            sec[c] = sec[c] * 1000.0
    for mat in mm["materials"]:
        mat["E"] = mat["E"] / 1e6            # Pa → MPa
        mat["rho"] = mat["rho"] / 1e9        # kg/m³ → kg/mm³
    for mb in mm["members"]:
        mb["load"]["w"] = mb["load"]["w"] / 1000.0   # N/m → N/mm
    for ld in mm.get("loads", []):
        pass
    f37 = work / "beam_mm.json"
    f37.write_text(json.dumps(mm, ensure_ascii=False, indent=2), encoding="utf-8")
    v37 = run([PY, str(ROOT / "scripts" / "frame_solve.py"), str(f37), "--json", str(work / "mm.json")])
    v37b = run([PY, str(ROOT / "scripts" / "frame_solve.py"), str(A2 / "beam_simple.json"),
                "--json", str(work / "si.json")])
    ok37 = False
    if v37.returncode == 0 and v37b.returncode == 0:
        a_ = json.loads((work / "mm.json").read_text(encoding="utf-8-sig"))["u_max"]
        b_ = json.loads((work / "si.json").read_text(encoding="utf-8-sig"))["u_max"]
        ok37 = abs(a_ - b_) / b_ < 1e-9
    g37 = run([PY, str(ROOT / "scripts" / "gen_frame.py"), str(f37), "-o", str(work / "R37")])
    mmac = (work / "R37" / "params.mac").read_text(encoding="utf-8-sig") if g37.returncode == 0 else ""
    ok37 = ok37 and g37.returncode == 0 and "M_TOTAL      = 3768" in mmac
    rec("R37", "单位换算 mm/N/MPa 与 SI 等价", ok37,
        "位移一致" + ("、宏观质量 3768 kg 保持" if "M_TOTAL      = 3768" in mmac else "、质量不符"))

    # R38 量级自检：坐标按 mm 写但不声明单位 → 必须给出"跨度异常"提示
    big = json.loads((A2 / "beam_simple.json").read_text(encoding="utf-8-sig"))
    big.pop("units", None)
    for n_ in big["nodes"]:
        for c in ("x", "y", "z"):
            n_[c] = n_[c] * 1000.0
    f38 = work / "beam_mm_nodecl.json"
    f38.write_text(json.dumps(big, ensure_ascii=False, indent=2), encoding="utf-8")
    r38 = run([PY, str(ROOT / "scripts" / "gen_frame.py"), str(f38), "-o", str(work / "R38")])
    ok38 = r38.returncode == 0 and "异常大" in r38.stdout and "未声明 units" in r38.stdout
    rec("R38", "量级自检（mm 当 m 会被提示）", ok38,
        "提示出现" if ok38 else (r38.stdout + r38.stderr)[-160:])

    rec("R09", "真 ANSYS 求解冒烟", False, "需 MAPDL 环境，在 Windows 侧执行", skipped=True)
    w = max(len(r[1]) for r in RESULTS)
    print("\n回归结果")
    for cid, name, st, detail in RESULTS:
        print(f"  {cid} {name.ljust(w)}  {st:4}  {detail}")
    nf = sum(1 for r in RESULTS if r[2] == "FAIL")
    print(f"\nFAIL {nf} / PASS {sum(1 for r in RESULTS if r[2]=='PASS')} / "
          f"SKIP {sum(1 for r in RESULTS if r[2]=='SKIP')}")

    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if nf else 0


if __name__ == "__main__":
    sys.exit(main())
