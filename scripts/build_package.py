#!/usr/bin/env python3
"""build_package.py —— 把技能打成可分发、可校验的包。

做三件事：
  1. 打包：`dist/<name>-<version>.zip`，zip 根下就是技能目录（Agent Skills 要求）
  2. 出清单：`dist/manifest.json`，逐文件 sha256 + 包本身 sha256，用于安装后校验
  3. 可校验：`--verify <已安装目录>` 逐文件比对，报缺失/多余/被改

排除项：`.git`、`__pycache__`、`*.pyc`、`dist/`、`_regress/`、`references/*.pdf`（版权归 Ansys，且体积大）。
打包是确定性的：文件按路径排序、时间戳固定，同内容两次打包 sha256 相同。

用法:
    python3 scripts/build_package.py                 # 打包 + 出清单
    python3 scripts/build_package.py --outdir /tmp/p # 指定输出目录
    python3 scripts/build_package.py --verify ~/.claude/skills/ansys-apdl-modeling
退出码: 打包失败或校验不通过为 1。
"""
import argparse
import hashlib
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "__pycache__", "dist", "_regress", ".pytest_cache", ".mypy_cache"}
EXCLUDE_NAMES = {".DS_Store", "Thumbs.db"}
EXCLUDE_PATTERNS = [(re.compile(r"^references/.*\.pdf$"), "版权归 Ansys，且体积大")]
EXEC_KEEP = (0o755,)


def read_meta():
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8-sig")
    head = text.split("---")[1]
    name = re.search(r"^name:\s*(.+)$", head, re.M).group(1).strip()
    version = re.search(r"^\s*version:\s*(.+)$", head, re.M)
    desc = re.search(r"^description:\s*(.+)$", head, re.M).group(1).strip()
    return name, (version.group(1).strip() if version else "0.0.0"), desc


def collect():
    """返回 (收入的文件列表, 被排除的列表)。路径均相对技能根，Posix 风格。"""
    keep, dropped = [], []
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if any(part in EXCLUDE_DIRS for part in p.relative_to(ROOT).parts):
            continue
        if p.is_dir():
            continue
        if p.name in EXCLUDE_NAMES or p.suffix == ".pyc":
            dropped.append({"path": rel, "reason": "临时/系统文件"})
            continue
        hit = next((why for pat, why in EXCLUDE_PATTERNS if pat.match(rel)), None)
        if hit:
            dropped.append({"path": rel, "reason": hit})
            continue
        keep.append(p)
    return keep, dropped


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(outdir: Path):
    name, version, desc = read_meta()
    files, dropped = collect()
    if not any(f.name == "SKILL.md" and f.parent == ROOT for f in files):
        print("ERROR: 技能根下没有 SKILL.md")
        return 1

    outdir.mkdir(parents=True, exist_ok=True)
    zip_path = outdir / f"{name}-{version}.zip"

    entries = []
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            rel = f.relative_to(ROOT).as_posix()
            data = f.read_bytes()
            zi = zipfile.ZipInfo(f"{name}/{rel}", date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if (f.stat().st_mode & 0o777) in EXEC_KEEP else 0o644
            zi.external_attr = (0o100000 | mode) << 16
            z.writestr(zi, data)
            entries.append({"path": rel, "bytes": len(data), "sha256": sha256_bytes(data)})

    pkg = zip_path.read_bytes()
    manifest = {
        "schema_version": 1,
        "name": name,
        "version": version,
        "description_chars": len(desc),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "builder": "scripts/build_package.py",
        "package": {"file": zip_path.name, "bytes": len(pkg), "sha256": sha256_bytes(pkg)},
        "file_count": len(entries),
        "total_bytes": sum(e["bytes"] for e in entries),
        "excluded": dropped,
        "files": entries,
    }
    (outdir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"包：{zip_path}  （{len(pkg)/1024:.1f} KB，{len(entries)} 个文件）")
    print(f"清单：{outdir/'manifest.json'}  （sha256 {manifest['package']['sha256'][:16]}…）")
    print(f"排除 {len(dropped)} 项：" + "、".join(d["path"] for d in dropped[:5])
          + ("…" if len(dropped) > 5 else ""))
    print(f"版本 {version}；解压后目录名必须是 {name}/，zip 根下不能再套一层。")
    return 0


def verify(target: Path):
    manifest_path = ROOT / "dist" / "manifest.json"
    if not manifest_path.is_file():
        print("ERROR: 先跑一次 build_package.py 生成 dist/manifest.json")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if not target.is_dir():
        print(f"ERROR: 目录不存在 {target}")
        return 1

    want = {e["path"]: e for e in manifest["files"]}
    have = {}
    for p in sorted(target.rglob("*")):
        if p.is_file() and not any(x in p.relative_to(target).parts for x in EXCLUDE_DIRS):
            rel = p.relative_to(target).as_posix()
            if rel == "run_manifest.json":
                continue
            have[rel] = p

    missing = [k for k in want if k not in have]
    changed = [k for k in want if k in have and sha256_bytes(have[k].read_bytes()) != want[k]["sha256"]]
    extra = [k for k in have if k not in want]

    print(f"校验 {target}")
    print(f"  清单版本 {manifest['name']} {manifest['version']}，{len(want)} 个文件")
    for label, items in (("缺失", missing), ("内容不同", changed), ("清单外多出", extra)):
        if items:
            print(f"  {label} {len(items)}：")
            for it in items[:10]:
                print(f"    - {it}")
            if len(items) > 10:
                print(f"    … 另有 {len(items)-10} 项")

    ok = not missing and not changed
    print("  结论：" + ("一致" if ok else "不一致（缺失或内容不同都算装错）")
          + ("" if ok or not extra else "；多出的文件不影响加载，但可能是自加内容"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="打包技能并出具可校验清单")
    ap.add_argument("--outdir", default=str(ROOT / "dist"))
    ap.add_argument("--verify", default=None, metavar="已安装目录")
    args = ap.parse_args(argv)
    if args.verify:
        return verify(Path(args.verify).expanduser().resolve())
    return build(Path(args.outdir).expanduser().resolve())


if __name__ == "__main__":
    sys.exit(main())
