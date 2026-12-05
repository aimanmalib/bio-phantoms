"""tools/history_scan.py on a throwaway repository with known history."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import history_scan as hs  # noqa: E402

ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})

LINT = '''forbidden_patterns = ["/srv/[a-z]"]
internal_words_file = "words.txt"
skip_prefixes = []
skip_files = ["words.txt", "lint.toml"]
'''
HISTORY = '''lint_config = "lint.toml"
forbidden_paths = ["NOTES.md", "PLAN-*"]
max_blob_bytes = 100000
'''


class HistoryScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write("words.txt", "# words\nsecretword\n")
        self.write("lint.toml", LINT)
        self.write("history.toml", HISTORY)
        self.write("README.md", "clean text\n")
        self.commit("Add files")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                              capture_output=True, env=ENV, text=True).stdout

    def write(self, name, text):
        (self.root / name).write_text(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD").strip()

    def scan(self, extra=""):
        self.write("history.toml", HISTORY + extra)
        cfg = hs.load_config(self.root, Path("history.toml"))
        return hs.scan(self.root, cfg)

    def test_clean_history(self):
        problems, stats = self.scan()
        self.assertEqual(problems, [])
        self.assertEqual(stats["commits"], 1)

    def test_word_removed_later_is_still_found(self):
        self.write("README.md", "has SecretWord inside\n")
        self.commit("Add text")
        self.write("README.md", "clean text\n")
        self.commit("Remove text")
        problems, _ = self.scan()
        self.assertEqual(len(problems), 1)
        self.assertIn("README.md@", problems[0])
        self.assertIn("SecretWord", problems[0])

    def test_pattern_and_deleted_path(self):
        self.write("PLAN-x.md", "see /srv/data\n")
        self.commit("Add plan")
        (self.root / "PLAN-x.md").unlink()
        self.commit("Remove plan")
        problems, _ = self.scan()
        self.assertTrue(any(p.startswith("path PLAN-x.md") for p in problems))
        self.assertTrue(any("'/srv/d'" in p for p in problems))

    def test_skipped_file_is_not_scanned(self):
        problems, _ = self.scan()
        self.assertFalse(any("words.txt" in p for p in problems))

    def test_message_and_allow_list(self):
        self.write("a.txt", "x\n")
        sha = self.commit("Fix the secretword gate")
        problems, _ = self.scan()
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(f"commit {sha[:10]}: message"))
        problems, _ = self.scan(f'\n[allowed_messages]\n"{sha}" = "test"\n')
        self.assertEqual(problems, [])

    def test_binary_blob_skipped(self):
        (self.root / "b.bin").write_bytes(b"secretword\0\1")
        self.commit("Add binary")
        problems, _ = self.scan()
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
