"""Small-memory summaries of a stream, written from scratch.

* :class:`HyperLogLog` estimates how many different values were seen.
* :class:`DDSketch` estimates quantiles (median, p95, ...) of numbers.
* :class:`HeavyHitters` keeps the most frequent values (Misra-Gries).

All three use a fixed amount of memory no matter how long the stream is, and
all three can be merged, so two halves of a file give the same answer as the
whole file.
"""

from __future__ import annotations

import math
from hashlib import blake2b


def hash64(value: str) -> int:
    """A stable 64-bit hash of a string (the same on every run and machine)."""
    data = value.encode("utf-8", "surrogatepass")
    return int.from_bytes(blake2b(data, digest_size=8).digest(), "big")


class HyperLogLog:
    """Count distinct values in about 16 KB (Flajolet et al., 2007).

    The hash of each value is split in two: the first ``p`` bits pick one of
    ``m = 2**p`` registers, and the register remembers the longest run of
    leading zero bits seen in the rest. Long runs are rare, so the registers
    tell us roughly how many different hashes went past.

    The final estimate uses Ertl's improved estimator (2017), which needs no
    lookup tables and has no jump between the "small" and "large" ranges.
    """

    def __init__(self, p: int = 14) -> None:
        if not 4 <= p <= 18:
            raise ValueError("p must be between 4 and 18")
        self.p = p
        self.m = 1 << p
        self._q = 64 - p
        self._mask = (1 << self._q) - 1
        self.registers = bytearray(self.m)

    @property
    def standard_error(self) -> float:
        """The typical relative error, 1.04 / sqrt(m) from the paper."""
        return 1.04 / math.sqrt(self.m)

    def add(self, value: str) -> None:
        self.add_hash(hash64(value))

    def add_hash(self, h: int) -> None:
        index = h >> self._q
        rest = h & self._mask
        # rank = position of the first 1 bit in the remaining q bits (1-based);
        # q + 1 when they are all zero.
        rank = self._q - rest.bit_length() + 1
        if rank > self.registers[index]:
            self.registers[index] = rank

    def merge(self, other: HyperLogLog) -> None:
        if other.p != self.p:
            raise ValueError("cannot merge sketches with different precision")
        mine, theirs = self.registers, other.registers
        for i in range(self.m):
            if theirs[i] > mine[i]:
                mine[i] = theirs[i]

    def count(self) -> int:
        """Estimated number of distinct values added so far."""
        q, m = self._q, self.m
        histogram = [0] * (q + 2)
        for r in self.registers:
            histogram[r] += 1
        z = m * _tau(1.0 - histogram[q + 1] / m)
        for k in range(q, 0, -1):
            z = 0.5 * (z + histogram[k])
        z += m * _sigma(histogram[0] / m)
        if z == 0 or math.isinf(z):
            return 0
        alpha_inf = 0.5 / math.log(2)
        return round(alpha_inf * m * m / z)


def _sigma(x: float) -> float:
    if x == 1.0:
        return math.inf
    y, z = 1.0, x
    while True:
        x *= x
        previous = z
        z += x * y
        y += y
        if z == previous:
            return z


def _tau(x: float) -> float:
    if x in (0.0, 1.0):
        return 0.0
    y, z = 1.0, 1.0 - x
    while True:
        x = math.sqrt(x)
        previous = z
        y *= 0.5
        z -= (1.0 - x) ** 2 * y
        if z == previous:
            return z / 3.0


