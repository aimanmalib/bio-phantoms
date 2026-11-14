"""upstream/: the patched copy of bio-sim and the M4 comparison rules."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "upstream"))
sys.path.insert(0, str(ROOT / "tools"))
import check_against_sweep as cas  # noqa: E402
import patched  # noqa: E402
import explain  # noqa: E402
import sweep  # noqa: E402

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
HEADER = "diff --git a/sw/tool.py b/sw/tool.py\n"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True,
                          capture_output=True, text=True).stdout.strip()


class PatchedCopy(unittest.TestCase):
    """apply() inside another git work tree (as build/ is inside this repository)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "-q", ".")
        up = self.root / "build/up"
        (up / "sw").mkdir(parents=True)
        (up / "sw/tool.py").write_text("A = 1\n")
        git(up, "init", "-q", ".")
        git(up, "add", "sw/tool.py")
        git(up, "commit", "-q", "-m", "pin")
        (self.root / "config").mkdir()
        (self.root / "config/upstream.toml").write_text(f'[bio_sim]\ncommit = "{git(up, "rev-parse", "HEAD")}"\n')
        (self.root / "patches").mkdir()
        # git format (`diff --git`): paths relative to the top of a work tree
        (self.root / "patches/0001.patch").write_text(
            HEADER + "--- a/sw/tool.py\n+++ b/sw/tool.py\n@@ -1 +1 @@\n-A = 1\n+A = 2\n")
        self.cfg = {"patches_dir": "patches", "upstream_dir": "build/up", "patched_dir": "build/out/up"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_patch_reaches_the_copy(self):
        dst = patched.apply(self.root, self.cfg)
        self.assertEqual((dst / "sw/tool.py").read_text(), "A = 2\n")
        self.assertEqual((self.root / "build/up/sw/tool.py").read_text(), "A = 1\n")

    def test_patch_that_does_not_apply_fails(self):
        (self.root / "patches/0001.patch").write_text(
            HEADER + "--- a/sw/tool.py\n+++ b/sw/tool.py\n@@ -1 +1 @@\n-A = 3\n+A = 2\n")
        with self.assertRaises(subprocess.CalledProcessError):
            patched.apply(self.root, self.cfg)

    def test_no_patches_fails(self):
        (self.root / "patches/0001.patch").unlink()
        with self.assertRaises(RuntimeError):
            patched.apply(self.root, self.cfg)


class Kinds(unittest.TestCase):
    def test_refused_word_is_rejected(self):
        class Refuses:
            @staticmethod
            def scan_linked_code(image, end):
                raise ValueError("Unsupported")
        self.assertEqual(patched.kinds(Refuses, 0x1F), ["rejected"])

    def test_word_alone(self):
        seen = []

        class Records:
            @staticmethod
            def scan_linked_code(image, end):
                seen.append((image, end))
                return [(0, 0, "b"), (0, 0, "a"), (0, 0, "a")]
        self.assertEqual(patched.kinds(Records, 0x0452), ["a", "b"])
        self.assertEqual(patched.kinds(Records, 0x000A05B7), ["a", "b"])
        self.assertEqual(seen, [(b"\x52\x04", 2), (b"\xb7\x05\x0a\x00", 4)])


class Rules(unittest.TestCase):
    def setUp(self):
        self.cfg, self.ecfg = sweep.load_cfg(), explain.load_ecfg()
        self.hit = set(patched.load_cfg()["hit_parts"])

    def test_hit(self):
        self.assertEqual(cas.is_hit([["ok", False], ["phantom_event", False]], self.hit), (True, False))
        self.assertEqual(cas.is_hit([["trap", False], ["phantom_fifo+trap_masked", False]], self.hit),
                         (True, False))
        self.assertEqual(cas.is_hit([["ok", False], ["wander", False], ["trap", False]], self.hit),
                         (False, False))

    def test_hit_only_at_jump_target(self):
        self.assertEqual(cas.is_hit([["phantom_event", True], ["ok", False]], self.hit), (False, True))
        self.assertEqual(cas.is_hit([["phantom_event", True], ["phantom_event", False]], self.hit),
                         (True, False))

    def test_away(self):
        at_w, elsewhere = {"pc": str(sweep.w_pc(self.cfg))}, {"pc": "26"}
        jalr = 0x01A002E7                                  # jalr x5, 416(x0)
        self.assertTrue(cas.away(jalr, "phantom_event", elsewhere, self.cfg, self.ecfg))
        self.assertTrue(cas.away(jalr, "phantom_quantum(late 738)", at_w, self.cfg, self.ecfg))
        self.assertFalse(cas.away(jalr, "phantom_event", at_w, self.cfg, self.ecfg))
        self.assertFalse(cas.away(0x000A05B7, "phantom_quantum(late 738)", elsewhere, self.cfg, self.ecfg))


class Summary(unittest.TestCase):
    def test_committed_summary_shape(self):
        data = json.loads((ROOT / patched.load_cfg()["result"]).read_text())
        self.assertEqual(data["false_negatives"], [])
        self.assertEqual(data["false_positive_words"], sum(g["words"] for g in data["false_positives"]))
        self.assertLessEqual(data["hit_words"], data["words"])
        names = sorted(p.name for p in (ROOT / "upstream/patches").glob("*.patch"))
        self.assertEqual([Path(p["file"]).name for p in data["patches"]], names)


if __name__ == "__main__":
    unittest.main()
