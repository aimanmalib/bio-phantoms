"""Executable specification of the BIO FIFOs between the host and the cores.

This file is meant to be reused on its own. It has no dependencies outside the
Python standard library and imports nothing from the rest of this repository.

The BIO block has four 32-bit FIFOs. Everything below comes from the
Baochip-1x documentation (``docs/src/ch02-00-bio-overview.md``: the core
register list, "Details of the FIFO and GPIOs", SFR_TXF#, SFR_RXF#,
SFR_FLEVEL and SFR_FIFO_CLR), not from the RTL:

* Each FIFO is 8 entries deep. SFR_FLEVEL reports the number of entries in
  each FIFO, 4 bits per FIFO.
* Writers are the host (SFR_TXF# on the main page or on that FIFO's page
  alias) and the four cores (x16-x19). The enqueue side has a priority
  resolver: the host always takes priority, lower-numbered cores take priority
  over higher-numbered ones, and a contested core write halts until its turn
  comes up. So at most one value is enqueued per step.
* A host write to a full FIFO is dropped. A core write to a full FIFO halts
  until an entry is drained.
* Readers are the host (SFR_RXF#) and the cores. Dequeue requests that arrive
  in the same step all receive the head entry, and one entry is removed.
* A core read of an empty FIFO halts until a value appears. A host read of an
  empty FIFO "returns the last value".
* SFR_FIFO_CLR sets a FIFO's status to empty without clearing its contents.

The FIFO is modelled in steps. One step is one set of operations on one FIFO
that arrive together; consecutive steps are applied in order. A halted core
write or read does not complete in that step: the caller repeats it in a later
step, as the core would. The host is one APB master, so at most one host
operation arrives in a step. The documents leave four things open, so the
result of a step is a set of permitted outcomes, not one outcome. Named
constants hold each reading, so a different reading is a one-line change:

* ``SAME_STEP_PUSH_POP``: whether an operation sees the other operations of its
  own step. "before" means every operation sees the FIFO as the step found it
  (a full FIFO drops or halts a write even when a read drains it in that step;
  an empty FIFO halts a read even when a write fills it). "through" means a
  read frees space for the write and a write feeds the read. "any" permits both.
* ``CLEAR_ORDER``: a clear and core operations in one step. "before", "after",
  or "any".
* ``LAST_VALUE``: what "the last value" means. "dequeued" is the value the most
  recent dequeue returned; "stale" also permits any entry that a clear left
  in place, since the clear "does not clear the contents".
* After reset nothing has been dequeued, so a host read of the empty FIFO may
  return any value (``last`` is None).

An outcome outside the permitted set is a finding. The specification does not
model latency: the documents give none, so timing is the sweep's concern.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Iterable, Optional, Sequence

SAME_STEP_PUSH_POP = "any"
CLEAR_ORDER = "any"
LAST_VALUE = "stale"

NUM_FIFOS = 4
DEPTH = 8                  # "8-deep fifo"
LEVEL_BITS = 4             # SFR_FLEVEL fields are 4 bits wide
WORD_MASK = 0xFFFFFFFF
NUM_CORES = 4
# Highest priority first: "Host always takes priority", then lower-numbered cores.
SOURCES = ("host",) + tuple(f"core{i}" for i in range(NUM_CORES))
KINDS = ("push", "pop", "clear")
ORDER_POLICIES = ("any", "before", "through")
CLEAR_POLICIES = ("any", "before", "after")
LAST_POLICIES = ("dequeued", "stale")

HALT = "halt"              # a core read or write that did not complete
DROPPED = "dropped"        # a host write to a full FIFO


@dataclass(frozen=True)
class Op:
    """One operation on a FIFO: ``source`` pushes ``value``, pops, or (host only) clears."""

    source: str
    kind: str
    value: int = 0


@dataclass(frozen=True)
class State:
    """Entries oldest first; ``last`` = values a host read of the empty FIFO may return (None = any)."""

    entries: tuple[int, ...] = ()
    last: Optional[frozenset[int]] = None

    @property
    def level(self) -> int:
        return len(self.entries)


@dataclass(frozen=True)
class Outcome:
    """The FIFO after a step, what each read returned and what each write did.

    ``reads`` and ``writes`` are sorted (source, result) pairs. A read result is
    a value, ``HALT`` or None (the host read the empty FIFO after reset: any
    value). A write result is "enqueued", ``HALT`` or ``DROPPED``.
    """

    state: State
    reads: tuple[tuple[str, object], ...] = field(default=())
    writes: tuple[tuple[str, str], ...] = field(default=())


def priority(source: str) -> int:
    """Rank of a writer; 0 is the highest priority."""
    return SOURCES.index(source)


def check_ops(ops: Sequence[Op]) -> None:
    """Raise ValueError when ``ops`` cannot arrive together in one step."""
    seen: set[tuple[str, str]] = set()
    host = 0
    for op in ops:
        if op.source not in SOURCES:
            raise ValueError(f"unknown source {op.source!r}")
        if op.kind not in KINDS:
            raise ValueError(f"unknown kind {op.kind!r}")
        if op.kind == "clear" and op.source != "host":
            raise ValueError("only the host clears a FIFO")
        if not 0 <= op.value <= WORD_MASK:
            raise ValueError(f"value {op.value:#x} is not a 32-bit word")
        if (op.source, op.kind) in seen:
            raise ValueError(f"two {op.kind} operations from {op.source} in one step")
        seen.add((op.source, op.kind))
        host += op.source == "host"
    if host > 1:
        raise ValueError("the host is one APB master: one host operation per step")


def _check_state(state: State) -> None:
    if state.level > DEPTH:
        raise ValueError(f"{state.level} entries in an {DEPTH}-deep FIFO")
    if any(not 0 <= v <= WORD_MASK for v in state.entries):
        raise ValueError("entries must be 32-bit words")


def _transfer(state: State, ops: Sequence[Op], see_through: bool) -> Outcome:
    """Pushes and pops of one step (no clear), under one reading of the same step."""
    entries = list(state.entries)
    pushes = sorted((op for op in ops if op.kind == "push"), key=lambda op: priority(op.source))
    pops = sorted(op.source for op in ops if op.kind == "pop")
    writes: dict[str, str] = {op.source: HALT for op in pushes[1:]}  # contested writes halt
    winner = pushes[0] if pushes else None
    has_room = len(entries) < DEPTH or (see_through and bool(pops) and bool(entries))
    enqueued = None
    if winner is not None:
        if has_room:
            writes[winner.source] = "enqueued"
            enqueued = winner.value
        else:
            writes[winner.source] = DROPPED if winner.source == "host" else HALT
    if entries:
        head = entries.pop(0) if pops else None
    elif pops and see_through and enqueued is not None:
        head, enqueued = enqueued, None   # the read takes the value written in its own step
    else:
        head = None
    if enqueued is not None:
        entries.append(enqueued)
    last = state.last
    reads: dict[str, object] = {}
    if head is not None:
        reads = {s: head for s in pops}
        last = frozenset({head})
    else:
        for s in pops:
            reads[s] = HALT if s != "host" else None   # host value filled in by step()
    return Outcome(State(tuple(entries), last), tuple(sorted(reads.items())), tuple(sorted(writes.items())))


def _clear(state: State, last_policy: str) -> State:
    last = state.last
    if last_policy == "stale" and last is not None:
        last = last | frozenset(state.entries)
    return State((), last)


def _host_reads(outcome: Outcome, before: State) -> list[Outcome]:
    """Expand a host read of the empty FIFO into one outcome per permitted value."""
    if dict(outcome.reads).get("host", 0) is not None or before.last is None:
        return [outcome]
    expanded = []
    for value in sorted(before.last):
        reads = tuple((s, value if s == "host" else r) for s, r in outcome.reads)
        expanded.append(Outcome(outcome.state, reads, outcome.writes))
    return expanded


def step(state: State, ops: Iterable[Op], push_pop: str = SAME_STEP_PUSH_POP,
         clear_order: str = CLEAR_ORDER, last_policy: str = LAST_VALUE) -> frozenset[Outcome]:
    """All permitted outcomes of one step of ``ops`` on a FIFO in ``state``."""
    ops = list(ops)
    check_ops(ops)
    _check_state(state)
    if push_pop not in ORDER_POLICIES or clear_order not in CLEAR_POLICIES or last_policy not in LAST_POLICIES:
        raise ValueError("unknown policy")
    throughs = [False, True] if push_pop == "any" else [push_pop == "through"]
    clear = any(op.kind == "clear" for op in ops)
    rest = [op for op in ops if op.kind != "clear"]
    orders = (["before", "after"] if clear_order == "any" else [clear_order]) if clear else ["none"]
    found: set[Outcome] = set()
    for through, order in product(throughs, orders):
        start = _clear(state, last_policy) if order == "before" else state
        outcome = _transfer(start, rest, through)
        if order == "after":
            outcome = Outcome(_clear(outcome.state, last_policy), outcome.reads, outcome.writes)
        found.update(_host_reads(outcome, start))
    return frozenset(found)


def run(state: State, steps: Iterable[Iterable[Op]], **policy: str) -> frozenset[State]:
    """Every state permitted after applying ``steps`` in order."""
    states = {state}
    for ops in steps:
        ops = list(ops)
        states = {o.state for s in states for o in step(s, ops, **policy)}
    return frozenset(states)


def flevel_word(levels: Sequence[int]) -> int:
    """SFR_FLEVEL: the level of FIFO k in bits [4k+3:4k]."""
    if len(levels) != NUM_FIFOS or any(not 0 <= n <= DEPTH for n in levels):
        raise ValueError(f"need {NUM_FIFOS} levels in 0..{DEPTH}")
    return sum(n << (LEVEL_BITS * k) for k, n in enumerate(levels))


def flevel_fields(word: int) -> list[int]:
    """Split an SFR_FLEVEL word into the four FIFO levels."""
    mask = (1 << LEVEL_BITS) - 1
    return [(word >> (LEVEL_BITS * k)) & mask for k in range(NUM_FIFOS)]


def level_allowed(level: int) -> bool:
    """A level the documents permit: 0 to the depth."""
    return 0 <= level <= DEPTH
