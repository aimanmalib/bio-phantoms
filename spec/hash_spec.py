"""Executable specification of the Keccak-f[1600] permutation in the hash engine.

This file is meant to be reused on its own. It has no dependencies outside the
Python standard library and imports nothing from the rest of this repository.

Everything below comes from NIST FIPS 202 (SHA-3 Standard, August 2015):
section 3.2 (the step mappings theta, rho, pi, chi and iota, and the round
constants from the rc(t) linear feedback shift register) and section 5.1 (the
pad10*1 rule), with the SHA3-256 sponge of section 6.1. The round constants and
rotation offsets are computed here from those definitions, not typed in.

State layout: 25 lanes of 64 bits, lane ``x + 5*y`` holding A[x, y] (FIPS 202
section 3.1.2). Bytes map to lanes little-endian, as in the standard.

``sha3_256`` must equal ``hashlib.sha3_256`` for every message: that is the
check that the permutation here is the standard one (tests/test_hash_spec.py).

The hash engine RTL takes its rotation offsets, pi destinations and round
constants from a parameter area of its RAM. ``rtl_tables`` derives those words
from the same definitions, in the layout the RTL reads (ADR 0039):
five words, one per x, each holding five 6-bit pi destinations in bits 59..30
(the destination of lane (x, y) is ``5*y' + x'`` with (x', y') = (y, 2x + 3y),
that is, the pi output is stored one transposed step) and five 6-bit rotation
offsets in bits 29..0, y = 0 in the high field; then the 24 round constants.
"""
from __future__ import annotations

MASK = (1 << 64) - 1
ROUNDS = 24
RATE_SHA3_256 = 136  # bytes: 1600 - 2*256 bits


def rot(v: int, n: int) -> int:
    n %= 64
    return ((v << n) | (v >> (64 - n))) & MASK if n else v


def rc_bit(t: int) -> int:
    """rc(t) of FIPS 202 Algorithm 5 (the 8-bit LFSR x^8 + x^6 + x^5 + x^4 + 1)."""
    if t % 255 == 0:
        return 1
    r = [1, 0, 0, 0, 0, 0, 0, 0]
    for _ in range(t % 255):
        r = [0] + r
        r[0] ^= r[8]
        r[4] ^= r[8]
        r[5] ^= r[8]
        r[6] ^= r[8]
        r = r[:8]
    return r[0]


def round_constant(ir: int) -> int:
    """RC of round ir (FIPS 202 Algorithm 6): bit 2^j - 1 is rc(j + 7*ir)."""
    rc = 0
    for j in range(7):
        rc |= rc_bit(j + 7 * ir) << ((1 << j) - 1)
    return rc


def rho_offsets() -> list[int]:
    """Rotation offset of each lane, index x + 5*y (FIPS 202 Algorithm 2)."""
    off = [0] * 25
    x, y = 1, 0
    for t in range(24):
        off[x + 5 * y] = ((t + 1) * (t + 2) // 2) % 64
        x, y = y, (2 * x + 3 * y) % 5
    return off


RC = [round_constant(i) for i in range(ROUNDS)]
RHO = rho_offsets()


def keccak_round(a: list[int], ir: int) -> list[int]:
    c = [a[x] ^ a[x + 5] ^ a[x + 10] ^ a[x + 15] ^ a[x + 20] for x in range(5)]
    d = [c[(x - 1) % 5] ^ rot(c[(x + 1) % 5], 1) for x in range(5)]
    a = [a[i] ^ d[i % 5] for i in range(25)]                       # theta
    b = [0] * 25
    for x in range(5):
        for y in range(5):
            b[y + 5 * ((2 * x + 3 * y) % 5)] = rot(a[x + 5 * y], RHO[x + 5 * y])  # rho, pi
    a = [b[i] ^ (~b[(i % 5 + 1) % 5 + 5 * (i // 5)] & b[(i % 5 + 2) % 5 + 5 * (i // 5)] & MASK)
         for i in range(25)]                                       # chi
    a[0] ^= RC[ir]                                                 # iota
    return a


def keccak_f(state: list[int]) -> list[int]:
    """Keccak-f[1600] on 25 lanes; returns a new list."""
    if len(state) != 25:
        raise ValueError("the state has 25 lanes")
    a = list(state)
    for ir in range(ROUNDS):
        a = keccak_round(a, ir)
    return a


def pad(msg: bytes, rate: int, suffix: int) -> bytes:
    """Domain suffix then pad10*1 (FIPS 202 section 5.1 and Table 6)."""
    p = bytearray(msg) + bytes([suffix])
    p += bytes(-len(p) % rate)
    p[-1] |= 0x80
    return bytes(p)


def sha3_256(msg: bytes) -> bytes:
    rate = RATE_SHA3_256
    a = [0] * 25
    data = pad(msg, rate, 0x06)
    for off in range(0, len(data), rate):
        block = data[off:off + rate]
        for i in range(rate // 8):
            a[i] ^= int.from_bytes(block[8 * i:8 * i + 8], "little")
        a = keccak_f(a)
    return b"".join(a[i].to_bytes(8, "little") for i in range(4))


def pi_destination(x: int, y: int) -> int:
    """Where the RTL stores the rho/pi output of lane (x, y): 5*y' + x' transposed."""
    return 5 * y + (2 * x + 3 * y) % 5


def rtl_tables() -> list[int]:
    """The 5 + 24 parameter words the RTL reads (see the module docstring)."""
    words = []
    for x in range(5):
        w = 0
        for y in range(5):
            w |= pi_destination(x, y) << (54 - 6 * y)
            w |= RHO[x + 5 * y] << (24 - 6 * y)
        words.append(w)
    return words + RC


def words32_high_first(state: list[int]) -> list[int]:
    """The state as 32-bit words, high half of each lane first."""
    return [w for lane in state for w in ((lane >> 32) & 0xFFFFFFFF, lane & 0xFFFFFFFF)]
