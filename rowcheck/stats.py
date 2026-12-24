"""The statistics behind ``rowcheck diff``, with no third-party libraries.

* Population stability index (PSI): one number for "how far did the shape of
  this column move".
* Two-sample Kolmogorov-Smirnov test for numbers.
* Chi-square test of homogeneity for categories.
"""

from __future__ import annotations

import math

PSI_FLOOR = 1e-4


def psi(old: list[float], new: list[float]) -> float:
    """Population stability index between two lists of bin counts.

    ``sum((new% - old%) * ln(new% / old%))`` over the bins. A bin that is
    empty on one side would make the logarithm blow up, so each share is
    raised to at least 0.01%.
    """
    if len(old) != len(new):
        raise ValueError("both sides need the same bins")
    total_old, total_new = sum(old), sum(new)
    if total_old <= 0 or total_new <= 0:
        return 0.0
    value = 0.0
    for a, b in zip(old, new, strict=True):
        p = max(a / total_old, PSI_FLOOR)
        q = max(b / total_new, PSI_FLOOR)
        value += (q - p) * math.log(q / p)
    return value


def ks_pvalue(d: float, n: float, m: float) -> float:
    """Asymptotic p-value of the two-sample KS statistic ``d``.

    Uses the Kolmogorov distribution with the usual small-sample correction
    (Stephens, 1970): ``lambda = (sqrt(ne) + 0.12 + 0.11 / sqrt(ne)) * d``
    where ``ne = n * m / (n + m)``.
    """
    if n <= 0 or m <= 0:
        return 1.0
    root = math.sqrt(n * m / (n + m))
    lam = (root + 0.12 + 0.11 / root) * d
    if lam < 0.2:
        return 1.0
    total = 0.0
    for j in range(1, 101):
        term = 2.0 * (-1) ** (j - 1) * math.exp(-2.0 * j * j * lam * lam)
        total += term
        if abs(term) < 1e-12:
            break
    return min(max(total, 0.0), 1.0)


def chi2_sf(x: float, dof: int) -> float:
    """P(chi-square with ``dof`` degrees of freedom > x)."""
    if dof <= 0:
        return 1.0
    if x <= 0:
        return 1.0
    return _gamma_q(dof / 2.0, x / 2.0)


def _gamma_q(a: float, x: float) -> float:
    """Regularised upper incomplete gamma function Q(a, x)."""
    log_prefix = -x + a * math.log(x) - math.lgamma(a)
    if log_prefix < -745:
        return 0.0 if x > a else 1.0
    prefix = math.exp(log_prefix)
    if x < a + 1.0:
        # Series for P(a, x); Q = 1 - P.
        term = 1.0 / a
        total = term
        n = a
        for _ in range(10_000):
            n += 1.0
            term *= x / n
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return min(max(1.0 - prefix * total, 0.0), 1.0)
    # Continued fraction for Q(a, x) (modified Lentz).
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return min(max(prefix * h, 0.0), 1.0)


def chi2_homogeneity(old: list[float], new: list[float]) -> tuple[float, int, float]:
    """Chi-square test that two count vectors come from the same distribution.

    Returns ``(statistic, degrees_of_freedom, p_value)``. Categories that are
    empty on both sides are ignored.
    """
    pairs = [(a, b) for a, b in zip(old, new, strict=True) if a + b > 0]
    total_old = sum(a for a, _ in pairs)
    total_new = sum(b for _, b in pairs)
    grand = total_old + total_new
    if len(pairs) < 2 or total_old == 0 or total_new == 0:
        return 0.0, 0, 1.0
    stat = 0.0
    for a, b in pairs:
        row = a + b
        expected_old = row * total_old / grand
        expected_new = row * total_new / grand
        stat += (a - expected_old) ** 2 / expected_old + (b - expected_new) ** 2 / expected_new
    dof = len(pairs) - 1
    return stat, dof, chi2_sf(stat, dof)
