"""tools/logo.py: the header mark is generated from config/logo.toml and is up to date."""
import sys
import tempfile
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import logo  # noqa: E402


class Logo(unittest.TestCase):
    def setUp(self):
        with open(ROOT / logo.CONFIG, "rb") as fh:
            self.cfg = tomllib.load(fh)

    def test_tracked_file_is_current(self):
        self.assertEqual(logo.main(["--check"]), 0)

    def test_output_is_svg_with_one_cell_per_pixel(self):
        svg = ET.fromstring(logo.render(self.cfg))
        self.assertTrue(svg.tag.endswith("svg"))
        cells = [e for e in svg.iter() if e.tag.endswith("rect") and e.get("width") == str(self.cfg["cell"])]
        self.assertEqual(len(cells), sum(r.count("#") + r.count("o") for r in self.cfg["pixels"]))

    def test_same_settings_same_bytes(self):
        self.assertEqual(logo.render(self.cfg), logo.render(dict(self.cfg)))

    def test_bad_pixel_rows_are_rejected(self):
        for rows in (["##", "#"], ["#x"]):
            with self.assertRaises(ValueError):
                logo.render(dict(self.cfg, pixels=rows))

    def test_check_fails_on_a_stale_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config/logo.toml").write_bytes((ROOT / logo.CONFIG).read_bytes())
            (root / "docs/media").mkdir(parents=True)
            (root / self.cfg["out"]).write_text("<svg/>\n")
            self.assertEqual(logo.main(["--check", "--root", str(root)]), 1)
            self.assertEqual(logo.main(["--root", str(root)]), 0)
            self.assertEqual(logo.main(["--check", "--root", str(root)]), 0)


if __name__ == "__main__":
    unittest.main()
