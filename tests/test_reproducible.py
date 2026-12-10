"""tools/reproducible.py: records of clean builds on several machines, compared byte for byte (ADR 0029)."""
from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import reproducible  # noqa: E402

CFG = {
    "schema": "test.reproducible.v1", "record_dir": "build/reproducible", "results": "x.json", "min_builds": 2,
    "artifact": [
        {"id": "a.bin", "path": "out/a.bin", "made_by": "make demo"},
        {"id": "b.uf2", "image": "b.uf2", "made_by": "build-image.sh"},
    ],
}


def host(boot: str) -> dict:
    return {"kernel": "6.8", "cpu": "test cpu", "cpus": 2, "boot_id": boot}


class RecordAndCompare(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "out").mkdir()
        (self.root / "out" / "a.bin").write_bytes(b"\x37\x05\xff\x00")
        (self.root / "img").mkdir()
        (self.root / "img" / "b.uf2").write_bytes(b"UF2" * 100)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def rec(self, label: str, boot: str, image: bool = True) -> dict:
        return reproducible.record(CFG, self.root, label, self.root / "img" if image else None, "c0ffee", host(boot))

    def test_record_hashes_listed_files(self) -> None:
        r = self.rec("one", "b1")
        self.assertEqual(set(r["files"]), {"a.bin", "b.uf2"})
        self.assertEqual(r["files"]["a.bin"]["bytes"], 4)
        self.assertRegex(r["files"]["a.bin"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(r["source"], "c0ffee")

    def test_image_files_left_out_without_image_dir(self) -> None:
        self.assertEqual(set(self.rec("one", "b1", image=False)["files"]), {"a.bin"})

    def test_missing_file_is_an_error(self) -> None:
        (self.root / "out" / "a.bin").unlink()
        with self.assertRaises(FileNotFoundError):
            self.rec("one", "b1")

    def test_two_machines_same_bytes(self) -> None:
        result, problems = reproducible.compare(CFG, [self.rec("one", "b1"), self.rec("two", "b2")])
        self.assertEqual(problems, [])
        self.assertTrue(result["identical"])
        self.assertEqual([f["builds"] for f in result["files"]], [["one", "two"], ["one", "two"]])

    def test_one_changed_byte_fails(self) -> None:
        first = self.rec("one", "b1")
        data = bytearray((self.root / "out" / "a.bin").read_bytes())
        data[0] ^= 1
        (self.root / "out" / "a.bin").write_bytes(bytes(data))
        result, problems = reproducible.compare(CFG, [first, self.rec("two", "b2")])
        self.assertFalse(result["identical"])
        self.assertIn("a.bin: 2 different hashes over 2 builds", problems)

    def test_same_boot_is_not_a_second_machine(self) -> None:
        _, problems = reproducible.compare(CFG, [self.rec("one", "b1"), self.rec("two", "b1")])
        self.assertTrue(any("same boot" in p for p in problems))

    def test_single_build_is_not_enough(self) -> None:
        _, problems = reproducible.compare(CFG, [self.rec("one", "b1"), self.rec("two", "b2", image=False)])
        self.assertIn("b.uf2: built 1 time(s), fewer than 2", problems)

    def test_main_exit_status_follows_the_bytes(self) -> None:
        cfg_path = self.root / "r.toml"
        cfg_path.write_text((ROOT / "config" / "reproducible.toml").read_text())
        cfg = reproducible.load(cfg_path)
        a = {"schema": cfg["schema"], "label": "one", "source": "c", "machine": host("b1"),
             "files": {"stuck.bin": {"sha256": "0" * 64, "bytes": 38}}}
        b = dict(a, label="two", machine=host("b2"))
        pa, pb = self.root / "a.json", self.root / "b.json"
        pa.write_text(json.dumps(a))
        pb.write_text(json.dumps(b))
        out = self.root / "cmp.json"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(reproducible.main(["--config", str(cfg_path), "compare", str(pa), str(pb),
                                                "--out", str(out)]), 0)
            b["files"]["stuck.bin"] = {"sha256": "1" + "0" * 63, "bytes": 38}
            pb.write_text(json.dumps(b))
            self.assertEqual(reproducible.main(["--config", str(cfg_path), "compare", str(pa), str(pb)]), 1)
        self.assertTrue(json.loads(out.read_text())["identical"])


class KeptComparison(unittest.TestCase):
    """results/reproducible.json: builds on separate machines, the same bytes, and the bytes we publish."""

    def setUp(self) -> None:
        self.cfg = reproducible.load()
        self.data = json.loads((ROOT / self.cfg["results"]).read_text())

    def test_comparison_holds(self) -> None:
        records = [{**r, "files": {f["id"]: {"sha256": f["sha256"], "bytes": f["bytes"]}
                                   for f in self.data["files"] if r["label"] in f["builds"]}}
                   for r in self.data["records"]]
        for r in records:
            r["schema"] = self.data["schema"]
        result, problems = reproducible.compare(self.cfg, records)
        self.assertEqual(problems, [])
        self.assertTrue(self.data["identical"])
        self.assertEqual({f["id"] for f in self.data["files"]}, {a["id"] for a in self.cfg["artifact"]})

    def test_demo_hashes_are_the_tracked_binaries(self) -> None:
        tracked = {p.name: reproducible.file_entry(p) for p in (ROOT / "silicon" / "demo").glob("*.bin")}
        demo = [f for f in self.data["files"] if f["made_by"] == "make demo"]
        self.assertEqual(len(demo), 3)
        for f in demo:
            self.assertEqual(tracked[f["id"]], {"sha256": f["sha256"], "bytes": f["bytes"]}, f["id"])


class MakefileTarget(unittest.TestCase):
    def test_make_reproducible_records(self) -> None:
        text = (ROOT / "Makefile").read_text()
        self.assertRegex(text, r"(?m)^reproducible:\n\t\$\(PYTHON\) tools/reproducible\.py record ")
        self.assertIn(" reproducible\n", re.search(r"(?m)^\.PHONY:.*$\n", text).group(0))


if __name__ == "__main__":
    unittest.main()
