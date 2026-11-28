"""Target-concentration dosing (engine/target_concentration.py). Deterministic; no key.

Expected values are worked by hand from the one-compartment intermittent-infusion
equations (Sawchuk & Zaske 1976), not recomputed the way the code does.

Run:  python3 -m pytest -q tests/test_target_concentration.py
"""

import pytest

from engine.target_concentration import TARGETS, solve_regimen


def test_auc_target_sets_the_daily_dose_from_clearance():
    # Vancomycin AUC24 window 400–600, aimed at its centre 500 mg·h/L.
    # CL 2 L/h → daily dose = 500 × 2 = 1000 mg; q6h → 250 mg per dose.
    r = solve_regimen(cl_l_h=2.0, vd_l=14.0, weight_kg=20.0,
                      target=TARGETS["vancomycin_auc24"], interval_h=6.0)
    assert r["regimen"]["daily_dose_mg"] == pytest.approx(1000.0)
    assert r["regimen"]["dose_mg"] == pytest.approx(250.0)
    assert r["regimen"]["daily_dose_mg_per_kg"] == pytest.approx(50.0)
    assert r["predicted_exposure"]["auc24_mg_h_l"] == pytest.approx(500.0)
    assert r["target_attained"] is True


def test_peak_target_solves_the_dose_from_the_infusion_equation():
    # Gentamicin neonatal window: peak 8–12 mg/L (aim 10), trough ≤1 mg/L.
    # CL 0.5 L/h, V 2 L → k 0.25/h; 30-min infusion q24h.
    # Dose = 10 × 0.5 × 0.5 × (1 − e^−6) / (1 − e^−0.125) = 21.22 mg.
    # Trough = 10 × e^(−0.25 × 23.5) = 0.028 mg/L.
    r = solve_regimen(cl_l_h=0.5, vd_l=2.0, weight_kg=3.0,
                      target=TARGETS["gentamicin_neonate"], interval_h=24.0)
    assert r["regimen"]["dose_mg"] == pytest.approx(21.22, abs=0.01)
    assert r["regimen"]["infusion_h"] == 0.5
    assert r["predicted_exposure"]["peak_mg_l"] == pytest.approx(10.0)
    assert r["predicted_exposure"]["trough_mg_l"] == pytest.approx(0.0281, abs=1e-4)
    assert r["target_attained"] is True


def test_interval_is_extended_until_the_trough_target_is_met():
    # CL 0.1 L/h, V 1.5 L → k 0.0667/h. Interval needed for peak 10 → trough 1:
    # τ = 0.5 + ln(10/1)/k = 35.04 h → next allowed interval is 36 h.
    # Dose at q36h = 10 × 0.1 × 0.5 × (1 − e^(−k·36)) / (1 − e^(−k·0.5)) = 13.87 mg.
    r = solve_regimen(cl_l_h=0.1, vd_l=1.5, weight_kg=2.5, target=TARGETS["gentamicin_neonate"])
    assert r["regimen"]["interval_h"] == 36.0
    assert r["regimen"]["dose_mg"] == pytest.approx(13.87, abs=0.01)
    assert r["predicted_exposure"]["trough_mg_l"] == pytest.approx(0.938, abs=1e-3)
    assert r["target_attained"] is True
    assert r["warnings"] == []


def test_unreachable_trough_takes_the_longest_interval_and_says_so():
    # CL 0.02 L/h, V 1.5 L → k 0.0133/h: trough 1 needs τ ≈ 173 h, beyond q48h.
    r = solve_regimen(cl_l_h=0.02, vd_l=1.5, weight_kg=2.5, target=TARGETS["gentamicin_neonate"])
    assert r["regimen"]["interval_h"] == 48.0
    assert r["target_attained"] is False
    assert any("trough" in w.lower() and "48" in w for w in r["warnings"]), r["warnings"]


def test_auc_target_picks_the_shortest_interval_not_shorter_than_the_half_life():
    # CL 0.3 L/h, V 2.4 L → t½ = ln2 × 8 = 5.55 h → q6h. Slower: V 4 L → t½ 9.24 h → q12h.
    fast = solve_regimen(cl_l_h=0.3, vd_l=2.4, weight_kg=4.0, target=TARGETS["vancomycin_auc24"])
    slow = solve_regimen(cl_l_h=0.3, vd_l=4.0, weight_kg=4.0, target=TARGETS["vancomycin_auc24"])
    assert fast["regimen"]["interval_h"] == 6.0
    assert slow["regimen"]["interval_h"] == 12.0
    # Daily dose does not depend on the interval for an AUC target: 500 × 0.3 = 150 mg.
    assert slow["regimen"]["daily_dose_mg"] == pytest.approx(150.0)


# --- target_concentration_regimen: the engine-composed seam --------------------------------
from engine.pk_engine import compute_pediatric_dose
from engine.target_concentration import target_concentration_regimen

VANCO = dict(drug="vancomycin", cl_adult_l_h=4.2, vd_adult_l=49.0, fm={"renal_gfr": 0.95},
             target_metric="auc", adult_dose_mg_per_day=2000.0)
GENTA = dict(drug="gentamicin", cl_adult_l_h=5.4, vd_adult_l=17.5, fm={"renal_gfr": 1.0},
             target_metric="cmax", adult_dose_mg_per_day=350.0)


