import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.update_skills import digest, inventory, update


class UpdateTest(unittest.TestCase):
    def test_verified_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            incoming = Path(tmp) / "candidate"
            dest = root / "skills/demo"
            catalog = root / "manifests/catalog.json"
            for directory in (incoming, dest, catalog.parent):
                directory.mkdir(parents=True)
            catalog.write_text(json.dumps({"skills": {
                "demo": {"source": "https://example.org/demo", "version": "1"},
                "mine": {"source": "local"}}}))
            (dest / "SKILL.md").write_text("original")
            (incoming / "SKILL.md").write_text("---\nname: demo\ndescription: test\n---\nnew")
            for args in (["init", "-q"], ["add", "."],
                         ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture"]):
                subprocess.run(["git", *args], cwd=root, check=True)
            with self.assertRaises(ValueError):
                update(root, "mine", incoming, "2")
            update(root, "demo", incoming, "2")
            self.assertEqual((dest / "SKILL.md").read_text(), "original")
            checksum = digest(inventory(incoming))
            (incoming / "extra").touch()
            with self.assertRaises(ValueError):
                update(root, "demo", incoming, "2", checksum)
            checksum = digest(inventory(incoming))
            update(root, "demo", incoming, "2", checksum)
            self.assertTrue((dest / "extra").is_file())
            self.assertEqual(json.loads(catalog.read_text())["skills"]["demo"]["version"], "2")
            with self.assertRaises(RuntimeError):
                update(root, "demo", incoming, "2", checksum)
