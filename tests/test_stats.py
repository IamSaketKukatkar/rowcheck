import math

import pytest

from rowcheck.stats import chi2_homogeneity, chi2_sf, ks_pvalue, psi


def test_psi_is_zero_for_identical_shapes():
    assert psi([10, 20, 30], [100, 200, 300]) == pytest.approx(0.0, abs=1e-12)


def test_psi_known_value():
    # old 50/50, new 60/40: (0.6-0.5)ln(0.6/0.5) + (0.4-0.5)ln(0.4/0.5)
    expected = 0.1 * math.log(1.2) + (-0.1) * math.log(0.8)
    assert psi([50, 50], [60, 40]) == pytest.approx(expected)


def test_psi_survives_empty_bins_and_empty_sides():
    assert psi([100, 0], [50, 50]) > 0.25
    assert psi([0, 0], [1, 2]) == 0.0
    with pytest.raises(ValueError):
        psi([1], [1, 2])


def test_chi2_sf_matches_textbook_critical_values():
    assert chi2_sf(3.841, 1) == pytest.approx(0.05, abs=2e-4)
    assert chi2_sf(18.307, 10) == pytest.approx(0.05, abs=2e-4)
    assert chi2_sf(124.342, 100) == pytest.approx(0.05, abs=2e-4)
    assert chi2_sf(0, 3) == 1.0
    assert chi2_sf(1e6, 5) == 0.0


def test_ks_pvalue_matches_critical_value():
    # For large equal samples, D = 1.358 * sqrt(2/n) is the 5% critical value.
    n = 20_000
    d = 1.358 * math.sqrt(2 / n)
    assert ks_pvalue(d, n, n) == pytest.approx(0.05, abs=0.003)
    assert ks_pvalue(0.0, n, n) == 1.0
    assert ks_pvalue(0.5, n, n) < 1e-12


def test_chi2_homogeneity_same_and_different():
    stat, dof, p = chi2_homogeneity([500, 500], [1000, 1000])
    assert stat == pytest.approx(0.0) and dof == 1 and p == pytest.approx(1.0)
    stat, dof, p = chi2_homogeneity([900, 100, 0], [500, 500, 0])
    assert dof == 1 and p < 1e-6
    assert chi2_homogeneity([5], [9]) == (0.0, 0, 1.0)
