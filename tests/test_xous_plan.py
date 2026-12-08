"""tools/xous_plan.py: moving board tests to other FIFOs, clause free bits, and the plan file."""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "spec"))
import xous_plan as xp  # noqa: E402
from events_spec import FREE_MASK, Write, step  # noqa: E402

XCFG = tomllib.loads((ROOT / "config/xous.toml").read_text())
ECFG = tomllib.loads((ROOT / "config/errata.toml").read_text())
SLOT = 1


def plan_lines(kind: str) -> list[list[str]]:
    text = (ROOT / XCFG["plan"]).read_text()
    return [ln.split() for ln in text.splitlines() if ln.startswith(kind + " ")]


def kv(parts: list[str], key: str) -> str:
    return next(p.split("=", 1)[1] for p in parts if p.startswith(key + "="))


class Retarget(unittest.TestCase):
    def test_marker_push_moves_to_the_fifo_register(self):
        # addi x16,x0,1 -> addi x17,x0,1 / addi x19,x0,1
        self.assertEqual(xp.retarget(0x00100813, 1, XCFG, SLOT), 0x00100893)
        self.assertEqual(xp.retarget(0x00100813, 3, XCFG, SLOT), 0x00100993)

    def test_event_mask_names_the_fifo_level_event(self):
        # lui x27,0x2000 sets bit 25 (FIFO0, slot 1); FIFO k uses bit 25 + 2k.
        for k in range(4):
            self.assertEqual(xp.retarget(0x02000DB7, k, XCFG, SLOT) & 0xFFFFF000, 1 << (25 + 2 * k))

    def test_unread_fifo_field_names_the_fifo(self):
        # lui x6,0x80: field [19:15] = 16 -> 16 + k
        for k in range(4):
            self.assertEqual((xp.retarget(0x00080337, k, XCFG, SLOT) >> 15) & 31, 16 + k)

    def test_other_words_are_unchanged(self):
        for w in (0x00008337, 0x01400337, 0x000F0337, 0x0000006F, 0x00010452):
            self.assertEqual(xp.retarget(w, 2, XCFG, SLOT), w)

    def test_a_word_that_reads_a_fifo_is_refused(self):
        with self.assertRaises(xp.PlanError):
            xp.retarget(0x00080293, 1, XCFG, SLOT)   # addi x5,x16,0
        with self.assertRaises(xp.PlanError):
            xp.retarget(0x04000DB7, 1, XCFG, SLOT)   # lui x27 with a mask that is not FIFO0 slot 1


class Clauses(unittest.TestCase):
    def test_filled_words_stay_in_their_clause_only(self):
        rng = random.Random(7)
        labels = set()
        for parts in plan_lines("clause"):
            lab, fixed, free = parts[1], int(kv(parts, "fixed"), 16), int(kv(parts, "free"), 16)
            group, field = lab.split("_")[0], lab.split("_")[1]
            labels.add(lab)
            for _ in range(200):
                w = fixed | (rng.getrandbits(32) & free)
                self.assertTrue(xp.keeps(w, lab, group, field, ECFG), f"{lab} {w:#010x}")
                self.assertEqual([h[0] for h in xp.clause_hits(w, ECFG, labels | {lab})], [lab], f"{w:#010x}")

    def test_free_bits_never_touch_the_phantom_field(self):
        for parts in plan_lines("clause"):
            lab, free = parts[1], int(kv(parts, "free"), 16)
            fixed = int(kv(parts, "fixed"), 16)
            lo = xp.FIELD_LO[4 if fixed & 3 == 3 else 2][lab.split("_")[1]]
            self.assertEqual(free & (31 << lo), 0, lab)
            self.assertEqual(fixed & free, 0, lab)

    def test_every_legal_clause_is_run_or_listed_as_skipped(self):
        classes = json.loads((ROOT / "results/classes.json").read_text())
        legal = {c["label"] for c in classes["formal_predicate"]["clauses"] if c["legal"]}
        run = {p[1] for p in plan_lines("clause")}
        skipped = {p[1] for p in plan_lines("skip")}
        self.assertEqual(run | skipped, legal)
        self.assertFalse(run & skipped)
        self.assertTrue(run)

    def test_cases_carry_the_expected_words_for_every_fifo(self):
        exp = json.loads((ROOT / "silicon/expected.json").read_text())
        rx = {t["id"]: t["rx"] for t in exp["tests"]}
        cases = plan_lines("case")
        self.assertEqual(len(cases), len(rx) * len(XCFG["fifos"]))
        for parts in cases:
            for clock, groups in rx[parts[1]].items():
                want = "|".join(",".join(f"{int(w, 16):#x}" for w in g) or "-" for g in groups)
                self.assertEqual(kv(parts, clock), want)


