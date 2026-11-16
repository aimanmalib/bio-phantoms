"""tools/upstream_head.py without network: parsing and the tree comparison."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import upstream_head as uh  # noqa: E402

RTL = ["rtl/picorv32.v", "rtl/bio_bdma.sv"]
A = "a" * 40
B = "b" * 40


class Parsing(unittest.TestCase):
    def test_ls_remote(self):
        self.assertEqual(uh.parse_ls_remote(f"{A}\tHEAD\n"), A)
        self.assertIsNone(uh.parse_ls_remote(""))

    def test_ls_tree_keeps_blobs(self):
        text = (f"100644 blob {A}\trtl/picorv32.v\n"
                f"160000 commit {B}\tsub\n"
                f"100644 blob {B}\tdocs/a b.md\n")
        self.assertEqual(uh.parse_ls_tree(text), {"rtl/picorv32.v": A, "docs/a b.md": B})

    def test_digest(self):
        dg = "sha256:" + "0" * 64
        self.assertEqual(uh.parse_digest(f"Name: x\nMediaType: y\nDigest:    {dg}\n"), dg)
        self.assertIsNone(uh.parse_digest("Name: x\n"))
        self.assertEqual(uh.pinned_digest(f"ghcr.io/o/i@{dg}"), dg)
        self.assertIsNone(uh.pinned_digest("ghcr.io/o/i:latest"))


class Trees(unittest.TestCase):
    def test_diff(self):
        old = {"a": A, "b": A, "c": A}
        new = {"a": A, "b": B, "d": B}
        self.assertEqual(uh.diff_trees(old, new),
                         {"changed": ["b"], "added": ["d"], "removed": ["c"]})

    def test_watched_paths(self):
        sparse = {"sparse": True, "errata_doc": "docs/e.md", "rtl_prefix": "rtl/m/"}
        self.assertEqual(uh.watched_paths(sparse, RTL),
                         ["docs/e.md", "rtl/m/rtl/picorv32.v", "rtl/m/rtl/bio_bdma.sv"])
        self.assertEqual(uh.watched_paths({"paths": ["libs/x"]}, RTL), ["libs/x"])
        # A full (non-sparse) source is compared as a whole tree.
        self.assertEqual(uh.watched_paths({"rtl_prefix": ""}, RTL), [])

    def test_head_ref(self):
        self.assertEqual(uh.head_ref({"branch": "dev"}), "refs/heads/dev")
        self.assertEqual(uh.head_ref({}), "HEAD")

    def test_git_env_drops_hook_variables(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": "/x", "GIT_INDEX_FILE": "/y", "KEEP": "1"}):
            env = uh.git_env()
        self.assertNotIn("GIT_DIR", env)
        self.assertNotIn("GIT_INDEX_FILE", env)
        self.assertEqual(env["KEEP"], "1")


class Check(unittest.TestCase):
    """check() with git and docker replaced by fixed answers."""

    CFG = {
        "rtl_sha256": dict.fromkeys(RTL, "0"),
        "sim": {"repo": "r1", "commit": A, "rtl_prefix": "",
                "image": "img@sha256:" + "1" * 64, "image_tag": "latest"},
        "lib": {"repo": "r2", "commit": A, "branch": "dev", "sparse": True, "rtl_prefix": "m/"},
    }

    def run_check(self, lib_files, tag_digest):
        def fake_tree(name, t, head, paths, dest):
            return uh.diff_trees({p: A for p in lib_files}, {p: B for p in lib_files})

        def fake_git(args, cwd=None):
            return f"{A if args[1] == 'r1' else B}\tref\n"

        with mock.patch.object(uh, "git", fake_git), \
             mock.patch.object(uh, "tree_diff", fake_tree), \
             mock.patch.object(uh, "image_digest", lambda ref: tag_digest):
            return uh.check(self.CFG, Path("unused"))

    def test_unchanged_rtl_and_image(self):
        rows, moved = self.run_check(["m/docs/x.md"], "sha256:" + "1" * 64)
        self.assertFalse(moved)
        self.assertEqual(rows[0]["head"], A)
        self.assertFalse(rows[1]["rtl_moved"])
        self.assertIn("unchanged", uh.report(rows))

    def test_rtl_moved(self):
        rows, moved = self.run_check(["m/rtl/bio_bdma.sv"], "sha256:" + "1" * 64)
        self.assertTrue(moved)
        self.assertTrue(rows[1]["rtl_moved"])

    def test_image_moved(self):
        rows, moved = self.run_check([], "sha256:" + "2" * 64)
        self.assertTrue(moved)
        self.assertIn("!= pinned", uh.report(rows))

    def test_unknown_image_digest_is_not_a_move(self):
        rows, moved = self.run_check([], None)
        self.assertFalse(moved)


if __name__ == "__main__":
    unittest.main()
