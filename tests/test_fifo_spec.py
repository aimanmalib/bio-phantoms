"""Tests for spec/fifo_spec.py. Run: python3 -m unittest discover -s tests

Each test names the documented behaviour it checks. Where a case is one the
documents leave open (operations arriving together, "the last value"), the
expected result is the permitted set under the reading the test names.
"""
from __future__ import annotations

import ast
import hashlib
import sys
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "spec"))
import fifo_spec as fs  # noqa: E402
from fifo_spec import HALT, DROPPED, Op, Outcome, State  # noqa: E402

CFG = tomllib.loads((REPO / "config/fifo.toml").read_text())
UPSTREAM = tomllib.loads((REPO / "config/upstream.toml").read_text())
FULL = State(tuple(range(1, 9)), frozenset({0}))


def push(source: str, value: int) -> Op:
    return Op(source, "push", value)


def pop(source: str) -> Op:
    return Op(source, "pop")


def one(state: State, ops, **policy) -> Outcome:
    outcomes = fs.step(state, ops, **policy)
    assert len(outcomes) == 1, outcomes
    return next(iter(outcomes))


class Order(unittest.TestCase):
    def test_first_in_first_out(self):
        state = State()
        for v in range(1, 9):
            state = one(state, [push("host", v)]).state
        self.assertEqual(state.level, fs.DEPTH)
        got = []
        for _ in range(8):
            out = one(state, [pop("core2")])
            got.append(dict(out.reads)["core2"])
            state = out.state
        self.assertEqual(got, list(range(1, 9)))
        self.assertEqual(state.level, 0)

    def test_run_keeps_order(self):
        states = fs.run(State(), [[push("core0", 7)], [push("core3", 9)], [pop("host")]])
        self.assertEqual(states, {State((9,), frozenset({7}))})


class Writers(unittest.TestCase):
    def test_host_beats_cores(self):
        out = one(State((1,)), [push("core0", 2), push("host", 3), push("core2", 4)])
        self.assertEqual(out.state.entries, (1, 3))
        self.assertEqual(dict(out.writes), {"host": "enqueued", "core0": HALT, "core2": HALT})

    def test_lower_core_wins(self):
        out = one(State(), [push("core3", 5), push("core1", 6)])
        self.assertEqual(out.state.entries, (6,))
        self.assertEqual(dict(out.writes), {"core1": "enqueued", "core3": HALT})

    def test_loser_gets_its_turn_next_step(self):
        first = one(State(), [push("core0", 1), push("core1", 2)])
        second = one(first.state, [push("core1", 2)])
        self.assertEqual(second.state.entries, (1, 2))

    def test_host_write_to_full_is_dropped(self):
        out = one(FULL, [push("host", 99)])
        self.assertEqual(out.state, FULL)
        self.assertEqual(dict(out.writes), {"host": DROPPED})

    def test_core_write_to_full_halts(self):
        out = one(FULL, [push("core1", 99)])
        self.assertEqual(out.state, FULL)
        self.assertEqual(dict(out.writes), {"core1": HALT})


class Readers(unittest.TestCase):
    def test_same_step_readers_share_one_entry(self):
        out = one(State((4, 5)), [pop("core0"), pop("core3"), pop("host")])
        self.assertEqual(dict(out.reads), {"core0": 4, "core3": 4, "host": 4})
        self.assertEqual(out.state.entries, (5,))
        self.assertEqual(out.state.last, {4})

    def test_core_read_of_empty_halts(self):
        out = one(State(), [pop("core1")])
        self.assertEqual(dict(out.reads), {"core1": HALT})

    def test_host_read_of_empty_returns_last(self):
        out = one(State((), frozenset({42})), [pop("host")])
        self.assertEqual(dict(out.reads), {"host": 42})

    def test_host_read_after_reset_is_any(self):
        out = one(State(), [pop("host")])
        self.assertEqual(dict(out.reads), {"host": None})


