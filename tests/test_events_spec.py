"""Tests for spec/events_spec.py. Run: python3 -m unittest discover -s tests

Each vector states the documented behaviour it checks. Where a vector covers a
case the documents leave open (writes arriving together), the expected result
is the permitted set under the policy named in the vector.
"""
from __future__ import annotations

import hashlib
import sys
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "spec"))
import events_spec as ev  # noqa: E402
from events_spec import Permitted, Slot, Write  # noqa: E402

CFG = tomllib.loads((REPO / "config/events.toml").read_text())
UPSTREAM = tomllib.loads((REPO / "config/upstream.toml").read_text())


def W(source: str, op: str, mask: int) -> Write:
    return Write(source, op, mask)


ANY = Permitted(ev.FREE_MASK, ev.FREE_MASK)

# (name, start, steps, policy, expected): expected is an int (one value) or Permitted.
VECTORS = [
    ("core set one bit", 0, [[W("core0", "set", 0x1)]], {}, 0x1),
    ("host set one bit", 0, [[W("host", "set", 0x800000)]], {}, 0x800000),
    ("set keeps other bits", 0x10, [[W("core2", "set", 0x1)]], {}, 0x11),
    ("clear one bit", 0x3, [[W("core1", "clear", 0x1)]], {}, 0x2),
    ("host clears what a core set", 0, [[W("core3", "set", 0x4)], [W("host", "clear", 0x4)]], {}, 0x0),
    ("core clears what the host set", 0, [[W("host", "set", 0x4)], [W("core0", "clear", 0x4)]], {}, 0x0),
    ("set of a set bit is a no-op", 0x1, [[W("host", "set", 0x1)]], {}, 0x1),
    ("clear of a clear bit is a no-op", 0x0, [[W("core0", "clear", 0x1)]], {}, 0x0),
    ("writes to [31:24] are ignored (set)", 0, [[W("core0", "set", 0xFF000000)]], {}, 0x0),
    ("writes to [31:24] are ignored (clear)", 0xFFFFFF, [[W("host", "clear", 0xFF000000)]], {}, 0xFFFFFF),
    ("empty step keeps the register", 0x5A5A5A, [[]], {}, 0x5A5A5A),
    ("two cores set different bits together", 0,
     [[W("core0", "set", 0x1), W("core1", "set", 0x2)]], {}, 0x3),
    ("host and core set different bits together", 0,
     [[W("host", "set", 0x100), W("core3", "set", 0x1)]], {}, 0x101),
    ("four cores set together", 0,
     [[W(f"core{i}", "set", 1 << i) for i in range(4)]], {}, 0xF),
    ("set and clear of different bits together", 0x2,
     [[W("core0", "set", 0x1), W("core1", "clear", 0x2)]], {}, 0x1),
    ("set and clear of one bit together: any", 0,
     [[W("core0", "set", 0x1), W("core1", "clear", 0x1)]], {},
     Permitted(0x1, ev.FREE_MASK)),
    ("set and clear of one bit together: hold", 0,
     [[W("core0", "set", 0x1), W("host", "clear", 0x1)]], {"set_clear": "hold"}, 0x0),
    ("set and clear of one bit together: set wins", 0,
     [[W("core0", "set", 0x1), W("host", "clear", 0x1)]], {"set_clear": "set"}, 0x1),
    ("system event sets its bit", 0, [[W("dma", "set", 0x8)]], {}, 0x8),
    ("system event beats a clear of its bit", 0x8,
     [[W("dma", "set", 0x8), W("host", "clear", 0x8)]], {"set_clear": "clear"}, 0x8),
    ("clear sticks once the system event is low", 0x8,
     [[W("dma", "set", 0x8)], [W("core0", "clear", 0x8)]], {}, 0x0),
    ("one-writer-wins reading may drop a set", 0,
     [[W("core0", "set", 0x1), W("core1", "set", 0x2)]], {"merge": False},
     Permitted(0x3, ev.FREE_MASK)),
    ("one-writer-wins keeps bits both writers set", 0,
     [[W("core0", "set", 0x3), W("core1", "set", 0x1)]], {"merge": False},
     Permitted(0x3, ev.FREE_MASK & ~0x1)),
    ("a later step overrides an open bit", 0,
     [[W("core0", "set", 0x1), W("core1", "clear", 0x1)], [W("host", "set", 0x1)]], {}, 0x1),
]


class Vectors(unittest.TestCase):
    def test_count(self):
        self.assertGreaterEqual(len(VECTORS), 20)

    def test_vectors(self):
        for name, start, steps, policy, want in VECTORS:
            with self.subTest(name):
                got = ev.run(start, steps, **policy)
                if isinstance(want, int):
                    self.assertTrue(got.fixed, f"{name}: {got}")
                    self.assertEqual(got.value, want)
                else:
                    self.assertEqual(got, want)


