"""Tests of the compression of finished raw sweep files (tools/sweep_retain.py, tools/sweep.py run/tidy)."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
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

HEADER = ["id", "cycles", "done"]
KEPT = ["a-m0q255.old.csv", "b-m0q255.polluted.csv", "log-b.txt", "pid-1234"]


def write_raw(path: Path, ids: list[str], torn: bool = False) -> None:
    with path.open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(HEADER)
        for i in ids:
            out.writerow([i, "7", "1"])
        if torn:
            f.write("zz,1")  # a row cut short by a stopped run: not a complete case


def write_result(path: Path, ids: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(HEADER + list(sweep.EXTRA))
    for i in ids:
        out.writerow([i, "7", "1", "0x13", 4, "m0q255", "ok", ""])
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
        gz.write(buf.getvalue().encode())


def digest(d: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.iterdir()) if p.is_file()}


class Tree:
    """work/ and results/ in a temporary directory."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.work = self.root / "build/sweep"
        self.results = self.root / "results"
        self.work.mkdir(parents=True)
        self.results.mkdir()
        for f in KEPT:
            (self.work / f).write_text("data\n")


class CompressTest(unittest.TestCase):
    def setUp(self):
        self.t = Tree()
        self.addCleanup(self.t.tmp.cleanup)

    def test_finished_sweep_is_compressed_and_reads_the_same(self):
        part = self.t.work / "a-m0q255.csv"
        write_raw(part, ["c1", "c2", "c3"], torn=True)
        write_result(self.t.results / "sweep-a-m0q255.csv.gz", ["c1", "c2", "c3"])
        before = sweep.read_part(part)
        self.assertEqual(sweep_retain.compressible(self.t.work, self.t.results), [part])
        gz = sweep_retain.compress_part(part)
        self.assertFalse(part.exists())
        self.assertEqual(gz.name, "a-m0q255.csv.gz")
        self.assertEqual(sweep.read_part(part), before)
        self.assertEqual([p.name for p in self.t.work.iterdir() if p.name.endswith(".tmp")], [])

    def test_unfinished_sweep_is_not_compressed(self):
        part = self.t.work / "a-m0q255.csv"
        write_raw(part, ["c1", "c2"])
        self.assertFalse(sweep_retain.finished(part, self.t.results / "sweep-a-m0q255.csv.gz"))  # no result yet
        self.assertEqual(sweep_retain.compressible(self.t.work, self.t.results), [])

    def test_ids_that_differ_are_not_compressed(self):
        part = self.t.work / "a-m0q255.csv"
        write_raw(part, ["c1", "c2", "c4"])  # resumed with more words than the result has
        write_result(self.t.results / "sweep-a-m0q255.csv.gz", ["c1", "c2", "c3"])
        self.assertEqual(sweep_retain.compressible(self.t.work, self.t.results), [])

    def test_kept_files_are_never_candidates(self):
        write_result(self.t.results / "sweep-a-m0q255.old.csv.gz", ["x"])
        self.assertEqual(sweep_retain.compressible(self.t.work, self.t.results), [])
        self.assertEqual({p.name for p in sweep_retain.unmanaged(self.t.work)}, set(KEPT))

    def test_failed_write_leaves_the_raw_file(self):
        part = self.t.work / "a-m0q255.csv"
        write_raw(part, ["c1"])
        with mock.patch.object(sweep_retain.os, "replace", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            sweep_retain.compress_part(part)
        self.assertTrue(part.exists())
        self.assertEqual(sorted(p.name for p in self.t.work.iterdir()), sorted(KEPT + ["a-m0q255.csv"]))

    def test_config_switch(self):
        self.assertIsInstance(sweep_retain.compress_finished(sweep.load_cfg()), bool)
        for bad in [{}, {"retain": {}}, {"retain": {"compress_finished": 1}}, {"retain": {"compress_finished": "yes"}}]:
            with self.subTest(cfg=bad), self.assertRaises(ValueError):
                sweep_retain.compress_finished(bad)


class SweepTest(unittest.TestCase):
    """run / tidy in tools/sweep.py over a temporary tree (no container)."""

    def setUp(self):
        self.t = Tree()
        self.addCleanup(self.t.tmp.cleanup)
        self.cfg = dict(sweep.load_cfg(), work_dir="build/sweep", results_dir="results",
                        retain={"keep_builds": 1, "compress_finished": True})
        for p in (mock.patch.object(sweep, "ROOT", self.t.root), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def finished_sweep(self, words: list[int]) -> Path:
        part = self.t.work / "a-m0q255.csv"
        ids = [sweep.case_id(w, "m0q255") for w in words]
        write_raw(part, ids)
        write_result(self.t.results / "sweep-a-m0q255.csv.gz", ids)
        return part

    def test_run_after_compression_simulates_nothing(self):
        words = [0x13, 0x33]
        part = self.finished_sweep(words)
        sweep_retain.compress_part(part)
        with mock.patch.object(sweep, "space_words", return_value=words), \
                mock.patch.object(sweep, "controls", return_value=[]), \
                mock.patch.object(sweep, "simulate", side_effect=AssertionError("simulate called")), \
                mock.patch.object(sweep, "report"), mock.patch.object(sweep, "classified", return_value=[]), \
                mock.patch.object(sweep, "finish"):
            self.assertEqual(sweep.run(self.cfg, "a", "m0q255", None), 0)
        self.assertFalse(part.exists())

    def test_run_compresses_after_finish_only_when_switched_on(self):
        words = [0x13]
        for on in (False, True):
            with self.subTest(compress_finished=on):
                part = self.finished_sweep(words)
                cfg = dict(self.cfg, retain={"keep_builds": 1, "compress_finished": on})
                with mock.patch.object(sweep, "space_words", return_value=words), \
                        mock.patch.object(sweep, "controls", return_value=[]), \
                        mock.patch.object(sweep, "simulate", side_effect=AssertionError("simulate called")), \
                        mock.patch.object(sweep, "report"), mock.patch.object(sweep, "classified", return_value=[]), \
                        mock.patch.object(sweep, "finish"):
                    sweep.run(cfg, "a", "m0q255", None)
                self.assertEqual(part.exists(), not on)
                self.assertEqual(sweep_retain.gz_of(part).exists(), on)

    def test_tidy_without_apply_changes_nothing(self):
        self.finished_sweep([0x13])
        for name in ("obj-old", "obj-new"):
            (self.t.work / name).mkdir()
            (self.t.work / name / "sweep_sim").write_bytes(b"x")
        os.utime(self.t.work / "obj-old", (1_700_000_000, 1_700_000_000))
        listing = sorted(p.name for p in self.t.work.rglob("*"))
        work, results = digest(self.t.work), digest(self.t.results)
        with mock.patch.object(sweep, "build_dir", return_value=self.t.work / "obj-new"):
            self.assertEqual(sweep.tidy(self.cfg, apply=False), 0)
        self.assertEqual(sorted(p.name for p in self.t.work.rglob("*")), listing)
        self.assertEqual((digest(self.t.work), digest(self.t.results)), (work, results))

    def test_tidy_apply_removes_and_compresses_but_keeps_results(self):
        part = self.finished_sweep([0x13])
        write_raw(self.t.work / "c-m0q255.csv", ["unfinished"])
        for name in ("obj-old", "obj-new"):
            (self.t.work / name).mkdir()
        os.utime(self.t.work / "obj-old", (1_700_000_000, 1_700_000_000))
        results = digest(self.t.results)
        with mock.patch.object(sweep, "build_dir", return_value=self.t.work / "obj-new"):
            sweep.tidy(self.cfg, apply=True)
        self.assertEqual({p.name for p in self.t.work.iterdir()},
                         {"obj-new", "a-m0q255.csv.gz", "c-m0q255.csv", *KEPT})
        self.assertFalse(part.exists())
        self.assertEqual(digest(self.t.results), results)


if __name__ == "__main__":
    unittest.main()
