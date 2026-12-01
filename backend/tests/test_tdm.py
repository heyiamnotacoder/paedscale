"""Bayesian dose refinement from measured levels (engine/tdm.py, issue #18). Deterministic; no key.

Expected values are worked by hand from the one-compartment infusion equations (Sawchuk &
Zaske 1976) or come from simulated patients with known CL and V, never recomputed the way
the code does.

Run:  python3 -m pytest -q tests/test_tdm.py
"""

import math

import pytest

from engine.tdm import predict_concentrations


def test_single_infusion_rises_during_and_decays_after():
    # 1000 mg over 1 h, CL 5 L/h, V 50 L → k 0.1/h, rate/CL = 200 mg/L.
    # t = 0.5 h: 200 × (1 − e^−0.05) = 9.754 mg/L.
    # t = 3 h:   200 × (1 − e^−0.1) × e^−0.2 = 15.583 mg/L.
    doses = [{"time_h": 0.0, "dose_mg": 1000.0, "infusion_h": 1.0}]
    c = predict_concentrations(5.0, 50.0, doses, [0.0, 0.5, 3.0])
    assert c[0] == pytest.approx(0.0)
    assert c[1] == pytest.approx(9.754, abs=1e-3)
    assert c[2] == pytest.approx(15.583, abs=1e-3)


def test_superposition_reaches_the_closed_form_steady_state():
    # 500 mg over 1 h every 12 h, CL 4 L/h, V 40 L → k 0.1/h, rate/CL 125 mg/L.
    # Steady-state peak = 125 × (1 − e^−0.1)/(1 − e^−1.2) = 17.022 mg/L;
    # trough = peak × e^−1.1 = 5.666 mg/L. After 20 doses superposition must match.
    doses = [{"time_h": 12.0 * i, "dose_mg": 500.0, "infusion_h": 1.0} for i in range(20)]
    start = 12.0 * 19
    peak, trough = predict_concentrations(4.0, 40.0, doses, [start + 1.0, start + 12.0])
    assert peak == pytest.approx(17.022, abs=1e-3)
    assert trough == pytest.approx(5.666, abs=1e-3)


# ---------------------------------------------------------------------------
# Cited prior variability (omega, sigma) per drug and age band
# ---------------------------------------------------------------------------
from engine.tdm import prior_variability  # noqa: E402

SCHOOL_AGE = {"age_years": 6.0, "weight_kg": 20.0}
TERM_NEONATE = {"age_years": 0.0, "weight_kg": 3.2, "gestational_age_weeks": 39.0,
                "postnatal_age_weeks": 1.0}


def test_vancomycin_child_uses_le_2013_omegas():
    # Le 2013 Table 4: omega^2 CL 0.125, omega^2 V 0.031, sigma^2 (proportional) 0.0857.
    v = prior_variability("vancomycin", SCHOOL_AGE)
    assert v["omega_cl"] == pytest.approx(math.sqrt(0.125))
    assert v["omega_v"] == pytest.approx(math.sqrt(0.031))
    assert v["prop_cv"] == pytest.approx(math.sqrt(0.0857))
    assert v["add_sd_mg_l"] == 0.0
    assert "23340565" in v["source"]


def test_vancomycin_neonate_uses_frymoyer_2014_omegas():
    # Frymoyer 2014 model as restated by Stockmann 2015: CL 21.6%, V 10.9%, prop 20.5%, add 1.3.
    v = prior_variability("Vancomycin", TERM_NEONATE)
    assert (v["omega_cl"], v["omega_v"], v["prop_cv"], v["add_sd_mg_l"]) == (0.216, 0.109, 0.205, 1.3)
    assert "25998107" in v["source"] and "25136027" in v["source"]


def test_gentamicin_bands_use_neonatal_and_pediatric_models():
    neo = prior_variability("gentamicin", TERM_NEONATE)
    assert (neo["omega_cl"], neo["omega_v"], neo["prop_cv"], neo["add_sd_mg_l"]) == (0.28, 0.18, 0.18, 0.10)
    assert "24938850" in neo["source"]
    child = prior_variability("gentamicin", SCHOOL_AGE)
    assert (child["omega_cl"], child["omega_v"], child["prop_cv"], child["add_sd_mg_l"]) == (
        0.165, 0.26, 0.293, 0.05)
    assert "31712209" in child["source"]


def test_drug_without_cited_variability_is_refused():
    assert prior_variability("amikacin", SCHOOL_AGE) is None
    assert prior_variability("tobramycin", TERM_NEONATE) is None
    assert prior_variability("midazolam", SCHOOL_AGE) is None


# ---------------------------------------------------------------------------
# MAP fit
# ---------------------------------------------------------------------------
import numpy as np  # noqa: E402

from engine.tdm import map_fit, simulate_levels  # noqa: E402

VANC_CHILD = prior_variability("vancomycin", SCHOOL_AGE)
Q6H = [{"time_h": 6.0 * i, "dose_mg": 300.0, "infusion_h": 1.0} for i in range(12)]


