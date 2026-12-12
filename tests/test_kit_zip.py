"""tools/kit_zip.py: both zips come from a commit (not the working folder),
the English zip has no Malay file, the Malay zip adds silicon/ms/ at the top
level, a private word stops the build, and the Windows launchers open the
newest results file with a quoted `for /f` command."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import kit_zip  # noqa: E402
import lint_docs  # noqa: E402

CFG = tomllib.loads((REPO / "config" / "kit.toml").read_text())
RULES = lint_docs.text_rules(lint_docs.load_config(REPO, Path("config/lint.toml")))
# A git hook may export these and point git at the real repository.
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=kit", "-c", "user.email=kit@example.invalid",
                    "-c", "commit.gpgsign=false", *args], cwd=cwd, check=True,
                   capture_output=True, env=CLEAN_ENV)


class KitZip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.out = Path(self.tmp.name) / "out"
        shutil.copytree(REPO / "silicon", self.repo / "silicon",
                        ignore=shutil.ignore_patterns("results", "__pycache__", "target"))
        git(self.repo, "init", "-q")
        git(self.repo, "add", "silicon")
        git(self.repo, "commit", "-q", "-m", "kit")
        self.orig_env = dict(os.environ)
        for k in [k for k in os.environ if k.startswith("GIT_")]:
            del os.environ[k]

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)
        self.tmp.cleanup()

    def build(self, image_dir=None):
        paths = kit_zip.build(self.repo, "HEAD", self.out, CFG, RULES, image_dir)
        names = {}
        for lang, p in paths.items():
            with zipfile.ZipFile(p) as z:
                names[lang] = set(z.namelist())
        return paths, names

    def test_contents(self):
        _, names = self.build()
        root = CFG["root"]
        bins = {f"{root}/bins/{p.name}" for p in (REPO / "silicon" / "bins").glob("*.bin")}
        self.assertTrue(bins)
        self.assertLessEqual(bins, names["en"])
        for f in ("README_BOARD.txt", "replay.py", "board_console.py", "expected.json", "result.schema.json", "run.bat", "run.sh"):
            self.assertIn(f"{root}/{f}", names["en"])
        ms = {f"{root}/{p.name}" for p in (REPO / "silicon" / CFG["ms_dir"]).iterdir()}
        self.assertEqual(ms, {f"{root}/JALANKAN.bat", f"{root}/BACA-DULU.txt", f"{root}/RAKAM-VIDEO.txt",
                              f"{root}/PASANG-PAPAN-UJIAN.txt"})
        for f in ("xous/FLASH.md", "xous/capture.py"):
            self.assertIn(f"{root}/{f}", names["en"])
        self.assertFalse(any(f"/{CFG['image_dir']}/" in n for n in names["ms"]), "no image unless asked")
        self.assertFalse(ms & names["en"], "no Malay file in the English zip")
        self.assertEqual(names["ms"], names["en"] | ms)
        self.assertFalse(any("/ms/" in n or "gen.py" in n for n in names["ms"]))

    def test_same_ref_same_bytes_and_working_folder_ignored(self):
        paths, _ = self.build()
        first = {k: p.read_bytes() for k, p in paths.items()}
        (self.repo / "silicon" / "untracked.txt").write_text("not committed\n")
        (self.repo / "silicon" / "README_BOARD.txt").write_text("changed, not committed\n")
        paths, names = self.build()
        self.assertEqual({k: p.read_bytes() for k, p in paths.items()}, first)
        self.assertNotIn(f"{CFG['root']}/untracked.txt", names["en"])

    def test_private_word_stops_the_build(self):
        word = lint_docs.load_config(REPO, Path("config/lint.toml"))["internal_words"][0]
        (self.repo / "silicon" / "ms" / "BACA-DULU.txt").write_text(f"kirim kepada {word}\n")
        git(self.repo, "commit", "-q", "-am", "word")
        with self.assertRaises(SystemExit) as cm:
            self.build()
        self.assertIn("BACA-DULU.txt:1", str(cm.exception))
        self.assertFalse((self.out / CFG["en_zip"]).exists())

    def image_dir(self, files):
        d = Path(self.tmp.name) / "img"
        d.mkdir()
        sums = []
        for name, data in files.items():
            (d / name).write_bytes(data)
            sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
        (d / "SHA256SUMS").write_text("\n".join(sums) + "\n")
        return d

    def test_image_files_go_in_both_zips_with_their_sums(self):
        d = self.image_dir({"xous.uf2": b"image", "apps.uf2": b"app"})
        _, names = self.build(d)
        prefix = f"{CFG['root']}/{CFG['image_dir']}"
        for lang in ("en", "ms"):
            for f in ("xous.uf2", "apps.uf2", "SHA256SUMS"):
                self.assertIn(f"{prefix}/{f}", names[lang])

    def test_image_that_does_not_match_its_sum_stops_the_build(self):
        d = self.image_dir({"xous.uf2": b"image"})
        (d / "xous.uf2").write_bytes(b"changed after the sums were written")
        with self.assertRaises(SystemExit) as cm:
            self.build(d)
        self.assertIn("does not match", str(cm.exception))
        self.assertFalse((self.out / CFG["en_zip"]).exists())

    def test_windows_launchers_quote_the_dir_command(self):
        # Without the quotes `for /f` reads a file named "dir" and opens nothing.
        for bat in (REPO / "silicon" / "run.bat", REPO / "silicon" / "ms" / "JALANKAN.bat"):
            text = bat.read_text()
            self.assertIn("in ('dir /b /o-d results\\*.txt 2^>nul') do", text, bat.name)


if __name__ == "__main__":
    unittest.main()
