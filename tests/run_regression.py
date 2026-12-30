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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
RESULTS = []


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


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
    card = ROOT / "assets" / "cards" / "liupanshui_n1n4.json"
    r = run([PY, str(ROOT / "scripts" / "derive_spec.py"), str(card), "-o", str(out14)])
    if r.returncode != 0:
        rec("R14", "图纸 → 规格（控制条件/H/垂度）", False, f"derive_spec rc={r.returncode}: {r.stdout[-300:]}")
    else:
        sp14 = json.loads((out14 / "spec.json").read_text(encoding="utf-8"))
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

    rec("R01", "梁（BEAM188）", False, "本仓库生成器只支持索体系", skipped=True)
    rec("R02", "空间桁架", False, "本仓库生成器只支持索体系", skipped=True)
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
