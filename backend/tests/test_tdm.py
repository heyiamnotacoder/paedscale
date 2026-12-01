"""Bayesian dose refinement from measured levels (engine/tdm.py, issue #18). Deterministic; no key.

Expected values are worked by hand from the one-compartment infusion equations (Sawchuk &
Zaske 1976) or come from simulated patients with known CL and V, never recomputed the way
the code does.

Run:  python3 -m pytest -q tests/test_tdm.py
"""

import math

import numpy as np
import pytest

from engine.target_concentration import target_concentration_regimen
from engine.tdm import (TDMInputError, map_fit, predict_concentrations, prior_variability,
                        refine_dose, sawchuk_zaske, simulate_levels)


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

SCHOOL_AGE = {"age_years": 6.0, "weight_kg": 20.0}
TERM_NEONATE = {"age_years": 0.0, "weight_kg": 3.2, "gestational_age_weeks": 39.0,
                "postnatal_age_weeks": 1.0}


def test_vancomycin_child_uses_le_2013_omegas():
    # Le 2013 Table 4: omega^2 CL 0.125, omega^2 V 0.031, sigma^2 (proportional) 0.0857.
    v = prior_variability("vancomycin", SCHOOL_AGE)
    # sqrt(0.125) = 0.3536, sqrt(0.031) = 0.1761, sqrt(0.0857) = 0.2927 (Table 3: 35%, 18%, 29%).
    assert v["omega_cl"] == pytest.approx(0.3536, abs=1e-4)
    assert v["omega_v"] == pytest.approx(0.1761, abs=1e-4)
    assert v["prop_cv"] == pytest.approx(0.2927, abs=1e-4)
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


VANC_CHILD = prior_variability("vancomycin", SCHOOL_AGE)
Q6H = [{"time_h": 6.0 * i, "dose_mg": 300.0, "infusion_h": 1.0} for i in range(12)]


def test_with_no_levels_the_posterior_is_the_prior():
    fit = map_fit(2.0, 14.0, VANC_CHILD, Q6H, [])
    assert fit["cl_l_h"] == pytest.approx(2.0)
    assert fit["vd_l"] == pytest.approx(14.0)
    # 90% interval of a log-normal prior: median × exp(±1.645 omega).
    # 2.0 × exp(±1.6449 × 0.35355) = 1.1172 and 3.5802 L/h.
    lo, hi = fit["cl_ci90"]
    assert lo == pytest.approx(1.1172, rel=1e-3)
    assert hi == pytest.approx(3.5802, rel=1e-3)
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
        if var["add_sd_mg_l"] == 0:   # proportional-only error, on the log scale
            logw += -0.5 * (math.log(lv["conc_mg_l"]) - np.log(pred)) ** 2 / var["prop_cv"] ** 2
        else:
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


# ---------------------------------------------------------------------------
# refine_dose: the whole refinement for one child (the /tdm seam)
# ---------------------------------------------------------------------------

# Adult PK as the target-concentration tests use it (test fixture, not a product table).
VANCO = dict(drug="vancomycin", cl_adult_l_h=4.2, vd_adult_l=49.0, fm={"renal_gfr": 0.95},
             target_metric="auc", adult_dose_mg_per_day=2000.0)
CHILD = {"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0}


def _refine(levels, doses=Q6H, prior=(2.0, 14.0), case=CHILD, **kw):
    return refine_dose(case=case, prior_cl_l_h=prior[0], prior_vd_l=prior[1],
                       prior_basis="test prior", doses=doses, levels=levels, **kw)


def test_no_levels_gives_back_the_starting_regimen():
    start = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0))
    pk = start["predicted_pk"]
    r = _refine([], prior=(pk["cl_l_h"], pk["vd_l"]))
    assert r["available"] is True
    assert r["individual"]["cl_l_h"] == pytest.approx(pk["cl_l_h"])
    assert r["individual"]["vd_l"] == pytest.approx(pk["vd_l"])
    assert r["refined"]["regimen"] == pytest.approx(start["regimen"])
    assert "pharmacist review" in r["label"].lower()


