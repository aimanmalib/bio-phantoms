"""Executable specification of the BIO event register (the event aggregator).

This file is meant to be reused on its own. It has no dependencies outside the
Python standard library and imports nothing from the rest of this repository.

The BIO block has one 32-bit event register shared by the four cores and the
host. Everything below comes from the Baochip-1x documentation
(``docs/src/ch02-00-bio-overview.md``: the core register list, the
SFR_EVENT_SET / SFR_EVENT_CLR / SFR_EVENT_STATUS, SFR_ELEVEL / SFR_ETYPE,
SFR_IRQMASK_n and SFR_DMAREQ_MAP descriptions), not from the RTL:

* Bits [23:0] are free-form flags. A writer sets bits by writing ``1`` to the
  set port and clears bits by writing ``1`` to the clear port. Writers are the
  host (the main register page and the four FIFO page aliases), each core
  (x28 set, x29 clear) and system event sources routed through the DMA request
  map, which only set.
* Bits [31:24] are FIFO level flags configured by the host. Writes to them are
  ignored. FIFO k has trigger slots 2k and 2k+1; slot s drives bit 24+s and is
  true when the FIFO level is less than, equal to or greater than the slot
  constant, for each comparison enabled in SFR_ETYPE.
* A mapped system event source is level sensitive: while it is high, its event
  bit is set again on every step, so a clear of that bit does not stick.
* A core read of x30 waits while ``(x27 & events) == 0`` and returns the
  unmasked event register. SFR_EVENT_STATUS returns the same register.
* Interrupt line n is raised while ``(SFR_IRQMASK_n & events) != 0``.
* System event sources are "muxed 8:1 down to each event bit"; the documents do
  not say which eight, so ``dma_event_bit`` takes the consecutive grouping
  (sources 8b..8b+7 drive bit b). That one reading is checked against the RTL
  generate block by the tests.

The register is modelled in steps. One step is one set of writes that arrive
together; consecutive steps are applied in order. The documents do not say what
happens when writes arrive together, so the result of a step is a set of
permitted values, not one value. Two named constants hold that reading, so a
different reading of the documents is a one-line change:

* ``CONCURRENT_WRITES_MERGE``: every writer may set or clear any free bit, and
  no document mentions a priority between writers, so writes that arrive in the
  same step are all applied (True). With False, any one writer's mask in a step
  may be the one that takes effect, so a bit written by some writers but not all
  may keep its old value.
* ``SAME_STEP_SET_CLEAR``: a bit that is set and cleared in the same step is not
  described. "any" permits both values; "hold", "set" and "clear" each permit
  one outcome.

An outcome outside the permitted set is a finding. The specification does not
model latency: the documents give none, so timing is the sweep's concern.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

CONCURRENT_WRITES_MERGE = True
SAME_STEP_SET_CLEAR = "any"

FREE_BITS = 24
FREE_MASK = (1 << FREE_BITS) - 1
FIFO_FLAG_BASE = 24
NUM_CORES = 4
NUM_FIFOS = 4
SLOTS_PER_FIFO = 2
FIFO_DEPTH = 8            # entries per FIFO; a level is 0..8
SLOT_CONST_MAX = 15       # SFR_ELEVEL fields are 4 bits wide
DMA_SOURCES = 192         # "up to 192 event sources"
DMA_SOURCES_PER_BIT = 8   # "muxed 8:1 down to each event bit"
EVMAP_REGS = DMA_SOURCES // 32

SOURCES = ("host",) + tuple(f"core{i}" for i in range(NUM_CORES)) + ("dma",)
OPS = ("set", "clear")
SET_CLEAR_POLICIES = ("any", "hold", "set", "clear")


@dataclass(frozen=True)
class Write:
    """One write of ``mask`` to the set or clear port by ``source`` (see SOURCES)."""

    source: str
    op: str
    mask: int

    def __post_init__(self) -> None:
        if self.source not in SOURCES:
            raise ValueError(f"unknown source {self.source!r}")
        if self.op not in OPS:
            raise ValueError(f"unknown op {self.op!r}")
        if self.source == "dma" and self.op != "set":
            raise ValueError("system event sources only set bits")
        if not 0 <= self.mask <= 0xFFFFFFFF:
            raise ValueError("mask is a 32-bit value")


@dataclass(frozen=True)
class Permitted:
    """Permitted values of the free bits [23:0], one independent choice per bit.

    ``may1`` has a bit set where the bit may be 1; ``may0`` where it may be 0.
    Every bit is in at least one of the two masks.
    """

    may1: int
    may0: int

    @classmethod
    def exactly(cls, value: int) -> "Permitted":
        value &= FREE_MASK
        return cls(value, ~value & FREE_MASK)

    def allows(self, value: int) -> bool:
        value &= FREE_MASK
        return (value & ~self.may1) == 0 and (~value & FREE_MASK & ~self.may0) == 0

    @property
    def fixed(self) -> bool:
        return (self.may1 & self.may0) == 0

    @property
    def value(self) -> int:
        """The single permitted value; only meaningful when ``fixed``."""
        if not self.fixed:
            raise ValueError("more than one value is permitted")
        return self.may1


def _check_policy(merge: bool, set_clear: str) -> None:
    if set_clear not in SET_CLEAR_POLICIES:
        raise ValueError(f"unknown set/clear policy {set_clear!r}")
    if not isinstance(merge, bool):
        raise ValueError("merge is a bool")


def _op_masks(writes: Sequence[Write], op: str, merge: bool) -> tuple[int, int]:
    """(bits that are written for certain, bits that may or may not be written)."""
    masks = [w.mask & FREE_MASK for w in writes if w.op == op]
    union = 0
    common = FREE_MASK if masks else 0
    for m in masks:
        union |= m
        common &= m
    if merge or len(masks) <= 1:
        return union, 0
    return common, union & ~common


def step(before: Permitted | int, writes: Iterable[Write], *,
         merge: bool | None = None, set_clear: str | None = None) -> Permitted:
    """Permitted free bits after one step of writes that arrive together."""
    merge = CONCURRENT_WRITES_MERGE if merge is None else merge
    set_clear = SAME_STEP_SET_CLEAR if set_clear is None else set_clear
    _check_policy(merge, set_clear)
    if isinstance(before, int):
        before = Permitted.exactly(before)
    writes = list(writes)
    # Level-sensitive system events win against any clear of the same bit.
    dma = 0
    for w in writes:
        if w.source == "dma":
            dma |= w.mask & FREE_MASK
    sets, maybe_sets = _op_masks([w for w in writes if w.source != "dma"], "set", merge)
    sets |= dma
    maybe_sets &= ~dma
    clears, maybe_clears = _op_masks(writes, "clear", merge)
    clears &= ~dma
    maybe_clears &= ~dma

    may1, may0 = before.may1, before.may0
    out1 = out0 = 0
    for bit in range(FREE_BITS):
        b = 1 << bit
        old = {v for v, m in ((1, may1), (0, may0)) if m & b}
        if dma & b:
            vals = {1}
        else:
            s = {True} if sets & b else ({True, False} if maybe_sets & b else {False})
            c = {True} if clears & b else ({True, False} if maybe_clears & b else {False})
            vals = set()
            for s_on in s:
                for c_on in c:
                    vals |= _bit_outcome(old, s_on, c_on, set_clear)
        if 1 in vals:
            out1 |= b
        if 0 in vals:
            out0 |= b
    return Permitted(out1, out0)


def _bit_outcome(old: set[int], s_on: bool, c_on: bool, set_clear: str) -> set[int]:
    if s_on and c_on:
        return {"any": {0, 1}, "hold": old, "set": {1}, "clear": {0}}[set_clear]
    if s_on:
        return {1}
    if c_on:
        return {0}
    return old


def run(start: int, steps: Iterable[Iterable[Write]], **policy) -> Permitted:
    """Permitted free bits after applying ``steps`` in order from ``start``."""
    state: Permitted | int = start
    for writes in steps:
        state = step(state, writes, **policy)
    return state if isinstance(state, Permitted) else Permitted.exactly(state)


@dataclass(frozen=True)
class Slot:
    """One FIFO trigger slot: SFR_ELEVEL constant and SFR_ETYPE enables."""

    const: int = 0
    lt: bool = False
    eq: bool = False
    gt: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.const <= SLOT_CONST_MAX:
            raise ValueError("slot constant is 4 bits")


def slot_bit(fifo: int, slot: int) -> int:
    """Event register bit driven by trigger slot ``slot`` (0 or 1) of FIFO ``fifo``."""
    if not (0 <= fifo < NUM_FIFOS and 0 <= slot < SLOTS_PER_FIFO):
        raise ValueError("no such FIFO slot")
    return FIFO_FLAG_BASE + SLOTS_PER_FIFO * fifo + slot


def fifo_flags(levels: Sequence[int], slots: Sequence[Slot]) -> int:
    """Bits [31:24] of the event register for FIFO ``levels`` and the 8 ``slots``."""
    if len(levels) != NUM_FIFOS or len(slots) != NUM_FIFOS * SLOTS_PER_FIFO:
        raise ValueError("need 4 levels and 8 slots")
    flags = 0
    for k, level in enumerate(levels):
        if not 0 <= level <= FIFO_DEPTH:
            raise ValueError(f"FIFO level {level} out of range")
        for s in range(SLOTS_PER_FIFO):
            slot = slots[SLOTS_PER_FIFO * k + s]
            hit = (slot.lt and level < slot.const) or (slot.eq and level == slot.const) \
                or (slot.gt and level > slot.const)
            if hit:
                flags |= 1 << slot_bit(k, s)
    return flags


def etype_word(slots: Sequence[Slot]) -> int:
    """SFR_ETYPE value for ``slots``: LT mask [7:0], EQ mask [15:8], GT mask [23:16]."""
    word = 0
    for i, slot in enumerate(slots):
        word |= (slot.lt << i) | (slot.eq << (8 + i)) | (slot.gt << (16 + i))
    return word


def elevel_word(slots: Sequence[Slot]) -> int:
    """SFR_ELEVEL value for ``slots``: slot i constant in bits [4i+3:4i]."""
    return sum(slot.const << (4 * i) for i, slot in enumerate(slots))


def register(free: int, flags: int) -> int:
    """Full 32-bit event register from free bits and FIFO flags."""
    return (free & FREE_MASK) | (flags & ~FREE_MASK & 0xFFFFFFFF)


def x30_waits(x27: int, events: int) -> bool:
    """Whether a core read of x30 is permitted to wait (documented condition)."""
    return (x27 & events) == 0


def x30_value(events: int) -> int:
    """Value a completed x30 read returns: the unmasked event register."""
    return events & 0xFFFFFFFF


def irq_raised(irqmask: int, events: int) -> bool:
    """Whether interrupt line n is raised for SFR_IRQMASK_n = ``irqmask``."""
    return (irqmask & events) != 0


def dma_event_bit(source: int) -> int:
    """Free event bit set by system event source ``source`` (8 sources per bit)."""
    if not 0 <= source < DMA_SOURCES:
        raise ValueError("no such event source")
    return source // DMA_SOURCES_PER_BIT


def evmap_position(source: int) -> tuple[int, int]:
    """(EVMAP register index, bit) that enables ``source``; register order is reversed."""
    if not 0 <= source < DMA_SOURCES:
        raise ValueError("no such event source")
    return EVMAP_REGS - 1 - source // 32, source % 32