class PermittedSet(unittest.TestCase):
    def test_allows(self):
        p = Permitted(0x1, ev.FREE_MASK)
        self.assertTrue(p.allows(0x0))
        self.assertTrue(p.allows(0x1))
        self.assertFalse(p.allows(0x2))

    def test_exact_rejects_others(self):
        p = Permitted.exactly(0x5)
        self.assertTrue(p.allows(0x5))
        self.assertFalse(p.allows(0x4))
        self.assertFalse(p.allows(0x7))

    def test_any_step_keeps_unknown(self):
        self.assertEqual(ev.step(ANY, []), ANY)


class FifoFlags(unittest.TestCase):
    def slots(self, **at):
        s = [Slot() for _ in range(8)]
        for i, slot in at.items():
            s[int(i[1:])] = slot
        return s

    def test_doc_example_slot2_gt4(self):
        # Documentation: FIFO1 above four entries = slot 2, constant 4, ETYPE bit 18.
        slots = self.slots(s2=Slot(const=4, gt=True))
        self.assertEqual(ev.etype_word(slots), 1 << 18)
        self.assertEqual(ev.elevel_word(slots), 0b0100 << 8)
        self.assertEqual(ev.fifo_flags([0, 5, 0, 0], slots), 1 << 26)
        self.assertEqual(ev.fifo_flags([0, 4, 0, 0], slots), 0)

    def test_slot_bits(self):
        self.assertEqual([ev.slot_bit(k, s) for k in range(4) for s in range(2)], list(range(24, 32)))

    def test_lt_eq_or(self):
        slots = self.slots(s7=Slot(const=2, lt=True, eq=True))
        self.assertEqual(ev.fifo_flags([0, 0, 0, 1], slots), 1 << 31)
        self.assertEqual(ev.fifo_flags([0, 0, 0, 2], slots), 1 << 31)
        self.assertEqual(ev.fifo_flags([0, 0, 0, 3], slots), 0)

    def test_disabled_slot_never_fires(self):
        self.assertEqual(ev.fifo_flags([0, 8, 3, 0], self.slots()), 0)

    def test_slot_bit_matches_xous_config(self):
        base = tomllib.loads((REPO / "config/xous.toml").read_text())["event_bit_base"]
        self.assertEqual(ev.FIFO_FLAG_BASE, base)

    def test_register_keeps_flags_out_of_free_bits(self):
        self.assertEqual(ev.register(0xFFFFFFFF, 1 << 24), 0x01FFFFFF)


class Reads(unittest.TestCase):
    def test_x30(self):
        self.assertTrue(ev.x30_waits(0x1, 0x2))
        self.assertFalse(ev.x30_waits(0x3, 0x2))
        self.assertTrue(ev.x30_waits(0x0, 0xFFFFFFFF))  # documented: zero mask waits
        self.assertEqual(ev.x30_value(0x80000001), 0x80000001)  # unmasked

    def test_irq(self):
        self.assertTrue(ev.irq_raised(1 << 24, 1 << 24))
        self.assertFalse(ev.irq_raised(0x1, 0x2))

    def test_dma_mapping(self):
        self.assertEqual(ev.dma_event_bit(0), 0)
        self.assertEqual(ev.dma_event_bit(7), 0)
        self.assertEqual(ev.dma_event_bit(8), 1)
        self.assertEqual(ev.dma_event_bit(191), 23)
        self.assertEqual(ev.evmap_position(0), (5, 0))
        self.assertEqual(ev.evmap_position(191), (0, 31))


class Rejects(unittest.TestCase):
    def test_bad_writes(self):
        for args in (("cpu", "set", 1), ("host", "toggle", 1), ("dma", "clear", 1), ("host", "set", -1)):
            with self.subTest(args), self.assertRaises(ValueError):
                Write(*args)

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            ev.step(0, [], set_clear="maybe")
        with self.assertRaises(ValueError):
            ev.fifo_flags([9, 0, 0, 0], [Slot()] * 8)
        with self.assertRaises(ValueError):
            Slot(const=16)
        with self.assertRaises(ValueError):
            ev.dma_event_bit(192)


class Sources(unittest.TestCase):
    """The documentation quotes and RTL anchors in config/events.toml."""

    def test_doc_quotes(self):
        doc = REPO / CFG["doc"]
        if not doc.exists():
            self.skipTest("upstream sources not fetched (make fetch)")
        text = doc.read_text()
        for quote in CFG["doc_quotes"]:
            with self.subTest(quote):
                self.assertTrue(quote in text, f"not in {CFG['doc']}: {quote}")

    def test_rtl_anchors(self):
        rtl = REPO / CFG["rtl"]
        if not rtl.exists():
            self.skipTest("upstream sources not fetched (make fetch)")
        data = rtl.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), UPSTREAM["rtl_sha256"][CFG["rtl_key"]])
        text = data.decode()
        for anchor in CFG["rtl_anchors"]:
            with self.subTest(anchor):
                self.assertTrue(anchor in text, f"not in {CFG['rtl']}: {anchor}")

    def test_sweep_space(self):
        sweep = CFG["sweep"]
        self.assertTrue(set(sweep["sources"]) <= set(ev.SOURCES))
        self.assertTrue(all(0 < m <= ev.FREE_MASK for m in sweep["masks"]))


if __name__ == "__main__":
    unittest.main()
