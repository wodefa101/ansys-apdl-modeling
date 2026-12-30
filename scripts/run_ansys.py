#!/usr/bin/env python3
"""run_ansys.py —— 组织 ANSYS 批处理命令并扫日志。

做的事：
  1. 校验工作目录为纯 ASCII（中文路径是 APDL 最常见的静默失败源）
  2. 拼出 ansys -b -m <mem> -np <np> -j <job> -i <mac> -o <job>.out
  3. --dry-run 只打印命令；否则执行
  4. 跑完扫 .out：ERROR 行、位移超限、近零/负主元、未收敛提示，给摘要
  5. 每次运行都写 run_manifest.json（契约见 runtime/adapter_contract.md）：状态、退出码、
     时间、deck 与 spec 的 sha256、结果文件清单。失败也写，且不写 COMPLETED。

用法:
    python3 run_ansys.py job.mac --dry-run
    python3 run_ansys.py job.mac --exe "C:/Program Files/ANSYS Inc/v222/ansys/bin/winx64/ANSYS222.exe" -np 4 -m 8192
退出码: 日志中有 *** ERROR *** 或命令返回非 0 时为 1。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ERROR_PAT = re.compile(r"\*\*\*\s*ERROR\s*\*\*\*", re.I)
WARN_PAT = re.compile(r"\*\*\*\s*WARNING\s*\*\*\*", re.I)
KEY_PATTERNS = [
    ("位移超限", re.compile(r"displacement limit|large deflection|excessive displacement", re.I)),
    ("近零主元", re.compile(r"near[- ]zero pivot|negative pivot|zero pivot", re.I)),
    ("未收敛", re.compile(r"solution not converged|not converged|bisection", re.I)),
    ("单元畸变", re.compile(r"negative jacobian|distorted|excessive distortion", re.I)),
]


def sha256(path: Path):
    if not path.is_file():
        return None
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def write_manifest(workdir: Path, mac: Path, status, exit_code, log: Path, notes, t0=None):
    """写 run_manifest.json：状态必须如实，未执行就是 NOT_EXECUTED。"""
    m = {
        "run_id": f"{mac.stem}-{datetime.datetime.now():%Y%m%dT%H%M%S}",
        "status": status,
        "mapdl_release": os.environ.get("ANSYS_EXE", "ansys222"),
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "model_spec_sha256": sha256(workdir / "spec_used.json"),
        "apdl_sha256": sha256(mac),
        "start_time": (t0 or datetime.datetime.now()).isoformat(timespec="seconds"),
        "end_time": datetime.datetime.now().isoformat(timespec="seconds"),
        "exit_code": exit_code,
        "result_files": sorted(p.name for p in workdir.glob("out_*.csv")),
        "log": log.name if log.is_file() else None,
        "notes": notes,
    }
    out = workdir / "run_manifest.json"
    out.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"运行清单: {out}  （status={status}）")
    return m


def ascii_ok(path: Path) -> bool:
    return all(ord(c) < 128 for c in str(path.resolve()))


def scan_log(log: Path, max_show: int = 15):
    if not log.is_file():
        print(f"[警告] 日志不存在: {log}")
        return 0, 0, {}
    text = log.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    errs = [l.strip() for l in lines if ERROR_PAT.search(l)]
    warns = [l.strip() for l in lines if WARN_PAT.search(l)]
    hits = {}
    for name, pat in KEY_PATTERNS:
        found = [l.strip() for l in lines if pat.search(l)]
        if found:
            hits[name] = found

    print(f"\n日志: {log}  ({len(lines)} 行)")
    print(f"  *** ERROR ***: {len(errs)}  *** WARNING ***: {len(warns)}")
    if errs:
        print("  前几条 ERROR:")
        for l in errs[:max_show]:
            print(f"    {l[:160]}")
    if hits:
        print("  关键提示:")
        for name, found in hits.items():
            print(f"    [{name}] {len(found)} 处，例如: {found[0][:150]}")
    if not errs and not hits:
        print("  未发现 ERROR 与关键失败提示。仍需核支反力对账与初始条件继承。")
    return len(errs), len(warns), hits


def main(argv=None):
    ap = argparse.ArgumentParser(description="ANSYS 批处理封装")
    ap.add_argument("mac", help="APDL 宏文件（.mac/.inp）")
    ap.add_argument("--exe", default=os.environ.get("ANSYS_EXE", "ansys222"),
                    help="ANSYS 可执行文件（默认 ansys222，可用环境变量 ANSYS_EXE）")
    ap.add_argument("--job", default=None, help="jobname，默认取宏文件名")
    ap.add_argument("-np", "--np", type=int, default=4, help="并行核数")
    ap.add_argument("-m", "--mem", type=int, default=4096, help="内存上限 MB")
    ap.add_argument("--dry-run", action="store_true", help="只打印命令，不执行")
    args = ap.parse_args(argv)

    mac = Path(args.mac).resolve()
    if not mac.is_file():
        print(f"ERROR: 找不到宏文件 {mac}")
        return 1

    workdir = mac.parent
    if not ascii_ok(workdir):
        print(f"ERROR: 工作目录含非 ASCII 字符: {workdir}")
        print("       ANSYS 2022R1 及更早版本会静默失败。把宏复制到纯 ASCII 目录"
              "（如 D:/ANSYS_Work/run/）再跑。")
        return 1
    if " " in str(workdir):
        print(f"WARN: 工作目录含空格，命令行需完整加引号，部分脚本仍会截断: {workdir}")

    job = args.job or mac.stem
    log = workdir / f"{job}.out"

    cmd = [args.exe, "-b", "-m", str(args.mem), "-np", str(args.np),
           "-j", job, "-i", mac.name, "-o", log.name]

    print("工作目录:", workdir)
    print("命令:", " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd))

    if args.dry_run:
        print("\n(dry-run) 未执行。去掉 --dry-run 即真正求解。")
        write_manifest(workdir, mac, "NOT_EXECUTED", None, log, ["dry-run：命令已生成，未调用求解器"])
        return 0

    if shutil.which(args.exe) is None and not Path(args.exe).is_file():
        print(f"\nERROR: 找不到 ANSYS 可执行文件 '{args.exe}'。"
              f"用 --exe 指定完整路径，或设置环境变量 ANSYS_EXE。")
        return 1

    t0 = datetime.datetime.now()
    proc = subprocess.run(cmd, cwd=str(workdir))
    print(f"\n返回码: {proc.returncode}")
    errs, warns, hits = scan_log(log)

    if proc.returncode != 0 or errs:
        write_manifest(workdir, mac, "FAILED", proc.returncode, log,
                       [f"ERROR 行 {errs} 条"] + [f"{k}: {len(v)} 处" for k, v in hits.items()], t0)
        print("\n结论: 本次求解不能直接使用。先按 references/solution-control.md 排查，"
              "不要因为返回码 0 就认为成功。")
        return 1
    write_manifest(workdir, mac, "COMPLETED", proc.returncode, log,
                   ["日志无 ERROR；尚需支反力对账与初始条件继承核对，未做工程验证"
                    ] + [f"{k}: {len(v)} 处" for k, v in hits.items()], t0)
    print("\n结论: 日志无 ERROR。下一步核对支反力/自重对账与初始条件继承，"
          "再进入后处理。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
