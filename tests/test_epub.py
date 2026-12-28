import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


class EpubTest(unittest.TestCase):
    def test_round_trip(self):
        script = Path(__file__).resolve().parents[1] / "skills/epub-novel-proofreader/scripts/epub_proofread.py"

        def run(*args, code=0):
            result = subprocess.run([sys.executable, script, *args], capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            src, output, work = (Path(tmp) / name for name in ("book.epub", "out.epub", "work"))
            with ZipFile(src, "w") as z:
                z.writestr("mimetype", "application/epub+zip")
                z.writestr("META-INF/container.xml",
                           '<container><rootfiles><rootfile full-path="content.opf"/></rootfiles></container>')
                z.writestr("content.opf", '<package><manifest><item id="c" href="c.xhtml" '
                           'media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c"/></spine></package>')
                z.writestr("c.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                           '<p>他以经来了，<em>轻轻</em>敲门。</p></body></html>')
            original = src.read_bytes()
            run("extract", src, "-w", work)
            run("apply", work, "--dry-run", code=2)
            edit = {"id": 0, "orig": "以经", "fixed": "已经", "reason": "错字"}
            edits = work / "edits/001_c.edits.json"
            edits.write_text(json.dumps({"edits": [edit, edit]}))
            run("apply", work, "-o", output, code=2)
            edits.write_text(json.dumps({"edits": [edit]}))
            run("apply", work, "--dry-run", "-o", output)
            self.assertFalse(output.exists())
            run("apply", work, "-o", output)
            with ZipFile(output) as z:
                self.assertIn("他已经来了，<em>轻轻</em>", z.read("c.xhtml").decode())
            self.assertEqual(src.read_bytes(), original)
            src.write_bytes(original + b"changed")
            run("apply", work, "--dry-run", code=1)