class DDSketch:
    """Quantiles with a relative-error guarantee (Masson, Rim and Lee, 2019).

    Numbers are put in buckets whose edges grow by a constant factor
    ``gamma = (1 + alpha) / (1 - alpha)``. Bucket ``i`` holds values in
    ``(gamma**(i-1), gamma**i]``, so reporting the middle of a bucket is never
    more than ``alpha`` (1% by default) away from any value in it, in relative
    terms. Negative numbers get a mirror-image set of buckets and zero has its
    own counter.

    If more than ``max_bins`` buckets are in use the ones closest to zero are
    merged, which only hurts the accuracy of the smallest magnitudes.
    """

    MIN_POSITIVE = 1e-12

    def __init__(self, alpha: float = 0.01, max_bins: int = 2048) -> None:
        if not 0 < alpha < 1:
            raise ValueError("alpha must be between 0 and 1")
        if max_bins < 8:
            raise ValueError("max_bins must be at least 8")
        self.alpha = alpha
        self.max_bins = max_bins
        self.gamma = (1 + alpha) / (1 - alpha)
        self._log_gamma = math.log(self.gamma)
        self.positive: dict[int, float] = {}
        self.negative: dict[int, float] = {}
        self.zero = 0.0
        self.count = 0.0
        self.min = math.inf
        self.max = -math.inf
        self.collapsed = False

    def _index(self, magnitude: float) -> int:
        return math.ceil(math.log(magnitude) / self._log_gamma)

    def _value(self, index: int) -> float:
        # Middle of the bucket in the relative sense: 2 * gamma**i / (gamma + 1).
        return 2.0 * self.gamma**index / (self.gamma + 1.0)

    def add(self, x: float, weight: float = 1) -> None:
        if x > self.MIN_POSITIVE:
            i = self._index(x)
            self.positive[i] = self.positive.get(i, 0) + weight
        elif x < -self.MIN_POSITIVE:
            i = self._index(-x)
            self.negative[i] = self.negative.get(i, 0) + weight
        else:
            self.zero += weight
        self.count += weight
        if x < self.min:
            self.min = x
        if x > self.max:
            self.max = x

    def compact(self) -> None:
        """Keep at most ``max_bins`` buckets by merging those nearest to zero."""
        while len(self.positive) + len(self.negative) > self.max_bins:
            store = self.positive if len(self.positive) >= len(self.negative) else self.negative
            extra = len(self.positive) + len(self.negative) - self.max_bins
            keys = sorted(store)
            keep = keys[extra]
            for k in keys[:extra]:
                store[keep] += store.pop(k)
            self.collapsed = True

    def merge(self, other: DDSketch) -> None:
        if other.alpha != self.alpha:
            raise ValueError("cannot merge sketches with different accuracy")
        for i, c in other.positive.items():
            self.positive[i] = self.positive.get(i, 0) + c
        for i, c in other.negative.items():
            self.negative[i] = self.negative.get(i, 0) + c
        self.zero += other.zero
        self.count += other.count
        self.min = min(self.min, other.min)
        self.max = max(self.max, other.max)
        self.compact()

    def buckets(self) -> list[tuple[tuple[int, int], float, float]]:
        """Buckets in increasing order of value as ``(key, value, count)``.

        ``key`` sorts the same way as the values and is identical for two
        sketches with the same ``alpha``, so two sketches can be compared
        bucket by bucket.
        """
        out: list[tuple[tuple[int, int], float, float]] = []
        for i in sorted(self.negative, reverse=True):
            out.append(((-1, -i), -self._value(i), self.negative[i]))
        if self.zero:
            out.append(((0, 0), 0.0, self.zero))
        for i in sorted(self.positive):
            out.append(((1, i), self._value(i), self.positive[i]))
        return out

    def key(self, x: float) -> tuple[int, int]:
        """The bucket key a value falls into."""
        if x > self.MIN_POSITIVE:
            return (1, self._index(x))
        if x < -self.MIN_POSITIVE:
            return (-1, -self._index(-x))
        return (0, 0)

    def quantile(self, q: float) -> float | None:
        """The value below which a fraction ``q`` of the data lies."""
        if not 0 <= q <= 1:
            raise ValueError("q must be between 0 and 1")
        if self.count == 0:
            return None
        rank = q * (self.count - 1)
        seen = 0.0
        value = self.max
        for _key, v, c in self.buckets():
            seen += c
            if seen > rank:
                value = v
                break
        return min(max(value, self.min), self.max)

    def count_le(self, x: float) -> float:
        """How many values fall in the bucket of ``x`` or a lower one."""
        target = self.key(x)
        total = 0.0
        for key, _v, c in self.buckets():
            if key > target:
                break
            total += c
        return total


class HeavyHitters:
    """The most frequent values of a stream in bounded memory (Misra-Gries).

    Counts are kept in a plain dictionary. When it grows past ``2 * k``
    entries, the count of the (k+1)-th largest entry is subtracted from every
    entry and entries that drop to zero or below are removed. Every reported
    count is therefore a lower bound, and the true count is at most
    ``count + self.error``.
    """

    def __init__(self, k: int = 1000) -> None:
        if k < 1:
            raise ValueError("k must be at least 1")
        self.k = k
        self.counts: dict[str, int] = {}
        self.error = 0

    def add(self, value: str, weight: int = 1) -> None:
        counts = self.counts
        counts[value] = counts.get(value, 0) + weight
        if len(counts) > 2 * self.k:
            self._prune()

    def _prune(self) -> None:
        ordered = sorted(self.counts.values(), reverse=True)
        cut = ordered[self.k]
        self.error += cut
        self.counts = {v: c - cut for v, c in self.counts.items() if c > cut}

    def top(self, n: int) -> list[tuple[str, int]]:
        return sorted(self.counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
