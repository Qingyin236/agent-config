"""Review and import an extracted upstream Skill. Never execute the candidate."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def inventory(directory):
    result = {}

    def visit(path):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"不接受链接：{path}")
        if path != directory and path.name.lower() in {".git", ".env", "node_modules", "__pycache__"}:
            raise ValueError(f"请使用干净的发布目录：{path}")
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                visit(child)
        elif stat.S_ISREG(info.st_mode):
            result[path.relative_to(directory).as_posix()] = [
                hashlib.sha256(path.read_bytes()).hexdigest(), bool(info.st_mode & 0o111)]
        else:
            raise ValueError(f"不支持的文件：{path}")

    visit(directory)
    return result


def digest(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def update(root, name, candidate, version, approved=None):
    catalog = root / "manifests/catalog.json"
    data = json.loads(catalog.read_text(encoding="utf8"))
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise ValueError("无效的 Skill 名称")
    info = data["skills"].get(name)
    if not info or not info["source"].startswith("https://"):
        raise ValueError("只允许更新清单中已登记的第三方 Skill")
    dest = root / "skills" / name
    if dest.resolve() in candidate.resolve().parents or candidate.resolve() in dest.resolve().parents:
        raise ValueError("候选目录与目标不能互相包含")
    old, new = inventory(dest), inventory(candidate)
    text = (candidate / "SKILL.md").read_text(encoding="utf8")
    header = re.match(r"---\n(.*?)\n---(?:\n|$)", text, re.S)
    if not header or not re.search(rf"(?m)^name: {re.escape(name)}$", header[1]) or not re.search(
            r"(?m)^description: .+", header[1]):
        raise ValueError("候选 Skill 元数据不匹配")
    declared = re.search(r"(?m)^version: (.+)$", header[1])
    if not version.strip() or (declared and declared[1].strip("\"' ") != version):
        raise ValueError("候选版本不匹配")
    if "LICENSE" in old and "LICENSE" not in new:
        raise ValueError("候选目录缺少原有 LICENSE")
    checksum = digest(new)
    print(f"{name} {info['version']} -> {version} ({info['source']})")
    for path in sorted(old.keys() | new.keys()):
        if old.get(path) != new.get(path):
            print("+" if path not in old else "-" if path not in new else "M", path)
    print("SHA-256:", checksum)
    if not approved:
        return
    if approved != checksum:
        raise ValueError("候选内容已改变，请重新预览")
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--ignored", "--",
                                     str(dest), str(catalog)], cwd=root)
    if dirty:
        raise RuntimeError("目标目录或来源清单有未提交或被忽略的文件，请先核对")
    info.update(version=version, importedTreeSHA256=checksum)
    # Same filesystem for renames. Preserve the recovery directory if rollback fails.
    work = Path(tempfile.mkdtemp(prefix=".skill-update-", dir=root))
    stage, backup = work / "new", work / "old"
    try:
        shutil.copytree(candidate, stage, symlinks=True)
        if inventory(stage) != new or inventory(dest) != old:
            raise RuntimeError("复制过程中内容发生变化")
        record = work / "catalog.json"
        record.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        dest.rename(backup)
        try:
            stage.rename(dest)
            record.replace(catalog)
        except BaseException:
            if dest.exists():
                dest.rename(stage)
            backup.rename(dest)
            raise
        shutil.rmtree(backup)
    finally:
        if not backup.exists():
            shutil.rmtree(work)
        else:
            print(f"请检查恢复目录：{work}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?")
    parser.add_argument("--from-dir", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--apply", metavar="SHA256")
    args = parser.parse_args()
    if not any(vars(args).values()):
        data = json.loads((ROOT / "manifests/catalog.json").read_text(encoding="utf8"))
        for name, info in data["skills"].items():
            if info["source"].startswith("https://"):
                print(name, info["version"], info["source"])
        return
    if not all((args.name, args.from_dir, args.version)):
        parser.error("请提供 name、--from-dir 和 --version")
    update(ROOT, args.name, args.from_dir, args.version, args.apply)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"错误：{exc}")