def test_a_drug_without_cited_variability_is_refused_with_the_reason():
    r = _refine([{"time_h": 71.9, "conc_mg_l": 9.0}], case={**CHILD, "drug": "amikacin"})
    assert r["available"] is False
    assert "cited" in r["reason"].lower() and r["individual"] is None


def test_sawchuk_zaske_matches_a_hand_worked_example():
    # Steady state, 100 mg over 0.5 h q12h, true k 0.2/h, V 10 L (CL 2 L/h).
    # Cmax = 100 × (1 − e^−0.1)/(1 − e^−2.4) = 10.4657 mg/L at 0.5 h.
    # Levels 1.5 h and 7.5 h after the dose start: 10.4657 e^−0.2 = 8.5686; 10.4657 e^−1.4 = 2.5808.
    doses = [{"time_h": 12.0 * i, "dose_mg": 100.0, "infusion_h": 0.5} for i in range(10)]
    sz = sawchuk_zaske(doses, [{"time_h": 109.5, "conc_mg_l": 8.5686},
                               {"time_h": 115.5, "conc_mg_l": 2.5808}])
    assert sz["k_per_h"] == pytest.approx(0.2, abs=1e-4)
    assert sz["peak_mg_l"] == pytest.approx(10.4657, abs=1e-3)
    assert sz["trough_mg_l"] == pytest.approx(10.4657 * math.exp(-0.2 * 11.5), abs=1e-3)
    assert sz["vd_l"] == pytest.approx(10.0, rel=1e-3)
    assert sz["cl_l_h"] == pytest.approx(2.0, rel=1e-3)


def test_sawchuk_zaske_needs_two_post_infusion_levels_in_one_interval():
    assert sawchuk_zaske(Q6H, [{"time_h": 71.9, "conc_mg_l": 9.0}]) is None
    assert sawchuk_zaske(Q6H, [{"time_h": 65.0, "conc_mg_l": 9.0},
                               {"time_h": 71.9, "conc_mg_l": 5.0}]) is None   # 65 h is the previous interval


@pytest.mark.parametrize("doses, levels, phrase", [
    (Q6H, [{"time_h": -1.0, "conc_mg_l": 5.0}], "before the first dose"),
    (Q6H, [{"time_h": 10.0, "conc_mg_l": 0.0}], "above zero"),
    (Q6H, [{"time_h": 10.0, "conc_mg_l": 5.0}, {"time_h": 8.0, "conc_mg_l": 6.0}], "order"),
    (list(reversed(Q6H)), [{"time_h": 10.0, "conc_mg_l": 5.0}], "order"),
    ([], [{"time_h": 10.0, "conc_mg_l": 5.0}], "at least one dose"),
    ([{"time_h": 0.0, "dose_mg": -5.0, "infusion_h": 1.0}], [], "dose"),
])
def test_impossible_inputs_are_refused_with_reasons(doses, levels, phrase):
    with pytest.raises(TDMInputError) as e:
        _refine(levels, doses=doses)
    assert any(phrase in r for r in e.value.reasons), e.value.reasons


def test_a_level_drawn_during_an_infusion_is_accepted_but_flagged():
    r = _refine([{"time_h": 66.5, "conc_mg_l": 20.0}])
    assert r["levels"][0]["during_infusion"] is True
    assert any("during" in w.lower() and "infusion" in w.lower() for w in r["alerts"])


def test_a_fit_far_from_the_prior_is_flagged():
    # The prior predicts a 17.2 mg/L trough on 300 mg q6h; two troughs of 80 mg/L imply a
    # clearance far below 2 L/h.
    r = _refine([{"time_h": 65.9, "conc_mg_l": 80.0}, {"time_h": 71.9, "conc_mg_l": 80.0}])
    assert r["individual"]["cl_l_h"] < 1.0
    assert any("2-fold" in a or "2×" in a for a in r["alerts"]), r["alerts"]