class SameStep(unittest.TestCase):
    def test_empty_push_pop_any(self):
        outs = fs.step(State(), [push("host", 8), pop("core0")])
        self.assertEqual({dict(o.reads)["core0"] for o in outs}, {8, HALT})

    def test_empty_push_pop_before(self):
        out = one(State(), [push("host", 8), pop("core0")], push_pop="before")
        self.assertEqual(dict(out.reads), {"core0": HALT})
        self.assertEqual(out.state.entries, (8,))

    def test_empty_push_pop_through(self):
        out = one(State(), [push("core1", 8), pop("core0")], push_pop="through")
        self.assertEqual(dict(out.reads), {"core0": 8})
        self.assertEqual(out.state.entries, ())

    def test_full_push_pop(self):
        before = one(FULL, [push("core0", 9), pop("host")], push_pop="before")
        self.assertEqual(before.state.entries, tuple(range(2, 9)))
        through = one(FULL, [push("core0", 9), pop("host")], push_pop="through")
        self.assertEqual(through.state.entries, tuple(range(2, 10)))
        self.assertEqual(fs.step(FULL, [push("core0", 9), pop("host")]), {before, through})

    def test_no_boundary_no_choice(self):
        self.assertEqual(len(fs.step(State((1, 2)), [push("core2", 3), pop("core1")])), 1)


class Clear(unittest.TestCase):
    def test_clear_empties(self):
        out = one(State((1, 2, 3), frozenset({0})), [Op("host", "clear")], last_policy="dequeued")
        self.assertEqual(out.state, State((), frozenset({0})))

    def test_stale_contents_readable_after_clear(self):
        state = fs.run(State((1, 2), frozenset({0})), [[Op("host", "clear")]])
        out = fs.step(next(iter(state)), [pop("host")])
        self.assertEqual({dict(o.reads)["host"] for o in out}, {0, 1, 2})

    def test_clear_with_core_push_any(self):
        outs = fs.step(State((1,)), [Op("host", "clear"), push("core0", 5)])
        self.assertEqual({o.state.entries for o in outs}, {(5,), ()})


class Flevel(unittest.TestCase):
    def test_pack(self):
        self.assertEqual(fs.flevel_word([8, 0, 1, 7]), 0x7108)
        self.assertEqual(fs.flevel_fields(0x7108), [8, 0, 1, 7])

    def test_levels(self):
        self.assertTrue(fs.level_allowed(8))
        self.assertFalse(fs.level_allowed(9))
        with self.assertRaises(ValueError):
            fs.flevel_word([9, 0, 0, 0])


class Rejects(unittest.TestCase):
    def test_bad_ops(self):
        for ops in ([Op("dma", "push")], [Op("core0", "peek")], [Op("core0", "clear")],
                    [push("core0", 1 << 32)], [push("core0", 1), push("core0", 2)],
                    [push("host", 1), pop("host")]):
            with self.subTest(ops), self.assertRaises(ValueError):
                fs.step(State(), ops)

    def test_bad_state_and_policy(self):
        with self.assertRaises(ValueError):
            fs.step(State(tuple(range(9))), [])
        with self.assertRaises(ValueError):
            fs.step(State(), [], push_pop="maybe")


class Sources(unittest.TestCase):
    """The documentation quotes, RTL anchors and sweep space in config/fifo.toml."""

    def test_standard_library_only(self):
        tree = ast.parse((REPO / "spec/fifo_spec.py").read_text())
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertTrue(names <= set(sys.stdlib_module_names), names)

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

    def test_fifo_module_hash(self):
        path = REPO / CFG["rtl_extra"]["path"]
        if not path.exists():
            self.skipTest("upstream sources not fetched (make fetch)")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), CFG["rtl_extra"]["sha256"])

    def test_sweep_space(self):
        sweep = CFG["sweep"]
        self.assertTrue(set(sweep["writers"]) <= set(fs.SOURCES))
        self.assertTrue(set(sweep["readers"]) <= set(fs.SOURCES))
        self.assertTrue(all(0 <= k < fs.NUM_FIFOS for k in sweep["fifos"]))
        self.assertTrue(all(fs.level_allowed(n) for n in sweep["start_levels"]))
        self.assertTrue(1 <= sweep["max_writers_per_step"] <= len(sweep["writers"]))


if __name__ == "__main__":
    unittest.main()
