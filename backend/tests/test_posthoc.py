"""Post hoc analyses requested by the peer review (label Amendment 4, clearance Amendment 27).

Descriptive only: none changes a pre-registered result.
"""
import json
import math
import os

import pytest

from benchmark import metrics, posthoc
from benchmark.external import score as sc
from benchmark.external.curation import screening


def test_sign_flip_lives_in_metrics_and_the_scorer_uses_the_same_function():
    assert sc.sign_flip_p is metrics.sign_flip_p
    assert metrics.sign_flip_p([0.1, 0.2, 0.3]) == pytest.approx(2 / 8)


def test_a_tied_drug_does_not_change_the_sign_flip_p():
    assert metrics.sign_flip_p([0.1, 0.2, 0.3, 0.0]) == pytest.approx(metrics.sign_flip_p([0.1, 0.2, 0.3]))


def test_t_interval_matches_scipy():
    from scipy import stats
    xs = [-0.2, -0.1, 0.05, -0.3, 0.0]
    mean, lo, hi = metrics.t_interval(xs)
    ref = stats.t.interval(0.95, len(xs) - 1, loc=sum(xs) / len(xs), scale=stats.sem(xs))
    assert mean == pytest.approx(sum(xs) / len(xs))
    assert (lo, hi) == pytest.approx(ref)


def test_replay_cap_can_be_lifted_for_a_sensitivity_analysis():
    def obs(pna):
        return {"pna_days": pna, "ga_weeks": 40}
    record = {"pediatric": [{"pmid": str(i), "decision": "include", "observations": [obs(10)]}
                            for i in range(3)]}
    assert len(screening.replay(record)) == 2                       # protocol cap: two studies
    assert len(screening.replay(record, per_stratum=999)) == 3


def test_small_sample_reads_drug_level_differences_as_ratios_and_counts_ties():
    d = {"a": math.log10(0.5), "b": math.log10(0.8), "c": 0.0}
    s = posthoc.small_sample(d)
    assert s["n_drugs"] == 3 and s["n_tied_drugs"] == 1
    assert s["ratio"] == pytest.approx(10 ** ((math.log10(0.5) + math.log10(0.8)) / 3))
    lo, hi = s["t_ci95_ratio"]
    assert lo < s["ratio"] < hi
    assert s["sign_flip_p"] == pytest.approx(metrics.sign_flip_p(list(d.values())))


def test_fe_override_changes_a_copy_and_leaves_the_dataset_alone():
    ds = {"gentamicin": {"drug": {"fe": {"value": 0.7, "quote": "q", "flags": []}}},
          "cefazolin": {"drug": {"fe": {"value": 0.8, "quote": "q", "flags": []}}}}
    out = posthoc.with_fe(ds, {"gentamicin": 1.0})
    assert out["gentamicin"]["drug"]["fe"]["value"] == 1.0
    assert ds["gentamicin"]["drug"]["fe"]["value"] == 0.7
    assert out["cefazolin"] == ds["cefazolin"]
    with pytest.raises(KeyError):
        posthoc.with_fe(ds, {"not_a_drug": 1.0})


def test_newborn_bias_is_drug_weighted_paedscale_afe_in_both_newborn_strata():
    rows = [{"drug": "a", "method": "paedscale", "stratum": "term_newborn", "fe": 2.0},
            {"drug": "a", "method": "paedscale", "stratum": "preterm_newborn", "fe": 2.0},
            {"drug": "b", "method": "paedscale", "stratum": "term_newborn", "fe": 0.5},
            {"drug": "b", "method": "paedscale", "stratum": "child", "fe": 9.0},
            {"drug": "b", "method": "allometry", "stratum": "term_newborn", "fe": 9.0}]
    nb = posthoc.newborn_bias(rows)
    assert nb["all"] == pytest.approx(1.0)
    assert nb["by_drug"] == pytest.approx({"a": 2.0, "b": 0.5})


COMMITTED = os.path.join(os.path.dirname(posthoc.__file__), "output", "results.json")


def test_h1_small_sample_on_the_committed_label_results():
    """The peer review's numbers: H1 sign-flip p 0.125, t-interval crossing 1."""
    with open(COMMITTED) as f:
        h1 = json.load(f)["hypotheses"]["H1"]
    s = posthoc.small_sample(h1["per_drug_mean_d"])
    assert s["n_drugs"] == 9 and s["n_tied_drugs"] == 3
    assert s["sign_flip_p"] == pytest.approx(0.125)
    assert s["t_ci95_ratio"][0] < 1 < s["t_ci95_ratio"][1]


def test_fe_one_applies_to_every_drug_whose_label_fe_is_a_24_hour_recovery():
    ds = {d: {"drug": {"fe": {"value": 0.7, "quote": q, "flags": []}}} for d, q in {
        "gentamicin": "about 70% is recoverable in the urine in 24 hours",
        "ceftazidime": "excreted unchanged by the kidneys over a 24-hour period",
        "cefoxitin": "excreted unchanged by the kidneys over a 6-hour period",
        "famotidine": "recovered in the urine as unchanged compound"}.items()}
    assert posthoc.fe_one_drugs(ds) == ["ceftazidime", "gentamicin"]


def test_the_original_coprimary_is_pair_weighted_as_first_written():
    rows = [{"drug": d, "band": b, "stratum": "child", "method": m, "fe": fe}
            for d, b, m, fe in [("a", 1, "paedscale", 1.0), ("a", 1, "allometry", 2.0),
                                ("a", 2, "paedscale", 1.0), ("a", 2, "allometry", 2.0),
                                ("b", 1, "paedscale", 2.0), ("b", 1, "allometry", 2.0)]]
    h = posthoc.pair_weighted_compare(rows, "paedscale", "allometry", n_boot=200)
    # three pairs: two favour PaedScale by log10(2), one tie -> mean over pairs, not over drugs
    assert h["mean_abs_log10_diff"] == pytest.approx(-2 * math.log10(2) / 3)
    assert h["n_pairs"] == 3 and h["n_clusters"] == 2 and h["weight"] == "pair"


def test_newborn_bias_without_ill_groups_is_also_given_on_the_same_drugs():
    rows = [{"drug": d, "method": "paedscale", "stratum": "term_newborn", "fe": fe, "flags": f}
            for d, fe, f in [("a", 2.0, ""), ("b", 4.0, "critically_ill")]]
    nb = posthoc.newborn_bias_by_illness(rows)
    assert nb["with_ill"]["all"] == pytest.approx(8 ** 0.5)                                   # (2·4)^(1/2)
    assert nb["without_ill"]["all"] == pytest.approx(2.0)
    assert nb["with_ill_same_drugs"]["all"] == pytest.approx(2.0)                             # drug b gone
