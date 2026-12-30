import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from scripts import install as app


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="agent test ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.config = self.home / ".config/opencode"
        self.config.mkdir(parents=True)
        self.backups = self.home / ".agent-config-backups"
        with_home = patch.multiple(app, HOME=self.home, BACKUPS=self.backups,
                                   find_bun=lambda: "bun", dependencies=lambda *_: None)
        with_home.start()
        self.addCleanup(with_home.stop)

    def test_preview_and_repeat(self):
        old = self.config / "AGENTS.md"
        old.write_text("original")
        app.install(preview=True)
        self.assertFalse(self.backups.exists())
        self.assertEqual(old.read_text(), "original")
        app.install()
        app.install()
        self.assertEqual(len(list(self.backups.glob("*/record.json"))), 1)
        self.assertEqual(old.read_bytes(), (app.ROOT / "opencode/AGENTS.md").read_bytes())
        app.restore(preview=True)
        self.assertTrue(app.linked(self.config / "skills"))
        app.restore()
        self.assertEqual(old.read_text(), "original")
        self.assertFalse(app.exists(self.config / "skills"))

    @unittest.skipIf(app.WINDOWS, "POSIX relative symlinks")
    def test_links_preserved_verbatim(self):
        (self.config / "skills").symlink_to("../missing")
        (self.config / "plugins").symlink_to(self.home)
        app.install()
        app.restore()
        self.assertEqual(os.readlink(self.config / "skills"), "../missing")
        self.assertEqual((self.config / "plugins").resolve(), self.home.resolve())

    def test_failure_rolls_back_all_changes(self):
        directory = self.config / "plugins"
        directory.mkdir()
        (directory / "marker").write_text("keep")
        orig = app.move

        def fail(src, dst):
            if "stage" in src.parts and dst.name == "AGENTS.md":
                raise PermissionError("injected")
            orig(src, dst)

        with patch.object(app, "move", fail), self.assertRaisesRegex(PermissionError, "injected"):
            app.install()
        self.assertEqual((directory / "marker").read_text(), "keep")
        for rel in app.TARGETS:
            if self.home / rel != directory:
                self.assertFalse(app.exists(self.home / rel))

    def test_restore_rejects_changed_file_before_switching(self):
        app.install()
        dest = self.config / "cli.json"
        dest.unlink()
        dest.write_text("mine")
        with self.assertRaises(RuntimeError):
            app.restore()
        self.assertEqual(dest.read_text(), "mine")
        self.assertTrue(app.linked(self.config / "skills"))

    def test_failed_restore_can_be_retried(self):
        old = self.config / "AGENTS.md"
        old.write_text("original")
        app.install()
        orig = app.move

        def fail(src, dst):
            if dst == old and "removed" not in src.parts:
                raise PermissionError("injected")
            orig(src, dst)

        with patch.object(app, "move", fail), self.assertRaisesRegex(PermissionError, "injected"):
            app.restore()
        self.assertTrue(app.linked(self.config / "skills"))
        app.restore()
        self.assertEqual(old.read_text(), "original")

    def test_install_lock(self):
        with app.exclusive_install():
            with self.assertRaises(RuntimeError), app.exclusive_install():
                self.fail("concurrent write")
        with app.exclusive_install():
            pass

    def test_parent_is_file(self):
        (self.home / ".gemini").touch()
        with self.assertRaises(NotADirectoryError):
            app.install()
        self.assertFalse(self.backups.exists())

    def test_switch_profiles_and_restore(self):
        app.install(preview=True, profile="minimal")
        self.assertFalse((self.home / ".agent-config").exists())
        app.install(profile="minimal")
        self.assertEqual(app.current_profile(), "minimal")
        self.assertEqual(list((self.config / "plugins").iterdir()), [])
        self.assertEqual(json.loads((self.config / "opencode.jsonc").read_bytes())["mcp"]["servers"], {})
        app.install(profile="development")
        app.install(profile="development")
        self.assertEqual(len(list(self.backups.glob("*/record.json"))), 2)
        self.assertTrue((self.home / ".gemini/config/skills/impeccable/SKILL.md").is_file())
        self.assertEqual(set(json.loads((self.config / "opencode.jsonc").read_bytes())["mcp"]["servers"]),
                         {"browse", "playwright"})
        app.install()
        self.assertEqual(app.current_profile(), "full")
        app.restore()
        self.assertEqual(app.current_profile(), "development")
        app.restore()
        self.assertEqual(app.current_profile(), "minimal")
        app.restore()
        self.assertFalse(app.exists(self.config / "skills"))

    def test_all_profiles_and_drift(self):
        for name in app.profiles():
            plan = app.Plan(name)
            self.assertEqual("browser-automation" in plan.skills, "browse" in plan.servers)
            plan.materialize()
            plan.verify_view()
        (app.Plan("hardware").view / "opencode.jsonc").write_text("manual")
        with self.assertRaises(RuntimeError):
            app.install(profile="hardware")
        self.assertFalse(self.backups.exists())

    def test_browse_diagnostics(self):
        with patch.object(app.subprocess, "run") as run:
            for extension, expected in [
                ({"browserConnected": True, "protocolCompatible": True}, True),
                ({"browserConnected": True, "protocolCompatible": False}, False),
                ({"browserConnected": False}, False),
                (None, False),
            ]:
                run.return_value.stdout = json.dumps({"extension": extension, "tabs": ["private-url"]})
                ok, message = app.browse_status("browse")
                self.assertEqual(ok, expected)
                self.assertNotIn("private-url", message)
            run.side_effect = FileNotFoundError()
            self.assertFalse(app.browse_status("browse")[0])

    def test_windows_file_copy(self):
        source = app.ROOT / "opencode/cli.json"
        dest = self.home / "stage"
        with patch.object(app, "WINDOWS", True), patch.object(Path, "symlink_to", side_effect=OSError):
            app.prepare(source, dest)
        self.assertFalse(dest.is_symlink())
        self.assertEqual(dest.read_bytes(), source.read_bytes())


class CatalogTest(unittest.TestCase):
    def test_catalog(self):
        root = app.ROOT
        catalog = json.loads((root / "manifests/catalog.json").read_text(encoding="utf8"))
        self.assertEqual(set(catalog["skills"]), {p.parent.name for p in (root / "skills").glob("*/SKILL.md")})
        for name, item in catalog["skills"].items():
            text = (root / "skills" / name / "SKILL.md").read_text(encoding="utf8")
            header = text.split("---", 2)[1]
            self.assertRegex(header, rf"(?m)^name: {re.escape(name)}$")
            self.assertRegex(header, r"(?m)^description: .+")
            self.assertTrue(item["source"] and item["requires"])
        plugins = root / "opencode/plugins"
        self.assertEqual(set(catalog["plugins"]), {p.name for p in plugins.iterdir()
                         if p.is_dir() and p.name != "node_modules" and not p.name.startswith(".")})
        for name, info in catalog["plugins"].items():
            self.assertTrue((plugins / name / info["entry"]).is_file())
        for config in ("opencode.jsonc", "cli.json"):
            self.assertIn("$schema", json.loads((root / "opencode" / config).read_text(encoding="utf8")))