def test_regimen_uses_the_engine_clearance_and_carries_the_decision_support_label():
    case = dict(VANCO, weight_kg=20.0, age_years=6.0)
    cl = compute_pediatric_dose(**case).cl_child_l_h
    r = target_concentration_regimen(case)
    assert r["available"] is True and r["blocked"] is False
    assert r["target_id"] == "vancomycin_auc24"
    assert r["regimen"]["daily_dose_mg"] == pytest.approx(500.0 * cl)
    assert "DECISION SUPPORT ONLY" in r["label"] and "TDM" in r["label"]
    assert "PMID 32191793" in r["target"]["source"]


def test_gentamicin_target_follows_the_neonatal_period():
    neonate = target_concentration_regimen(dict(GENTA, weight_kg=3.2, postnatal_age_weeks=1.0,
                                                gestational_age_weeks=39.0))
    child = target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0))
    assert neonate["target_id"] == "gentamicin_neonate"
    assert child["target_id"] == "gentamicin_child"


def test_a_drug_without_a_cited_target_abstains():
    r = target_concentration_regimen(dict(VANCO, drug="cefazolin", weight_kg=20.0, age_years=6.0))
    assert r["available"] is False and r["regimen"] is None
    assert "no cited" in r["reason"].lower()


def test_a_target_for_another_drug_or_age_group_is_refused():
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0),
                                     target_id="gentamicin_child")
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0),
                                     target_id="gentamicin_neonate")


def test_a_blocked_engine_case_gives_no_regimen():
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0, fm={}))
    assert r["blocked"] is True and r["regimen"] is None
    assert r["block_reason"].startswith("SAFETY STOP")


def test_peak_target_on_adult_scaled_volume_warns_that_the_dose_is_likely_low():
    r = target_concentration_regimen(dict(GENTA, weight_kg=3.2, postnatal_age_weeks=1.0,
                                          gestational_age_weeks=39.0))
    assert r["predicted_pk"]["vd_basis"].startswith("adult")
    assert any("volume" in w.lower() and "PMID 19271781" in w for w in r["warnings"]), r["warnings"]


def test_a_cited_pediatric_volume_replaces_the_adult_scaled_one():
    # 0.5 L/kg × 3.2 kg = 1.6 L
    r = target_concentration_regimen(
        dict(GENTA, weight_kg=3.2, postnatal_age_weeks=1.0, gestational_age_weeks=39.0),
        vd_l_per_kg=0.5, vd_source="Example neonatal popPK, PMID 12345678")
    assert r["predicted_pk"]["vd_l"] == pytest.approx(1.6)
    assert "PMID 12345678" in r["predicted_pk"]["vd_basis"]
    assert not any("PMID 19271781" in w for w in r["warnings"])


def test_an_uncited_pediatric_volume_is_refused():
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0), vd_l_per_kg=0.3)


def test_exposure_band_at_the_chosen_regimen_reflects_maturation_uncertainty():
    neo = target_concentration_regimen(dict(VANCO, weight_kg=3.5, pma_weeks=42.0,
                                            postnatal_age_weeks=2.0))
    teen = target_concentration_regimen(dict(VANCO, weight_kg=50.0, age_years=14.0))
    band = neo["exposure_band"]["auc24_mg_h_l"]
    assert neo["exposure_band"]["level"] == 0.90
    assert band["p05"] < 500.0 < band["p95"] and band["p95"] / band["p05"] > 1.10, band
    t = teen["exposure_band"]["auc24_mg_h_l"]
    assert t["p95"] / t["p05"] < 1.02, t
    # Higher clearance → lower trough, so the band order is preserved for every metric.
    tr = neo["exposure_band"]["trough_mg_l"]
    assert tr["p05"] < neo["predicted_exposure"]["trough_mg_l"] < tr["p95"]


def test_a_regimen_above_the_toxic_bound_is_a_hard_stop():
    # No adult reference dose, so the engine solves no label-matched dose to check: the
    # bound must be applied to the target regimen itself.
    case = dict(VANCO, weight_kg=20.0, age_years=6.0, adult_dose_mg_per_day=None,
                toxic_dose_mg_per_kg_per_day=10.0)
    assert compute_pediatric_dose(**case).blocked is False
    r = target_concentration_regimen(case)
    assert r["blocked"] is True and r["regimen"] is None
    assert "TOXIC" in r["block_reason"] and "target regimen" in r["block_reason"]


def test_a_regimen_above_the_adult_daily_dose_is_flagged():
    # A 70 kg adult-sized teen with adult CL 4.2 L/h needs ~2000 mg/day for AUC 500;
    # against a 1000 mg/day adult reference that is a 2× excess.
    case = dict(VANCO, weight_kg=70.0, age_years=17.0, adult_dose_mg_per_day=1000.0)
    r = target_concentration_regimen(case)
    assert any("adult" in w.lower() and "daily dose" in w.lower() for w in r["warnings"]), r["warnings"]


def test_renal_impairment_lowers_the_target_regimen_through_clearance():
    # fm renal 0.95: halving renal function leaves 0.95 × 0.5 + 0.05 = 0.525 of clearance.
    base = dict(VANCO, weight_kg=20.0, age_years=6.0)
    normal = target_concentration_regimen(base)
    half = target_concentration_regimen(dict(base, renal_function_fraction=0.5))
    ratio = half["regimen"]["daily_dose_mg"] / normal["regimen"]["daily_dose_mg"]
    assert ratio == pytest.approx(0.525, rel=1e-3)  # renal MF at 6 yr is ~1, not exactly 1