def test_sparse_data_far_from_the_prior_is_called_prior_sensitive():
    # One trough of 40 mg/L where 17.2 was predicted: the answer leans on the prior's width.
    sparse = _refine([{"time_h": 71.9, "conc_mg_l": 40.0}])
    assert sparse["sensitivity"]["prior_sensitive"] is True
    assert any("prior-sensitive" in w for w in sparse["warnings"])
    times = [66.0 + t for t in (1.0, 1.5, 2.5, 3.5, 4.5, 5.9)]
    obs = simulate_levels(2.0, 14.0, VANC_CHILD, Q6H, times, seed=3)
    rich = _refine([{"time_h": t, "conc_mg_l": c} for t, c in zip(times, obs)])
    assert rich["sensitivity"]["prior_sensitive"] is False


def test_refined_regimen_carries_its_probability_of_target_attainment():
    times = [66.0 + t for t in (1.0, 3.0, 5.9)]
    obs = simulate_levels(1.2, 14.0, VANC_CHILD, Q6H, times, seed=4)
    r = _refine([{"time_h": t, "conc_mg_l": c} for t, c in zip(times, obs)])
    assert 0.0 <= r["current"]["pta"] <= 1.0
    # The child clears less than predicted: the current 300 mg q6h overshoots the AUC window,
    # and the refined regimen (aimed at the centre of 400-600) is more likely on target.
    assert r["current"]["exposure"]["auc24_mg_h_l"] > 600
    assert r["refined"]["pta"] > r["current"]["pta"]
    assert r["refined"]["regimen"]["daily_dose_mg"] < 1200.0


def test_refinement_is_deterministic():
    levels = [{"time_h": 67.0, "conc_mg_l": 30.0}, {"time_h": 71.9, "conc_mg_l": 9.0}]
    assert _refine(levels) == _refine(levels)


@pytest.mark.parametrize("weeks, band", [(10.0, "infant_le_3mo"), (16.0, "over_3mo")])
def test_vancomycin_variability_switches_at_three_months(weeks, band):
    case = {"age_years": 0.0, "weight_kg": 5.0, "gestational_age_weeks": 40.0,
            "postnatal_age_weeks": weeks}
    assert prior_variability("vancomycin", case)["age_band"] == band


def test_every_result_carries_the_source_and_its_caveats():
    r = _refine([{"time_h": 71.9, "conc_mg_l": 12.0}])
    assert "23340565" in r["variability"]["source"]
    assert r["variability"]["caveats"]
    assert any(w.startswith("Assumption:") and "covariates" in w for w in r["warnings"])


def test_sawchuk_zaske_in_the_first_interval_has_no_drug_before_the_dose():
    # First dose of a q12h course: 100 mg over 0.5 h, true k 0.2/h, V 10 L.
    # Cmax = 100 × (1 − e^−0.1) = 9.5163 mg/L; levels 1.5 h and 7.5 h: 7.7913 and 2.3467.
    doses = [{"time_h": 0.0, "dose_mg": 100.0, "infusion_h": 0.5},
             {"time_h": 12.0, "dose_mg": 100.0, "infusion_h": 0.5}]
    sz = sawchuk_zaske(doses, [{"time_h": 1.5, "conc_mg_l": 7.7913},
                               {"time_h": 7.5, "conc_mg_l": 2.3467}])
    assert sz["vd_l"] == pytest.approx(10.0, rel=1e-3)
    assert sz["cl_l_h"] == pytest.approx(2.0, rel=1e-3)


@pytest.mark.parametrize("case", [
    {"drug": "vancomycin", "weight_kg": 70.0, "age_years": 40.0},   # Le 2013 studied to 21 y
    {"drug": "gentamicin", "weight_kg": 70.0, "age_years": 30.0},
])
def test_an_adult_outside_the_studied_population_is_refused(case):
    r = _refine([{"time_h": 71.9, "conc_mg_l": 9.0}], case=case)
    assert r["available"] is False and "studied" in r["reason"]


