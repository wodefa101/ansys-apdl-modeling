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


def write_manifest(workdir: Path, mac: Path, status, exit_code, log: Path, notes, t0=None,
                   exe=None, token=None, cmd=None):
    """写 run_manifest.json：状态必须如实，未执行就是 NOT_EXECUTED。"""
    m = {
        "run_id": f"{mac.stem}-{datetime.datetime.now():%Y%m%dT%H%M%S}",
        "status": status,
        "mapdl_exe": exe,
        "mapdl_version_token": token,
        "command": cmd,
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


RELEASE_TOKEN = re.compile(r"v(\d{3})")


def find_mapdl(explicit=None):
    """找 MAPDL 可执行文件。返回 (路径, 版本 token)。

    顺序：显式参数/环境变量 → PATH 里的 ansys### → 常见安装目录里版本号最大的那个。
    不猜版本号含义（v221 是哪个 Release 由 Ansys 决定），只回报原始 token。
    """
    if explicit:
        cand = Path(explicit).expanduser()
        if cand.is_file():
            m = RELEASE_TOKEN.search(str(cand))
            return str(cand), (f"v{m.group(1)}" if m else "unknown")
        found = shutil.which(explicit)
        if found:
            m = RELEASE_TOKEN.search(found)
            return found, (f"v{m.group(1)}" if m else "unknown")

    # PATH 中的 ansys###
    for tok in range(260, 180, -1):
        for name in (f"ansys{tok}", f"ansys{tok}.exe", f"ANSYS{tok}.exe"):
            found = shutil.which(name)
            if found:
                return found, f"v{tok}"

    # 常见安装目录
    patterns = []
    if sys.platform.startswith("win"):
        roots = [Path(os.environ.get("ProgramFiles", r"C:/Program Files")) / "ANSYS Inc",
                 Path(os.environ.get("ProgramFiles(x86)", r"C:/Program Files (x86)")) / "ANSYS Inc"]
        patterns = [r / "v*" / "ansys" / "bin" / "winx64" / "ANSYS*.exe" for r in roots]
    elif sys.platform.startswith("linux"):
        patterns = [Path("/ansys_inc").glob("v*/ansys/bin/ansys*"),
                    Path("/usr/ansys_inc").glob("v*/ansys/bin/ansys*"),
                    Path("/opt").glob("ansys_inc/v*/ansys/bin/ansys*")]

    hits = []
    for pat in patterns:
        if isinstance(pat, Path) and "*" in str(pat):
            import glob as _g
            hits += [Path(h) for h in _g.glob(str(pat))]
        else:
            hits += [p for p in pat if p.is_file()]
    hits = [h for h in hits if not h.name.lower().startswith(("ansysli", "ansysedt"))]
    if not hits:
        return None, None

    def key(p):
        m = RELEASE_TOKEN.search(str(p))
        return (int(m.group(1)) if m else 0, p.stat().st_mtime)

    best = max(hits, key=key)
    m = RELEASE_TOKEN.search(str(best))
    return str(best), (f"v{m.group(1)}" if m else "unknown")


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
    ap.add_argument("--exe", default=os.environ.get("ANSYS_EXE"),
                    help="MAPDL 可执行文件；不给时自动找 PATH 与常见安装目录（也可用环境变量 ANSYS_EXE）")
    ap.add_argument("-p", "--product", default=None,
                    help="产品许可标志，如 ane3fl；多数机构安装已在启动脚本里带好，一般不用给")
    ap.add_argument("--job", default=None, help="jobname，默认取宏文件名")
    ap.add_argument("-np", "--np", type=int, default=4, help="并行核数")
    ap.add_argument("-m", "--mem", type=int, default=4096, help="内存上限 MB")
    ap.add_argument("--timeout", type=int, default=3600,
                    help="求解超时秒数，超时杀进程并记 TIMEOUT（默认 3600）")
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

    exe, token = find_mapdl(args.exe)
    missing = exe is None
    if missing:
        exe = "<MAPDL>"

    cmd = [exe, "-b", "-m", str(args.mem), "-np", str(args.np)]
    if args.product:
        cmd += ["-p", args.product]
    cmd += ["-j", job, "-i", mac.name, "-o", log.name]

    print("工作目录:", workdir)
    print("MAPDL:", exe, f"({token})")
    print("命令:", " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd))

    if args.dry_run:
        if missing:
            print("\n[注意] 本机没找到 MAPDL，上面命令里的 <MAPDL> 是占位；"
                  "真跑前用 --exe 或环境变量 ANSYS_EXE 指定。")
        print("\n(dry-run) 未执行。去掉 --dry-run 即真正求解。")
        write_manifest(workdir, mac, "NOT_EXECUTED", None, log,
                       ["dry-run：命令已生成，未调用求解器"]
                       + (["未找到 MAPDL 可执行文件，命令中为占位符"] if missing else []),
                       exe=None if missing else exe, token=token, cmd=cmd)
        return 0

    if missing:
        print("\nERROR: 没找到 MAPDL 可执行文件。三条路：")
        print('  1) --exe "C:/Program Files/ANSYS Inc/v222/ansys/bin/winx64/ANSYS222.exe"')
        print("  2) 设环境变量 ANSYS_EXE")
        print("  3) 确认 ansys### 已在该终端的 PATH 里")
        write_manifest(workdir, mac, "NOT_CONFIGURED", None, log,
                       ["未找到 MAPDL 可执行文件"], exe=None, token=None, cmd=cmd)
        return 1

    t0 = datetime.datetime.now()
    # 运行前的既存产物快照：用于识别"旧结果冒充本次结果"
    before = {p_.name: p_.stat().st_mtime for p_ in workdir.iterdir() if p_.is_file()}
    try:
        proc = subprocess.run(cmd, cwd=str(workdir), timeout=args.timeout)
        rc = proc.returncode
        timed_out = False
    except subprocess.TimeoutExpired:
        rc, timed_out = None, True
        print(f"\nTIMEOUT: 超过 {args.timeout} s，已终止（结果不可用）")
    except OSError as e:
        # Windows 上给错 exe（非可执行文件、位数不符、路径不存在）会抛 OSError(193/2/5)，
        # 以前没接住 → Python 栈 + 一份清单都不写，看起来像"跑过了"。必须落 FAILED。
        core = [f"启动失败：{type(e).__name__}",
                f"WinError/errno={getattr(e, 'winerror', None) or e.errno}",
                f"exe={exe}",
                "常见原因：路径不是可执行文件、位数/权限不符、或 exe 指向了 .bat/.lnk"]
        write_manifest(workdir, mac, "FAILED", None, log, core, t0, exe, token, cmd)
        print(f"\n启动失败（不是求解失败）：{e}")
        print("已写 run_manifest.json 状态 FAILED；检查 --exe 指向的确实是 ANSYS 可执行文件。")
        return 1
    print(f"\n返回码: {rc}")
    errs, warns, hits = scan_log(log)

    core = [f"ERROR 行 {errs} 条"] + [f"{k}: {len(v)} 处" for k, v in hits.items()]

    if timed_out:
        write_manifest(workdir, mac, "TIMEOUT", None, log, core, t0, exe, token, cmd)
        print("\n结论: 超时。增大 --timeout 或减小网格/时长后重跑，不要手改 manifest。")
        return 1
    if rc != 0 or errs:
        write_manifest(workdir, mac, "FAILED", rc, log, core, t0, exe, token, cmd)
        print("\n结论: 本次求解不能直接使用。先按 references/solution-control.md 排查，"
              "不要因为返回码 0 就认为成功。")
        return 1

    # 返回码 0 + 日志无 ERROR 仍不等于"算出了东西"：假求解器/许可失败/静默退出都会这样。
    # 必须看到日志存在且非空，以及至少一个本次新生成的结果文件（.rst/.db/.csv）。
    problems = []
    if not log.is_file() or log.stat().st_size == 0:
        problems.append(f"日志 {log.name} 不存在或为空（求解器可能没真正启动）")
    fresh = []
    for p_ in workdir.iterdir():
        if not p_.is_file() or p_.suffix.lower() not in (".rst", ".db", ".csv", ".out"):
            continue
        if p_.name == log.name:
            continue
        old_mt = before.get(p_.name)
        if old_mt is None or p_.stat().st_mtime > old_mt + 1e-6:
            fresh.append(p_.name)
    if not fresh:
        problems.append("没有任何新生成的结果文件（.rst/.db/out_*.csv 全是旧的或不存在）")
    stale = [n for n, mt in before.items()
             if n.startswith("out_") and n.endswith(".csv") and n not in fresh]
    if stale:
        problems.append(f"这些 CSV 本次没有更新，可能是上一轮的残留：{stale}")

    if problems:
        write_manifest(workdir, mac, "FAILED", rc, log, core + problems, t0, exe, token, cmd)
        print("\n结论: 进程正常退出，但没有可信的求解产物：")
        for x in problems:
            print(f"  - {x}")
        print("  判定为 FAILED。先确认 MAPDL 真的启动（看日志头）与 SAVE 语句是否执行。")
        return 1

    write_manifest(workdir, mac, "COMPLETED", rc, log,
                   ["日志无 ERROR、且本次确实生成了新产物；"
                    "但这只是 SOLVER 级完成，工程验收（质量/支反力/首帧）尚未做"
                    ] + core, t0, exe, token, cmd)
    print("\n结论: 求解器正常完成（COMPLETED = SOLVER 级，不等于工程验证通过）。")
    print("  下一步必须跑：python3 check_results.py <目录> 做质量/支反力/首帧对账。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
