"""Shared installer. Only managed paths are switched; never recurse into a link."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import difflib
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
BACKUPS = HOME / ".agent-config-backups"
WINDOWS = os.name == "nt"
TARGETS = {
    ".config/opencode/skills": ROOT / "skills",
    ".gemini/config/skills": ROOT / "skills",
    ".config/opencode/plugins": ROOT / "opencode/plugins",
    ".config/opencode/opencode.jsonc": ROOT / "opencode/opencode.jsonc",
    ".config/opencode/cli.json": ROOT / "opencode/cli.json",
    ".config/opencode/AGENTS.md": ROOT / "opencode/AGENTS.md",
}


def exists(path):
    return os.path.lexists(path)


@contextmanager
def exclusive_install():
    """An OS-owned lock is released even if the process is killed."""
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    with (BACKUPS / ".install.lock").open("a+b") as lock:
        try:
            if WINDOWS:
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("无法取得安装锁，请确认没有其他安装或恢复任务") from exc
        yield


def linked(path):
    return path.is_symlink() or (WINDOWS and exists(path) and
        bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def identity(path):
    if not exists(path):
        return None
    if linked(path):
        return "link:" + os.readlink(path)
    if path.is_file():
        return "file:" + hashlib.sha256(path.read_bytes()).hexdigest()
    return "directory"


def same_link(dest, src):
    try:
        return linked(dest) and dest.resolve() == src.resolve()
    except (OSError, RuntimeError):
        return False


def move(src, dst):
    """Rename on the same volume. Windows watchers may lock a parent directory."""
    if exists(dst):
        raise FileExistsError(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        src.rename(dst)
        return
    except PermissionError:
        if not WINDOWS or linked(src) or not src.is_dir():
            raise
    children = list(src.iterdir())
    if not children:
        raise PermissionError(src)
    dst.mkdir()
    moved = []
    try:
        for child in children:
            move(child, dst / child.name)
            moved.append(child)
        src.rmdir()
    except BaseException:
        for child in reversed(moved):
            move(dst / child.name, child)
        dst.rmdir()
        raise


def prepare(src, stage):
    stage.parent.mkdir(parents=True, exist_ok=True)
    if WINDOWS and src.is_dir():
        # Pass paths as data even when they contain shell metacharacters.
        subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command",
                        "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                        "-Path $env:AC_STAGE -Target $env:AC_SOURCE | Out-Null"],
                       env={**os.environ, "AC_STAGE": str(stage), "AC_SOURCE": str(src)}, check=True)
    else:
        try:
            stage.symlink_to(src, target_is_directory=src.is_dir())
        except OSError:
            if not WINDOWS or not src.is_file():
                raise
            print(f"文件链接不可用，使用副本，更新后请重跑安装：{src.name}")
            shutil.copyfile(src, stage)


def write_record(folder, entries, status):
    tmp = folder / "record.tmp"
    tmp.write_text(json.dumps({"status": status, "entries": entries}, indent=2), encoding="utf8")
    tmp.replace(folder / "record.json")


def switch(folder, entries, restoring=False):
    """Keep both sides until the whole batch succeeds; undo renames in reverse."""
    moves = []

    def rename(src, dest):
        move(src, dest)
        moves.append((dest, src))

    try:
        for rel, item in entries.items():
            dest = HOME / rel
            if restoring:
                rename(dest, folder / "removed" / rel)
                if item["backup"]:
                    rename(folder / rel, dest)
            else:
                if item["backup"]:
                    rename(dest, folder / rel)
                rename(folder / "stage" / rel, dest)
                if identity(dest) != item["installed"]:
                    raise RuntimeError(f"安装验证失败：{dest}")
        write_record(folder, entries, "restored" if restoring else "installed")
    except BaseException:
        failures = []
        for src, dest in reversed(moves):
            try:
                move(src, dest)
            except Exception as exc:
                failures.append(str(exc))
        if failures:
            write_record(folder, entries, "incomplete")
            raise RuntimeError(f"回滚未完成，请检查 {folder}：{failures}")
        if not restoring:
            write_record(folder, entries, "rolled-back")
        raise


def latest():
    records = sorted(BACKUPS.glob("*/record.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in records:
        data = json.loads(path.read_text(encoding="utf8"))
        if data["status"] in ("incomplete", "prepared"):
            raise RuntimeError(f"存在未完成的安装，请先检查 {path}")
        if data["status"] == "installed":
            return path.parent, data["entries"]
    raise RuntimeError("没有可恢复的新格式备份")


def restore(preview=False):
    folder, entries = latest()
    for rel, item in entries.items():
        if rel not in TARGETS or not item["installed"] or identity(HOME / rel) != item["installed"]:
            raise RuntimeError(f"目标已改变，停止恢复：{rel}")
        if item["backup"] and not exists(folder / rel):
            raise RuntimeError(f"缺少备份：{folder / rel}")
        if preview:
            print("恢复原目标：" if item["backup"] else "解除安装：", HOME / rel)
    if preview:
        return
    switch(folder, entries, restoring=True)
    print(f"已恢复安装前状态：{folder}")


def find_bun():
    bun = shutil.which("bun")
    if not bun and WINDOWS:
        for rel in (".bun/bin/bun.exe", ".cherrystudio/bin/bun.exe"):
            if (HOME / rel).is_file():
                return str(HOME / rel)
    return bun


def agy_targets():
    path = ROOT / "agy/plugins.txt"
    if WINDOWS or not path.is_file():
        return []
    names = []
    for line in path.read_text(encoding="utf8").splitlines():
        name = line.partition("#")[0].strip()
        if not name:
            continue
        if not re.fullmatch(r"[\w][\w.-]*(?:@[\w][\w.-]*)?", name, re.ASCII):
            raise ValueError(f"无效的 agy 插件名：{name}")
        names.append(name)
    return names


def dependencies(bun, targets, packages):
    for package in packages:
        subprocess.run([bun, "install"], cwd=package.parent, check=True)
    if targets and shutil.which("agy"):
        data = json.loads(subprocess.check_output(["agy", "plugin", "list", "--json"]))
        installed = set()
        for item in data if isinstance(data, list) else data["plugins"]:
            name = item if isinstance(item, str) else item.get("name") or item.get("id")
            if not name:
                raise ValueError("无法识别 agy 插件列表")
            installed.add(name.split("@")[0])
        for target in targets:
            name = target.split("@")[0]
            if name not in installed:
                subprocess.run(["agy", "plugin", "install", target], check=True)
                installed.add(name)


def profiles():
    return json.loads((ROOT / "manifests/profiles.json").read_text(encoding="utf8"))


def current_profile():
    dest = HOME / ".config/opencode/skills"
    if linked(dest):
        try:
            parts = dest.resolve().relative_to((HOME / ".agent-config/views").resolve()).parts
        except (ValueError, OSError, RuntimeError):
            return "full"
        if len(parts) == 3 and parts[0] in profiles():
            return parts[0]
    return "full"


class Plan:
    """A partial profile uses a separate directory so switching never edits the previous one."""

    def __init__(self, profile):
        self.name = profile
        self.targets = TARGETS.copy()
        self.view = None
        catalog = json.loads((ROOT / "manifests/catalog.json").read_text(encoding="utf8"))
        config = json.loads((ROOT / "opencode/opencode.jsonc").read_text(encoding="utf8"))
        json.loads((ROOT / "opencode/cli.json").read_text(encoding="utf8"))
        servers = config["mcp"]["servers"]
        if profile == "full":
            self.skills = list(catalog["skills"])
            self.plugins = list(catalog["plugins"])
            self.servers = list(servers)
        else:
            selected = profiles()[profile]
            self.skills, self.plugins, self.servers = (selected[k] for k in ("skills", "plugins", "mcp"))
            config["mcp"]["servers"] = {key: servers[key] for key in self.servers}
            self.content = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
            key = json.dumps([str(ROOT), selected], sort_keys=True).encode() + self.content
            self.view = HOME / ".agent-config/views" / profile / hashlib.sha256(key).hexdigest()[:16]
            for rel in self.targets:
                if Path(rel).name in ("skills", "plugins", "opencode.jsonc"):
                    self.targets[rel] = self.view / Path(rel).name

        self.links = {}
        for kind, names, base in (("skills", self.skills, ROOT / "skills"),
                                  ("plugins", self.plugins, ROOT / "opencode/plugins")):
            for name in names:
                if not re.fullmatch(r"[a-z0-9-]+", name) or name not in catalog[kind]:
                    raise ValueError(f"未知的 {kind}：{name}")
                entry = "SKILL.md" if kind == "skills" else catalog[kind][name]["entry"]
                if not (base / name / entry).is_file():
                    raise FileNotFoundError(base / name / entry)
                self.links[Path(kind) / name] = base / name
        self.packages = sorted(p for p in (ROOT / "opencode/plugins").glob("*/package.json")
                               if p.parent.name != "node_modules" and
                               (profile == "full" or p.parent.name in self.plugins))

    def verify_view(self):
        if not self.view:
            return
        view = self.view
        for kind, names in (("skills", self.skills), ("plugins", self.plugins)):
            directory = view / kind
            if linked(directory) or {p.name for p in directory.iterdir()} != set(names):
                raise RuntimeError(f"方案目录已被更改：{directory}")
        for rel, src in self.links.items():
            if not same_link(view / rel, src):
                raise RuntimeError(f"方案链接已被更改：{view / rel}")
        config = view / "opencode.jsonc"
        if linked(config) or config.read_bytes() != self.content:
            raise RuntimeError(f"方案配置已被更改：{config}")

    def materialize(self):
        if not self.view:
            return
        if not exists(self.view):
            self.view.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.view.parent) as tmp:
                stage = Path(tmp) / "view"
                for kind in ("skills", "plugins"):
                    (stage / kind).mkdir(parents=True)
                for rel, src in self.links.items():
                    prepare(src, stage / rel)
                (stage / "opencode.jsonc").write_bytes(self.content)
                stage.rename(self.view)
        self.verify_view()

    def describe(self):
        print(f"方案：{self.name}")
        for label, values in (("Skills", self.skills), ("Plugins", self.plugins), ("MCP", self.servers)):
            print(f"{label}: {', '.join(values) or '—'}")


def browse_status(binary):
    """Only report connection state; status output can include private tab URLs."""
    try:
        result = subprocess.run([binary, "status", "--json"], capture_output=True,
                                timeout=8, check=True)
        status = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False, "Browse 状态不可用，请在本机检查 browse status"
    extension = status.get("extension") if isinstance(status, dict) else None
    if not isinstance(extension, dict) or not extension.get("browserConnected"):
        return False, "Browse 浏览器未连接，请打开浏览器并检查扩展配对"
    if extension.get("protocolCompatible") is False:
        return False, "Browse 与扩展协议不兼容，请更新版本"
    return True, "Browse 浏览器已连接"


def diagnose(profile="full"):
    plan = Plan(profile)
    plan.describe()
    errors = 0

    def report(ok, label, required=False):
        nonlocal errors
        if not ok and required:
            errors += 1
        print(f"[{'OK' if ok else 'FAIL' if required else 'WARN'}] {label}")

    report(sys.version_info >= (3, 10), "Python " + sys.version.split()[0], True)
    if plan.packages:
        report(find_bun(), "Bun", True)
    commands = ["git", "opencode", "agy"]
    if "browse" in plan.servers:
        browse = shutil.which("browse")
        if browse:
            report(*browse_status(browse))
        else:
            report(False, "缺少 Browse CLI，安装说明见 README.md")
    if "playwright" in plan.servers:
        commands.append("npx")
    if "blender" in plan.servers:
        commands.append("uvx")
    if "quota-sidebar" in plan.plugins:
        commands.extend(["codex", "jq"])
    if "lceda-pro" in plan.skills:
        commands.append("lceda-pro")
    override = {"codex": "CODEX_BIN", "agy": "AGY_BIN", "lceda-pro": "LCEDA_PRO_BIN"}
    for command in commands:
        bin_name = (os.getenv(override[command]) if command in override else None) or command
        report(shutil.which(bin_name), command, command == "opencode")
    node = shutil.which("node")
    version = "未安装"
    if node and "playwright" in plan.servers:
        try:
            version = subprocess.check_output([node, "--version"], text=True, timeout=5).strip()
        except (OSError, subprocess.SubprocessError):
            version = "无法检测"
    major = re.match(r"v(\d+)", version)
    if "playwright" in plan.servers:
        report(major and int(major[1]) >= 20, f"Node.js 20+ ({version})")
    report(importlib.util.find_spec("bs4"), "BeautifulSoup4")
    for rel, src in plan.targets.items():
        dest = HOME / rel
        copied = WINDOWS and src.is_file() and identity(dest) == identity(src)
        report(src.exists() and (same_link(dest, src) or copied),
               f"{dest}" + ("（副本）" if copied else ""), True)
    if plan.view and plan.view.exists():
        plan.verify_view()
    if errors:
        sys.exit(1)


def install(preview=False, profile="full"):
    plan = Plan(profile)
    plan.describe()
    if plan.view and exists(plan.view):
        plan.verify_view()
    for rel, src in plan.targets.items():
        if src.parent != plan.view and not src.exists():
            raise FileNotFoundError(src)
        parent = (HOME / rel).parent
        while not parent.exists() and parent != parent.parent:
            if exists(parent):
                raise RuntimeError(f"父目录链接失效：{parent}")
            parent = parent.parent
        if not parent.is_dir():
            raise NotADirectoryError(parent)
    pending = {rel: src for rel, src in plan.targets.items() if not same_link(HOME / rel, src)}
    targets = agy_targets() if profile == "full" else []
    if preview:
        for package in plan.packages:
            print(f"依赖：bun install ({package.parent.name})")
        for target in targets:
            print(f"agy 可用时检查并补装：{target}")
        for rel, src in plan.targets.items():
            dest = HOME / rel
            action = "保留" if rel not in pending else "备份后替换" if exists(dest) else "新增"
            print(f"[{action}] {dest} -> {src}")
            if src.name == "AGENTS.md" and rel in pending and dest.is_file():
                for line in difflib.unified_diff(
                        dest.read_text(encoding="utf8", errors="replace").splitlines(),
                        src.read_text(encoding="utf8").splitlines(),
                        fromfile=str(dest), tofile=str(src), lineterm=""):
                    print(line)
        return
    bun = find_bun()
    if plan.packages and not bun:
        raise RuntimeError("请先安装 Bun")
    dependencies(bun, targets, plan.packages)
    plan.materialize()
    if not pending:
        print("配置已就绪，无需变更")
        return
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=BACKUPS))
    entries = {}
    for rel, src in pending.items():
        stage = folder / "stage" / rel
        prepare(src, stage)
        dest = HOME / rel
        installed = identity(stage)
        if not linked(stage) and identity(dest) == installed:
            stage.unlink()
            continue
        entries[rel] = {"backup": exists(dest), "installed": installed}
    if not entries:
        shutil.rmtree(folder)
        return
    write_record(folder, entries, "prepared")
    print(f"备份及操作记录：{folder}")
    switch(folder, entries)
    for rel in entries:
        print(f"已安装：{HOME / rel}")


def main():
    if sys.version_info < (3, 10):
        sys.exit("需要 Python 3.10+")
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--profile", choices=["full", *profiles()])
    args = parser.parse_args()
    if args.check:
        if args.restore or args.dry_run:
            parser.error("--check 请独立使用")
        diagnose(args.profile or current_profile())
        return
    if args.restore and args.profile:
        parser.error("--restore 不接受 --profile")

    def run():
        if args.restore:
            restore(args.dry_run)
        else:
            install(args.dry_run, args.profile or current_profile())

    if args.dry_run:
        run()
    else:
        with exclusive_install():
            run()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"错误：{exc}")