class EventCases(unittest.TestCase):
    def test_each_core_writes_its_mask_once_then_spins(self):
        for parts, ev in zip(plan_lines("event"), XCFG["event"]):
            self.assertEqual(parts[1], ev["id"])
            progs = [[int(w, 16) for w in g.split(",")] for g in kv(parts, "programs").split("|")]
            self.assertEqual(len(progs), len(XCFG["cores"]))
            for (op, mask), (first, spin) in zip(ev["writes"], progs):
                self.assertEqual(spin, 0x0000006F)
                # addi rd, x0, mask with rd = x28 (set) or x29 (clear)
                self.assertEqual(first & 0x7F, 0x13)
                self.assertEqual((first >> 12) & 0x7, 0)
                self.assertEqual((first >> 15) & 0x1F, 0)
                self.assertEqual((first >> 7) & 0x1F, {"set": 28, "clear": 29}[op])
                self.assertEqual(first >> 20, mask)

    def test_permitted_values_come_from_the_specification(self):
        for parts, ev in zip(plan_lines("event"), XCFG["event"]):
            writes = [Write(f"core{c}", op, m) for c, (op, m) in zip(XCFG["cores"], ev["writes"])]
            for key, merge in (("merge", True), ("one", False)):
                may1, may0 = (int(x, 16) for x in kv(parts, key).split(":"))
                want = step(ev["start"], writes, merge=merge)
                self.assertEqual((may1, may0), (want.may1, want.may0), (ev["id"], key))
                self.assertEqual(may1 | may0, FREE_MASK)

    def test_distinct_sets_permit_a_lost_write_only_when_one_writer_wins(self):
        parts = next(p for p in plan_lines("event") if p[1] == "ev-set-distinct")
        self.assertEqual(kv(parts, "merge"), "0x00000f:0xfffff0")
        self.assertEqual(kv(parts, "one"), "0x00000f:0xffffff")

    def test_masks_that_do_not_fit_one_addi_are_refused(self):
        with self.assertRaises(xp.PlanError):
            xp.addi(28, 0x800)
        bad = dict(XCFG, event=[{"id": "x", "start": 0, "writes": [["set", 1]]}])
        with self.assertRaises(xp.PlanError):
            xp.event_lines(bad)


def cargo() -> str | None:
    found = shutil.which("cargo")
    home = Path.home() / ".cargo/bin/cargo"
    return found or (str(home) if home.exists() else None)


class HostBuild(unittest.TestCase):
    def test_cargo_tests_of_the_app_pass(self):
        exe = cargo()
        if not exe:
            self.skipTest("cargo not installed; the app's tests run with make xous-test")
        r = subprocess.run([exe, "test", "--offline", "--locked", "-q"], cwd=ROOT / "silicon/xous",
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])

    def test_host_result_file_is_json_with_the_event_readings(self):
        exe = cargo()
        if not exe:
            self.skipTest("cargo not installed; the app's tests run with make xous-test")
        r = subprocess.run([exe, "run", "--offline", "--locked", "-q", "--", "--seed", "0x2a"],
                           cwd=ROOT / "silicon/xous", capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        doc = json.loads(r.stdout)
        schema = json.loads((ROOT / "silicon/result.schema.json").read_text())
        for key in schema["required"]:
            self.assertIn(key, doc)
        n = len(XCFG["event"]) * XCFG["event_repeats"] * len(plan_lines("clock"))
        self.assertEqual(len(doc["app"]["events"]), n)
        self.assertTrue(all(e["verdict"] == "merged" for e in doc["app"]["events"]))
        self.assertIn("0 outside", doc["app"]["events_summary"])


if __name__ == "__main__":
    unittest.main()
