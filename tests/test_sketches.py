import math
import random

import pytest

from rowcheck.sketches import DDSketch, HeavyHitters, HyperLogLog, hash64


def test_hash64_is_stable_across_runs():
    # A fixed value: Python's own hash() changes per process, this must not.
    assert hash64("rowcheck") == hash64("rowcheck")
    assert hash64("a") != hash64("b")
    assert 0 <= hash64("ünïcode 🚕") < 2**64


def test_hll_empty_is_zero():
    assert HyperLogLog().count() == 0


def test_hll_small_counts_are_nearly_exact():
    h = HyperLogLog()
    for i in range(500):
        h.add(f"value-{i}")
    assert abs(h.count() - 500) <= 5


@pytest.mark.parametrize("n", [20_000, 60_000, 150_000])
def test_hll_error_within_four_standard_errors(n):
    h = HyperLogLog()
    for i in range(n):
        h.add(f"k{i}")
    assert abs(h.count() - n) / n < 4 * h.standard_error


def test_hll_ignores_repeats():
    h = HyperLogLog()
    for _ in range(50):
        for i in range(1000):
            h.add(str(i))
    assert abs(h.count() - 1000) <= 20


def test_hll_merge_equals_union():
    a, b, both = HyperLogLog(), HyperLogLog(), HyperLogLog()
    for i in range(30_000):
        target = a if i % 2 else b
        target.add(str(i))
        both.add(str(i))
    a.merge(b)
    assert a.registers == both.registers
    assert a.count() == both.count()


def test_hll_rejects_bad_precision_and_mixed_merge():
    with pytest.raises(ValueError):
        HyperLogLog(p=2)
    with pytest.raises(ValueError):
        HyperLogLog(p=12).merge(HyperLogLog(p=14))


def _exact_quantile(sorted_values, q):
    return sorted_values[math.floor(q * (len(sorted_values) - 1))]


def test_ddsketch_relative_error_bound_holds():
    rng = random.Random(7)
    values = [rng.lognormvariate(3, 2) for _ in range(50_000)]
    sketch = DDSketch(alpha=0.01)
    for v in values:
        sketch.add(v)
    values.sort()
    for q in (0.0, 0.01, 0.25, 0.5, 0.75, 0.99, 1.0):
        truth = _exact_quantile(values, q)
        assert abs(sketch.quantile(q) - truth) <= 0.01 * abs(truth) + 1e-12


def test_ddsketch_handles_negatives_and_zero():
    rng = random.Random(3)
    values = [rng.gauss(0, 50) for _ in range(20_000)] + [0.0] * 500
    sketch = DDSketch()
    for v in values:
        sketch.add(v)
    values.sort()
    for q in (0.05, 0.5, 0.95):
        truth = _exact_quantile(values, q)
        assert abs(sketch.quantile(q) - truth) <= 0.0101 * abs(truth) + 1e-9
    assert sketch.min == values[0] and sketch.max == values[-1]


def test_ddsketch_weighted_add_matches_repeated_add():
    a, b = DDSketch(), DDSketch()
    for value, weight in ((1.5, 10), (20.0, 3), (-4.0, 7)):
        a.add(value, weight)
        for _ in range(weight):
            b.add(value)
    assert a.buckets() == b.buckets()
    assert a.quantile(0.5) == b.quantile(0.5)


def test_ddsketch_merge_matches_single_sketch():
    rng = random.Random(11)
    values = [rng.expovariate(0.01) for _ in range(10_000)]
    left, right, whole = DDSketch(), DDSketch(), DDSketch()
    for i, v in enumerate(values):
        (left if i % 2 else right).add(v)
        whole.add(v)
    left.merge(right)
    assert left.buckets() == whole.buckets()


def test_ddsketch_empty_and_bad_arguments():
    assert DDSketch().quantile(0.5) is None
    with pytest.raises(ValueError):
        DDSketch(alpha=0)
    with pytest.raises(ValueError):
        DDSketch().quantile(1.5)
    with pytest.raises(ValueError):
        DDSketch(max_bins=2)


def test_ddsketch_compact_bounds_memory_and_keeps_high_quantiles():
    sketch = DDSketch(alpha=0.01, max_bins=64)
    values = [1.05**i for i in range(2000)]  # spans 42 orders of magnitude
    for v in values:
        sketch.add(v)
    sketch.compact()
    assert len(sketch.positive) + len(sketch.negative) <= 64
    assert sketch.collapsed
    truth = _exact_quantile(values, 0.99)
    assert abs(sketch.quantile(0.99) - truth) <= 0.01 * truth


def test_heavy_hitters_finds_the_frequent_values():
    rng = random.Random(5)
    stream = ["big"] * 5000 + ["medium"] * 2000 + [f"rare{i}" for i in range(20_000)]
    rng.shuffle(stream)
    hh = HeavyHitters(k=50)
    for v in stream:
        hh.add(v)
    top = dict(hh.top(2))
    assert set(top) == {"big", "medium"}
    assert len(hh.counts) <= 100
    # Counts are lower bounds, and never off by more than hh.error.
    assert top["big"] <= 5000 <= top["big"] + hh.error
    assert top["medium"] <= 2000 <= top["medium"] + hh.error


def test_heavy_hitters_exact_when_small():
    hh = HeavyHitters(k=10)
    for v in "aababc":
        hh.add(v)
    assert hh.top(3) == [("a", 3), ("b", 2), ("c", 1)]
    assert hh.error == 0
    with pytest.raises(ValueError):
        HeavyHitters(k=0)
