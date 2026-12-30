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
