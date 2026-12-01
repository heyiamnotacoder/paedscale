"""AIIMS prospective validation (issue #19): predictive-performance metrics.

Expected values are worked by hand from the definitions in docs/prospective/sap.md.
"""

import pytest

from prospective.metrics import cluster_bootstrap, fold_error_summary

# Fold errors 2, 0.5, 1, 1.25: log10 = .30103, -.30103, 0, .09691
FOLD = [2.0, 0.5, 1.0, 1.25]


def test_afe_aafe_and_shares_within_bands_by_hand():
    s = fold_error_summary(FOLD)
    assert s["n"] == 4
    assert s["afe"] == pytest.approx(1.05737, abs=1e-5)     # 10^(0.09691/4)
    assert s["aafe"] == pytest.approx(1.49535, abs=1e-5)    # 10^(0.69897/4)
    assert s["within_0_67_1_5"] == 0.5                      # 1 and 1.25
    assert s["within_0_8_1_25"] == 0.5                      # 1 and 1.25 (edges count)


def test_the_band_edges_count_as_within():
    s = fold_error_summary([0.67, 1.5, 0.8, 1.25])
    assert s["within_0_67_1_5"] == 1.0 and s["within_0_8_1_25"] == 0.5


def test_an_empty_set_has_no_numbers():
    s = fold_error_summary([])
    assert s["n"] == 0 and s["afe"] is None and s["within_0_67_1_5"] is None


def share_within(rows):
    return {"share": fold_error_summary([r["fold_error"] for r in rows])["within_0_67_1_5"]}


def test_the_bootstrap_resamples_patients_not_levels():
    # Patient A has three levels, all outside the band; patient B one level inside it.
    rows = [{"cluster": "A", "fold_error": 2.0}] * 3 + [{"cluster": "B", "fold_error": 1.0}]
    boot = cluster_bootstrap(rows, share_within, n_boot=300, seed=7)
    # Two patients drawn with replacement: AA -> 0, AB -> 1/4, BB -> 1. A level-wise
    # bootstrap would also give 1/2 or 3/4.
    assert {r["share"] for r in boot["replicates"]} <= {0.0, 0.25, 1.0}
    assert boot["ci95"]["share"] == (0.0, 1.0)


def test_the_bootstrap_is_reproducible_with_its_seed():
    rows = [{"cluster": c, "fold_error": f} for c, f in zip("ABCDE", [0.6, 0.9, 1.1, 1.4, 2.0])]
    a = cluster_bootstrap(rows, share_within, n_boot=200, seed=1)
    b = cluster_bootstrap(rows, share_within, n_boot=200, seed=1)
    assert a == b
    lo, hi = a["ci95"]["share"]
    assert lo <= share_within(rows)["share"] <= hi
