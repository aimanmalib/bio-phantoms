"""Tests of tools/sweep_retain.py and of the retention call in tools/sweep.py build()."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import sweep  # noqa: E402
import sweep_retain  # noqa: E402

# Files that live next to the builds in work_dir and must never be touched.
OTHER_FILES = ["b-m1q255.csv", "a-m0q255.old.csv", "b-m0q255.polluted.csv", "log-b.txt", "pid-1234"]


def make_work(root: Path, names_oldest_first: list[str]) -> Path:
    """A work_dir with one build directory per name, mtimes one hour apart (explicit, not the clock)."""
    work = root / "sweep"
    work.mkdir()
    for i, name in enumerate(names_oldest_first):
        d = work / name
        d.mkdir()
        (d / "sweep_sim").write_bytes(b"x" * 10)
        t = 1_700_000_000 + 3600 * i
        os.utime(d, (t, t))
    for f in OTHER_FILES:
        (work / f).write_text("data\n")
    return work


def names(paths) -> set[str]:
    return {p.name for p in paths}


class PruneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def left(self, work: Path) -> set[str]:
        return {p.name for p in work.iterdir()}

    def test_current_is_kept_even_when_oldest(self):
        work = make_work(self.root, ["obj-a", "obj-b", "obj-c", "obj-d"])
        removed = sweep_retain.prune_builds(work, work / "obj-a", 2)
        self.assertEqual(names(removed), {"obj-b", "obj-c"})
        self.assertEqual(self.left(work), {"obj-a", "obj-d", *OTHER_FILES})

    def test_keep_one_leaves_only_current(self):
        work = make_work(self.root, ["obj-a", "obj-b", "obj-c"])
        sweep_retain.prune_builds(work, work / "obj-a", 1)
        self.assertEqual(self.left(work), {"obj-a", *OTHER_FILES})

    def test_newest_are_kept(self):
        work = make_work(self.root, ["obj-a", "obj-b", "obj-c", "obj-d"])
        removed = sweep_retain.prune_builds(work, work / "obj-d", 3)
        self.assertEqual(names(removed), {"obj-a"})
        self.assertEqual(self.left(work), {"obj-b", "obj-c", "obj-d", *OTHER_FILES})

    def test_fewer_builds_than_keep_removes_nothing(self):
        work = make_work(self.root, ["obj-a", "obj-b"])
        self.assertEqual(sweep_retain.prune_builds(work, work / "obj-b", 5), [])
        self.assertEqual(self.left(work), {"obj-a", "obj-b", *OTHER_FILES})

    def test_other_files_are_not_touched(self):
        work = make_work(self.root, ["obj-a", "obj-b", "obj-c"])
        (work / "obj-file").write_text("not a directory\n")
        (work / "notes").mkdir()
        before = {f: (work / f).read_text() for f in OTHER_FILES}
        sweep_retain.prune_builds(work, work / "obj-c", 1)
        self.assertEqual({f: (work / f).read_text() for f in OTHER_FILES}, before)
        self.assertTrue((work / "obj-file").is_file())
        self.assertTrue((work / "notes").is_dir())

    def test_symlinked_build_is_not_followed(self):
        work = make_work(self.root, ["obj-a"])
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n")
        (work / "obj-link").symlink_to(outside, target_is_directory=True)
        sweep_retain.prune_builds(work, work / "obj-a", 1)
        self.assertTrue((outside / "keep.txt").exists())

    def test_dry_run_changes_nothing(self):
        work = make_work(self.root, ["obj-a", "obj-b", "obj-c"])
        stale = sweep_retain.prune_builds(work, work / "obj-c", 1, dry_run=True)
        self.assertEqual(names(stale), {"obj-a", "obj-b"})
        self.assertEqual(self.left(work), {"obj-a", "obj-b", "obj-c", *OTHER_FILES})

    def test_keep_zero_is_an_error(self):
        work = make_work(self.root, ["obj-a", "obj-b"])
        with self.assertRaises(ValueError):
            sweep_retain.prune_builds(work, work / "obj-a", 0)
        self.assertEqual(self.left(work), {"obj-a", "obj-b", *OTHER_FILES})

    def test_empty_and_missing_work_dir(self):
        work = self.root / "empty"
        work.mkdir()
        self.assertEqual(sweep_retain.prune_builds(work, work / "obj-a", 2), [])
        self.assertEqual(sweep_retain.prune_builds(self.root / "none", self.root / "none/obj-a", 2), [])

    def test_size_counts_files(self):
        work = make_work(self.root, ["obj-a"])
        self.assertEqual(sweep_retain.size(work / "obj-a"), 10)


class ConfigTest(unittest.TestCase):
    def test_repository_config_is_valid(self):
        self.assertGreaterEqual(sweep_retain.retain_cfg(sweep.load_cfg())["keep_builds"], 1)

    def test_bad_values_are_errors(self):
        for bad in [{}, {"retain": {}}, {"retain": {"keep_builds": 0}}, {"retain": {"keep_builds": -1}},
                    {"retain": {"keep_builds": "2"}}, {"retain": {"keep_builds": True}}]:
            with self.subTest(cfg=bad), self.assertRaises(ValueError):
                sweep_retain.retain_cfg(bad)


class BuildCallsRetainTest(unittest.TestCase):
    """build() prunes on a cache hit, and the build in use becomes the newest."""

    def test_cache_hit_prunes_and_keeps_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "sweep"
            make_work_existing(work, ["obj-cur", "obj-old1", "obj-old2", "obj-old3"])  # current is the oldest
            (work / "obj-cur" / "sweep_sim").write_bytes(b"x")
            cfg = dict(sweep.load_cfg(), retain={"keep_builds": 2})
            with mock.patch.object(sweep, "build_dir", return_value=work / "obj-cur"), \
                    mock.patch.object(sweep.subprocess, "run", side_effect=AssertionError("no build")), \
                    mock.patch("builtins.print"):
                exe = sweep.build(cfg)
            self.assertEqual(exe, work / "obj-cur" / "sweep_sim")
            self.assertEqual({p.name for p in work.iterdir()}, {"obj-cur", "obj-old3"})
            # The build in use is now the newest, so the next prune keeps it first.
            self.assertEqual(sweep_retain.builds(work)[0].name, "obj-cur")


class TidyRetainTest(unittest.TestCase):
    """`sweep.py tidy`: the build side of retention (keep_builds, current build, files left alone)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "results").mkdir()
        self.work = make_work(self.root, ["obj-cur", "obj-a", "obj-b", "obj-c"])  # current is the oldest
        self.cfg = dict(sweep.load_cfg(), work_dir="sweep", results_dir="results",
                        retain={"keep_builds": 2, "compress_finished": False})
        for p in (mock.patch.object(sweep, "ROOT", self.root), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def tidy(self, current: str, apply: bool) -> set[str]:
        with mock.patch.object(sweep, "build_dir", return_value=self.work / current):
            self.assertEqual(sweep.tidy(self.cfg, apply=apply), 0)
        return {p.name for p in self.work.iterdir()}

    def test_tidy_lists_only_without_apply(self):
        before = {p.name for p in self.work.iterdir()}
        self.assertEqual(self.tidy("obj-cur", apply=False), before)

    def test_tidy_apply_keeps_current_newest_and_other_files(self):
        self.assertEqual(self.tidy("obj-cur", apply=True), {"obj-cur", "obj-c", *OTHER_FILES})

    def test_tidy_without_current_build_keeps_the_newest(self):
        self.assertEqual(self.tidy("obj-not-built", apply=True), {"obj-c", "obj-b", *OTHER_FILES})


def make_work_existing(work: Path, names_oldest_first: list[str]) -> None:
    for i, name in enumerate(names_oldest_first):
        d = work / name
        d.mkdir(parents=True)
        t = 1_700_000_000 + 3600 * i
        os.utime(d, (t, t))


if __name__ == "__main__":
    unittest.main()