def test_an_age_limit_the_source_does_not_state_is_called_paedscales_choice():
    # Llanos-Paez 2020 reports no upper age; the 18-year limit is PaedScale's, and says so.
    r = _refine([{"time_h": 71.9, "conc_mg_l": 9.0}],
                case={"drug": "gentamicin", "weight_kg": 70.0, "age_years": 30.0})
    assert "PaedScale" in r["reason"] and "no upper age" in r["reason"]


@pytest.mark.parametrize("extra, phrase", [
    ({"interval_h": -6.0}, "Interval"),
    ({"aim": 900.0}, "window"),
])
def test_a_bad_interval_or_aim_is_an_input_error(extra, phrase):
    with pytest.raises(TDMInputError) as e:
        _refine([{"time_h": 71.9, "conc_mg_l": 9.0}], **extra)
    assert any(phrase in r for r in e.value.reasons), e.value.reasons


def test_entries_that_are_not_records_are_input_errors():
    with pytest.raises(TDMInputError):
        _refine([5.0])


def test_a_refined_regimen_above_the_toxic_bound_is_withheld():
    # Low clearance → the refined daily dose stays far above 1 mg/kg/day.
    r = _refine([{"time_h": 71.9, "conc_mg_l": 12.0}],
                case={**CHILD, "toxic_dose_mg_per_kg_per_day": 1.0})
    assert r["refined"]["blocked"] is True
    assert r["refined"]["regimen"] is None and r["refined"]["pta"] is None
    assert r["alerts"][0].startswith("SAFETY STOP")
    # The solver's notes describe the withheld dose, so they are dropped with it.
    assert r["refined"]["warnings"] == []
    assert not any("swing" in w for w in r["warnings"])


@pytest.mark.parametrize("drug, case, phrase", [
    # Frymoyer 2014: 0.5-6.3 kg; a 9 kg infant under 3 months is outside it.
    ("vancomycin", {"age_years": 0.2, "weight_kg": 9.0}, "weight"),
    # Fuchs 2014: GA 24-42 weeks.
    ("gentamicin", {"age_years": 0.0, "weight_kg": 0.6, "gestational_age_weeks": 23.0,
                    "postnatal_age_weeks": 1.0}, "gestational age"),
    # Fuchs 2014: postnatal age 0-94 days.
    ("gentamicin", {"age_years": 0.0, "weight_kg": 1.5, "gestational_age_weeks": 25.0,
                    "postnatal_age_weeks": 15.0}, "postnatal age"),
])
def test_a_neonate_outside_the_studied_range_is_refused(drug, case, phrase):
    assert prior_variability(drug, case) is not None   # the band exists; the range does not fit
    r = _refine([{"time_h": 71.9, "conc_mg_l": 9.0}], case={**case, "drug": drug})
    assert r["available"] is False and phrase in r["reason"] and "studied" in r["reason"]


def test_refined_regimen_below_effective_or_above_adult_dose_is_flagged():
    r = _refine([{"time_h": 71.9, "conc_mg_l": 12.0}],
                case={**CHILD, "effective_dose_mg_per_kg_per_day": 500.0,
                      "adult_dose_mg_per_day": 10.0})
    assert any("BELOW the minimum effective" in a for a in r["alerts"])
    assert any("adult reference daily dose" in a for a in r["alerts"])


def test_pta_matches_the_share_of_posterior_children_on_target():
    # With no levels the posterior is the prior: the AUC24 of a regimen with daily dose D is
    # D / CL, log-normal around D / 2.0 with SD 0.3536. For 1000 mg/day (AUC median 500), the
    # window 400-600 holds P(ln(400/500)/0.3536 < Z < ln(600/500)/0.3536)
    # = Φ(0.5156) − Φ(−0.6311) = 0.6969 − 0.2640 = 0.4329. Tolerance: one percentage point
    # (the grid's resolution; the page shows whole percent).
    r = _refine([], doses=[{"time_h": 0.0, "dose_mg": 250.0, "infusion_h": 1.0},
                           {"time_h": 6.0, "dose_mg": 250.0, "infusion_h": 1.0}])
    assert r["current"]["pta"] == pytest.approx(0.4329, abs=0.01)