def test_with_no_levels_the_posterior_is_the_prior():
    fit = map_fit(2.0, 14.0, VANC_CHILD, Q6H, [])
    assert fit["cl_l_h"] == pytest.approx(2.0)
    assert fit["vd_l"] == pytest.approx(14.0)
    # 90% interval of a log-normal prior: median × exp(±1.645 omega).
    lo, hi = fit["cl_ci90"]
    assert lo == pytest.approx(2.0 * math.exp(-1.6449 * math.sqrt(0.125)), rel=1e-3)
    assert hi == pytest.approx(2.0 * math.exp(1.6449 * math.sqrt(0.125)), rel=1e-3)
    assert fit["shrinkage_cl"] == pytest.approx(1.0, abs=1e-3)


def _simulated_children(n, seed):
    """Children whose true CL and V are drawn around the prior with the cited omegas."""
    rng = np.random.default_rng(seed)
    return [(2.0 * math.exp(rng.normal(0, VANC_CHILD["omega_cl"])),
             14.0 * math.exp(rng.normal(0, VANC_CHILD["omega_v"]))) for _ in range(n)]


def test_rich_sampling_recovers_clearance_and_volume():
    # Six levels across the last interval at steady state, cited residual noise.
    times = [66.0 + t for t in (1.0, 1.5, 2.5, 3.5, 4.5, 5.9)]
    cl_err, v_err = [], []
    for i, (cl, v) in enumerate(_simulated_children(200, seed=11)):
        obs = simulate_levels(cl, v, VANC_CHILD, Q6H, times, seed=i)
        fit = map_fit(2.0, 14.0, VANC_CHILD, Q6H,
                      [{"time_h": t, "conc_mg_l": c} for t, c in zip(times, obs)])
        cl_err.append(abs(fit["cl_l_h"] / cl - 1))
        v_err.append(abs(fit["vd_l"] / v - 1))
    assert np.median(cl_err) < 0.10
    assert np.median(v_err) < 0.10


def test_one_trough_moves_clearance_toward_the_truth():
    """A single trough carries cited residual noise (29%) close to the prior spread (35%), so
    for a child whose true CL is near the prediction it can move the estimate either way.
    Where the prediction is off by more than one omega (the children TDM is for), > 90% must
    move closer, and over all children the median clearance error must fall."""
    prior_err, fit_err = [], []
    for i, (cl, v) in enumerate(_simulated_children(300, seed=12)):
        [obs] = simulate_levels(cl, v, VANC_CHILD, Q6H, [71.9], seed=1000 + i)
        fit = map_fit(2.0, 14.0, VANC_CHILD, Q6H, [{"time_h": 71.9, "conc_mg_l": obs}])
        prior_err.append(abs(math.log(2.0 / cl)))
        fit_err.append(abs(math.log(fit["cl_l_h"] / cl)))
    far = [f < p for p, f in zip(prior_err, fit_err) if p > VANC_CHILD["omega_cl"]]
    assert len(far) > 50
    assert sum(far) / len(far) > 0.90
    assert np.median(fit_err) < 0.75 * np.median(prior_err)


def _importance_quantiles(prior_cl, prior_vd, var, doses, levels, n=40000, seed=5):
    """Brute-force posterior 5th/95th percentiles of CL: prior draws weighted by likelihood."""
    rng = np.random.default_rng(seed)
    cls = prior_cl * np.exp(rng.normal(0, var["omega_cl"], n))
    vds = prior_vd * np.exp(rng.normal(0, var["omega_v"], n))
    logw = np.zeros(n)
    for lv in levels:
        pred = np.array([predict_concentrations(c, v, doses, [lv["time_h"]])[0]
                         for c, v in zip(cls, vds)])
        s2 = (var["prop_cv"] * pred) ** 2 + var["add_sd_mg_l"] ** 2
        logw += -0.5 * (lv["conc_mg_l"] - pred) ** 2 / s2 - 0.5 * np.log(s2)
    w = np.exp(logw - logw.max())
    order = np.argsort(cls)
    cdf = np.cumsum(w[order]) / w.sum()
    return cls[order][np.searchsorted(cdf, 0.05)], cls[order][np.searchsorted(cdf, 0.95)]


@pytest.mark.parametrize("levels", [
    [{"time_h": 71.9, "conc_mg_l": 14.0}],                                      # one trough
    [{"time_h": 67.0, "conc_mg_l": 30.0}, {"time_h": 71.9, "conc_mg_l": 9.0}],  # peak + trough
])
def test_credible_interval_agrees_with_importance_sampling(levels):
    # Tolerance: each 90% bound within 3% of the brute-force posterior percentile (a symmetric
    # Laplace interval was 12% off for one trough, so the interval is integrated on a grid).
    fit = map_fit(2.0, 14.0, VANC_CHILD, Q6H, levels)
    lo, hi = _importance_quantiles(2.0, 14.0, VANC_CHILD, Q6H, levels)
    assert fit["cl_ci90"][0] == pytest.approx(lo, rel=0.03)
    assert fit["cl_ci90"][1] == pytest.approx(hi, rel=0.03)


def test_fit_is_deterministic():
    levels = [{"time_h": 67.0, "conc_mg_l": 30.0}, {"time_h": 71.9, "conc_mg_l": 9.0}]
    assert map_fit(2.0, 14.0, VANC_CHILD, Q6H, levels) == map_fit(2.0, 14.0, VANC_CHILD, Q6H, levels)
