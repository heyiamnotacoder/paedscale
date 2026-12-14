"""Target-concentration dosing (engine/target_concentration.py). Deterministic; no key.

Expected values are worked by hand from the one-compartment intermittent-infusion
equations (Sawchuk & Zaske 1976), not recomputed the way the code does.

Run:  python3 -m pytest -q tests/test_target_concentration.py
"""

import pytest

from engine.pk_engine import compute_pediatric_dose
from engine.target_concentration import TARGETS, solve_regimen, target_concentration_regimen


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


def test_auc_target_picks_the_longest_interval_that_keeps_the_swing_within_two_fold():
    # Peak/trough swing = 2^((τ − T)/t½), so ≤ 2-fold needs τ ≤ T + t½ (1-h infusion).
    # CL 0.3 L/h, V 2.4 L → t½ 5.55 h → τ ≤ 6.55 → q6h. V 4 L → t½ 9.24 h → τ ≤ 10.24 → q8h.
    fast = solve_regimen(cl_l_h=0.3, vd_l=2.4, weight_kg=4.0, target=TARGETS["vancomycin_auc24"])
    slow = solve_regimen(cl_l_h=0.3, vd_l=4.0, weight_kg=4.0, target=TARGETS["vancomycin_auc24"])
    assert fast["regimen"]["interval_h"] == 6.0
    assert slow["regimen"]["interval_h"] == 8.0
    # Daily dose does not depend on the interval for an AUC target: 500 × 0.3 = 150 mg.
    assert slow["regimen"]["daily_dose_mg"] == pytest.approx(150.0)


# --- target_concentration_regimen: the engine-composed seam --------------------------------

VANCO = dict(drug="vancomycin", cl_adult_l_h=4.2, vd_adult_l=49.0, fm={"renal_gfr": 0.95},
             target_metric="auc", adult_dose_mg_per_day=2000.0)
GENTA = dict(drug="gentamicin", cl_adult_l_h=5.4, vd_adult_l=17.5, fm={"renal_gfr": 1.0},
             target_metric="cmax", adult_dose_mg_per_day=350.0)


def test_regimen_uses_the_engine_clearance_and_carries_the_decision_support_label():
    # Worked by hand: CL = 4.2 × (20/70)^0.75 × (0.95 × MF + 0.05), MF(PMA 352 wk) = 0.99889
    # → 1.6396 L/h; AUC 500 → 819.8 mg/day.
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0))
    assert r["available"] is True and r["blocked"] is False
    assert r["target_id"] == "vancomycin_auc24"
    assert r["predicted_pk"]["cl_l_h"] == pytest.approx(1.6396, abs=1e-4)
    assert r["regimen"]["daily_dose_mg"] == pytest.approx(819.8, abs=0.1)
    assert "DECISION SUPPORT ONLY" in r["label"] and "TDM" in r["label"]
    assert "PMID 32191793" in r["target"]["source"]


def test_gentamicin_target_follows_the_neonatal_period():
    neonate = target_concentration_regimen(dict(GENTA, weight_kg=3.2, postnatal_age_weeks=1.0,
                                                gestational_age_weeks=39.0))
    child = target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0))
    assert neonate["target_id"] == "gentamicin_neonate"
    assert child["target_id"] == "gentamicin_child"


def test_a_preterm_infant_keeps_the_neonatal_window_until_44_weeks_pma():
    # 28 wk GA + 6 wk postnatal = PMA 34 wk: past 28 days of life, but still neonatal-age
    # physiology. The pediatric window (peak 15–20) must not be applied.
    preterm = target_concentration_regimen(dict(GENTA, weight_kg=1.6, gestational_age_weeks=28.0,
                                                postnatal_age_weeks=6.0))
    assert preterm["target_id"] == "gentamicin_neonate"
    assert any("44 weeks" in w for w in preterm["warnings"]), preterm["warnings"]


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
    # fm renal 0.95, MF 0.99889: (0.95 × 0.5 × MF + 0.05) / (0.95 × MF + 0.05) = 0.52503.
    base = dict(VANCO, weight_kg=20.0, age_years=6.0)
    normal = target_concentration_regimen(base)
    half = target_concentration_regimen(dict(base, renal_function_fraction=0.5))
    ratio = half["regimen"]["daily_dose_mg"] / normal["regimen"]["daily_dose_mg"]
    assert ratio == pytest.approx(0.52503, abs=1e-5)


def test_zero_clearance_is_a_safety_stop_not_a_crash():
    r = target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0,
                                          renal_function_fraction=0.0))
    assert r["blocked"] is True and r["regimen"] is None
    assert "clearance" in r["block_reason"].lower()


def test_an_interval_not_longer_than_the_infusion_is_refused():
    with pytest.raises(ValueError):
        solve_regimen(cl_l_h=0.5, vd_l=2.0, weight_kg=3.0,
                      target=TARGETS["gentamicin_neonate"], interval_h=0.25)


def test_the_regimen_is_iv_only():
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0,
                                          route="oral", oral_bioavailability=0.1))


def test_target_assumptions_are_surfaced_as_flags():
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0))
    text = " ".join(r["warnings"])
    assert "MIC" in text and "1 mg/L" in text            # PD-target assumption
    assert "400" in text and "centre" in text            # the aim is a stated choice
    assert r["assumptions"], r


def test_an_aim_inside_the_cited_window_can_be_chosen_and_one_outside_is_refused():
    # Aim 400 with CL 2 L/h → 800 mg/day.
    r = solve_regimen(cl_l_h=2.0, vd_l=14.0, weight_kg=20.0,
                      target=TARGETS["vancomycin_auc24"], interval_h=6.0, aim=400.0)
    assert r["regimen"]["daily_dose_mg"] == pytest.approx(800.0)
    with pytest.raises(ValueError):
        solve_regimen(cl_l_h=2.0, vd_l=14.0, weight_kg=20.0,
                      target=TARGETS["vancomycin_auc24"], interval_h=6.0, aim=700.0)


def test_an_unmet_target_is_flagged_prominently():
    r = target_concentration_regimen(dict(GENTA, weight_kg=2.5, gestational_age_weeks=27.0,
                                          postnatal_age_weeks=1.0, renal_function_fraction=0.15))
    assert r["target_attained"] is False
    assert any(w.startswith("TARGET NOT MET") for w in r["warnings"]), r["warnings"]


def test_a_regimen_below_the_effective_bound_is_flagged():
    case = dict(VANCO, weight_kg=20.0, age_years=6.0, effective_dose_mg_per_kg_per_day=80.0)
    r = target_concentration_regimen(case)
    assert any("BELOW the minimum effective" in w for w in r["warnings"]), r["warnings"]


def test_the_result_does_not_expose_the_shared_target_table():
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0))
    r["target"]["aim"] = 1.0
    assert TARGETS["vancomycin_auc24"]["aim"] == 500.0


# --- intervals against the cited ranges ---------------------------------------------------
def test_vancomycin_in_young_infants_uses_the_neonatal_interval_range():
    # ≤3 months: Rybak rec 25 gives every 8–48 h, so q6h is never offered.
    # CL 0.3, V 2.4 → t½ 5.55 h: no interval keeps the swing ≤2-fold, so the shortest (q8h).
    r = solve_regimen(cl_l_h=0.3, vd_l=2.4, weight_kg=4.0, target=TARGETS["vancomycin_auc24_infant"])
    assert r["regimen"]["interval_h"] == 8.0
    assert any("swing" in w.lower() for w in r["warnings"]), r["warnings"]
    infant = target_concentration_regimen(dict(VANCO, weight_kg=4.5, age_years=0.15))
    assert infant["target_id"] == "vancomycin_auc24_infant"


def test_an_interval_outside_the_cited_range_is_flagged():
    # Older child, CL 0.3, V 6 → t½ 13.9 h → q12h, longer than the cited q6–8h.
    r = solve_regimen(cl_l_h=0.3, vd_l=6.0, weight_kg=20.0, target=TARGETS["vancomycin_auc24"])
    assert r["regimen"]["interval_h"] == 12.0
    assert any("q6–8h" in w for w in r["warnings"]), r["warnings"]


def test_an_explicit_long_interval_is_flagged_not_silently_accepted():
    r = solve_regimen(cl_l_h=2.0, vd_l=14.0, weight_kg=20.0,
                      target=TARGETS["vancomycin_auc24"], interval_h=48.0)
    text = " ".join(r["warnings"])
    assert "q6–8h" in text and "swing" in text.lower(), r["warnings"]


def test_pma_alone_chooses_the_neonatal_window_and_says_so():
    r = target_concentration_regimen(dict(GENTA, weight_kg=3.0, pma_weeks=43.0))
    assert r["target_id"] == "gentamicin_neonate"
    assert any("postnatal age not given" in w.lower() for w in r["warnings"]), r["warnings"]


def test_a_caller_chosen_aim_replaces_the_window_centre_note():
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0), aim=400.0)
    text = " ".join(r["warnings"])
    assert "AUC 500" not in text and "Aim 400" in text, r["warnings"]


def test_the_pediatric_gentamicin_interval_is_listed_as_an_assumption():
    r = target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0))
    assert any("24-hour" in a for a in r["assumptions"]), r["assumptions"]


def test_aim_and_interval_are_checked_even_when_the_case_is_blocked():
    blocked = dict(VANCO, weight_kg=20.0, age_years=6.0, fm={})
    with pytest.raises(ValueError):
        target_concentration_regimen(blocked, aim=900.0)
    with pytest.raises(ValueError):
        target_concentration_regimen(blocked, interval_h=0.5)


def test_a_caller_interval_replaces_the_interval_assumption():
    r = target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0), interval_h=8.0)
    assert not any("24-hour" in a for a in r["assumptions"]), r["assumptions"]
    assert any("q8h set by the caller" in a for a in r["assumptions"]), r["assumptions"]


def test_the_vancomycin_interval_rule_and_a_pma_chosen_age_band_are_stated():
    r = target_concentration_regimen(dict(VANCO, weight_kg=4.0, pma_weeks=48.0))
    assert r["target_id"] == "vancomycin_auc24_infant"
    assert any("two-fold" in a for a in r["assumptions"]), r["assumptions"]
    assert any("postnatal age not given" in w.lower() for w in r["warnings"]), r["warnings"]


def test_an_unmet_target_says_which_level_failed():
    r = target_concentration_regimen(dict(GENTA, weight_kg=2.5, gestational_age_weeks=27.0,
                                          postnatal_age_weeks=1.0, renal_function_fraction=0.15))
    assert "trough" in r["warnings"][0].lower(), r["warnings"][0]


def test_an_aim_on_the_window_edge_counts_as_met():
    # Floating-point AUC 399.99999999999994 must not read as "not met" for the guideline's own 400.
    r = solve_regimen(cl_l_h=0.11, vd_l=5.0, weight_kg=10.0,
                      target=TARGETS["vancomycin_auc24"], aim=400.0)
    assert r["target_attained"] is True
    g = solve_regimen(cl_l_h=0.5, vd_l=2.0, weight_kg=3.0, target=TARGETS["gentamicin_neonate"], aim=8.0)
    assert g["target_attained"] is True


def test_conflicting_ages_are_refused():
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0, postnatal_age_weeks=1.0))


def test_age_and_pma_cut_offs_agree_at_the_boundaries():
    # A term baby at 4 weeks (28 days, PMA 44) is a neonate either way;
    # at 13 weeks (PMA 53) a young infant either way.
    by_age = target_concentration_regimen(dict(GENTA, weight_kg=4.0, postnatal_age_weeks=4.0,
                                               gestational_age_weeks=40.0))
    by_pma = target_concentration_regimen(dict(GENTA, weight_kg=4.0, pma_weeks=44.0))
    assert by_age["target_id"] == by_pma["target_id"] == "gentamicin_neonate"
    v_age = target_concentration_regimen(dict(VANCO, weight_kg=5.5, postnatal_age_weeks=13.0,
                                              gestational_age_weeks=40.0))
    v_pma = target_concentration_regimen(dict(VANCO, weight_kg=5.5, pma_weeks=53.0))
    assert v_age["target_id"] == v_pma["target_id"] == "vancomycin_auc24_infant"


def test_an_explicit_interval_that_breaks_the_trough_limit_is_flagged():
    # CL 0.1, V 1.5 at q24h: trough = 10 × e^(−0.0667 × 23.5) = 2.09 mg/L > 1.
    r = solve_regimen(cl_l_h=0.1, vd_l=1.5, weight_kg=2.5, target=TARGETS["gentamicin_neonate"],
                      interval_h=24.0)
    assert r["predicted_exposure"]["trough_mg_l"] == pytest.approx(2.09, abs=0.01)
    assert r["target_attained"] is False
    assert any("trough" in w.lower() and "2.09" in w for w in r["warnings"]), r["warnings"]


@pytest.mark.parametrize("bad", [dict(interval_h=float("nan")), dict(interval_h=float("inf")),
                                 dict(weight_kg=0.0), dict(weight_kg=-5.0)])
def test_non_physical_inputs_are_refused(bad):
    args = dict(cl_l_h=2.0, vd_l=14.0, weight_kg=20.0, target=TARGETS["vancomycin_auc24"])
    args.update(bad)
    with pytest.raises(ValueError):
        solve_regimen(**args)


@pytest.mark.parametrize("bad", [dict(weight_kg=float("nan")), dict(age_years=float("nan")),
                                 dict(weight_kg=-3.0)])
def test_non_physical_patient_inputs_are_refused_by_the_composed_call(bad):
    case = dict(VANCO, weight_kg=20.0, age_years=6.0)
    case.update(bad)
    with pytest.raises(ValueError):
        target_concentration_regimen(case)


def test_rounded_ages_that_agree_are_not_called_conflicting():
    r = target_concentration_regimen(dict(VANCO, weight_kg=10.0, age_years=1.0, postnatal_age_weeks=50.0))
    assert r["available"] is True


def test_the_vancomycin_infant_band_follows_age_when_age_is_known():
    # Former 28-week preterm at 17 weeks (PMA 45): past 3 months of age → the older band (q6–8h).
    r = target_concentration_regimen(dict(VANCO, weight_kg=4.0, gestational_age_weeks=28.0,
                                          postnatal_age_weeks=17.0))
    assert r["target_id"] == "vancomycin_auc24"


def test_the_apis_whole_year_age_beside_a_postnatal_age_is_accepted():
    # The API always sends age_years (0 = first year of life, whole years possible).
    neo = target_concentration_regimen(dict(GENTA, weight_kg=3.2, age_years=0.0, postnatal_age_weeks=3.0,
                                            gestational_age_weeks=38.0))
    assert neo["target_id"] == "gentamicin_neonate"
    one = target_concentration_regimen(dict(VANCO, weight_kg=10.0, age_years=1.0, postnatal_age_weeks=60.0))
    assert one["available"] is True


def test_the_interval_note_does_not_contradict_an_out_of_range_flag():
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0, renal_function_fraction=0.3))
    assert r["regimen"]["interval_h"] == 12.0
    assert not any("from the cited range" in a for a in r["assumptions"]), r["assumptions"]


def test_without_a_postnatal_age_pma_decides():
    # PMA 80 weeks (about 9 months) is past the neonatal window and past 3 months.
    g = target_concentration_regimen(dict(GENTA, weight_kg=8.0, pma_weeks=80.0))
    assert g["target_id"] == "gentamicin_child"
    assert any("postnatal age not given" in w.lower() for w in g["warnings"]), g["warnings"]
    v = target_concentration_regimen(dict(VANCO, weight_kg=8.0, pma_weeks=80.0))
    assert v["target_id"] == "vancomycin_auc24"


def test_age_zero_means_a_neonate_so_a_9_month_pma_is_refused():
    # engine/ages.py contract: age_years=0 is a neonate, so PMA 80 weeks contradicts it.
    with pytest.raises(ValueError, match="inconsistent"):
        target_concentration_regimen(dict(GENTA, weight_kg=8.0, age_years=0.0, pma_weeks=80.0))


def test_safety_flags_are_marked_as_alerts_and_assumptions_are_not():
    # The UI shows `alerts` in its alert box, so the engine (not text matching) decides.
    unmet = target_concentration_regimen(dict(GENTA, weight_kg=2.5, gestational_age_weeks=27.0,
                                              postnatal_age_weeks=1.0, renal_function_fraction=0.15))
    low_vd = target_concentration_regimen(dict(GENTA, weight_kg=3.2, postnatal_age_weeks=1.0,
                                               gestational_age_weeks=39.0))
    agent_vd = target_concentration_regimen(
        dict(GENTA, weight_kg=3.2, postnatal_age_weeks=1.0, gestational_age_weeks=39.0),
        vd_l_per_kg=0.5, vd_source="Example neonatal popPK, PMID 12345678")
    below = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0,
                                              effective_dose_mg_per_kg_per_day=80.0))
    above = target_concentration_regimen(dict(VANCO, weight_kg=70.0, age_years=17.0,
                                              adult_dose_mg_per_day=1000.0))
    for r, starts in ((unmet, "TARGET NOT MET"), (low_vd, "Peak target solved"), (agent_vd, "Pediatric Vd"),
                      (below, "Target regimen"), (above, "Target regimen daily dose")):
        assert any(a.startswith(starts) for a in r["alerts"]), (starts, r["alerts"])
        assert set(r["alerts"]) <= set(r["warnings"])
        assert not any(a.startswith("Assumption:") for a in r["alerts"]), r["alerts"]


def test_postnatal_age_comes_from_pma_minus_gestational_age():
    # GA 26 + 20 weeks of life = PMA 46: 140 days old, past 3 months, so the q6–8h band.
    v = target_concentration_regimen(dict(VANCO, weight_kg=4.0,
                                          gestational_age_weeks=26.0, pma_weeks=46.0))
    assert v["target_id"] == "vancomycin_auc24"
    assert not any("postnatal age not given" in w.lower() for w in v["warnings"]), v["warnings"]
    # GA 39 + 2 weeks = PMA 41: 14 days old, inside the neonatal period.
    g = target_concentration_regimen(dict(GENTA, weight_kg=3.4, age_years=0.0,
                                          gestational_age_weeks=39.0, pma_weeks=41.0))
    assert g["target_id"] == "gentamicin_neonate"
    assert not any("postnatal age not given" in w.lower() for w in g["warnings"]), g["warnings"]


def test_a_pma_below_the_gestational_age_is_refused():
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(VANCO, weight_kg=3.0, age_years=0.0,
                                          gestational_age_weeks=39.0, pma_weeks=36.0))


def test_a_boolean_volume_is_refused():
    with pytest.raises(ValueError):
        target_concentration_regimen(dict(GENTA, weight_kg=18.0, age_years=5.0),
                                     vd_l_per_kg=True, vd_source="PMID 12345678")


def test_sici_dois_keep_their_parentheses():
    from engine.target_concentration import citation_ids
    a = citation_ids("Smith 1999, doi:10.1002/(SICI)1097-0142(19990101)85:1<1::AID-CNCR1>3.0.CO;2-X.")
    b = citation_ids("10.1002/(SICI)1520-6017(199901)88:1<1::AID-JPS1>3.0.CO;2-Y")
    assert a and b and not a & b, (a, b)
    # Same journal issue, different start page: only the part after "<" tells them apart.
    assert citation_ids("10.1002/(SICI)1097-0142(19990101)85:1<15::AID-CNCR3>3.0.CO;2-Z") \
        != a, a
    assert citation_ids("(see doi:10.1000/abc.12)") == {"doi:10.1000/abc.12"}
    assert citation_ids("PMID: 950590; https://pubmed.ncbi.nlm.nih.gov/19271781/") == {
        "pmid:950590", "pmid:19271781"}


def test_the_engines_below_effective_flag_is_an_alert_on_the_regimen_card():
    # Regimen 41.0 mg/kg/day clears the 40 bound, but the engine's label-matched dose does not.
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0,
                                          effective_dose_mg_per_kg_per_day=40.0))
    below = [a for a in r["alerts"] if "BELOW the minimum effective" in a]
    assert len(below) == 1 and "label-matched" in below[0] and "not this regimen" in below[0], below
    # The engine's own wording of the flag is replaced, not shown beside the restated one.
    assert sum("BELOW the minimum effective" in w for w in r["warnings"]) == 1, r["warnings"]


@pytest.mark.parametrize("text,expected", [
    ("doi:10.1016/S0140-6736(20)30183-5", {"doi:10.1016/s0140-6736(20)30183-5"}),
    ('"10.1128/AAC.01234-12"', {"doi:10.1128/aac.01234-12"}),
    ("<10.1128/aac.01234-12>:", {"doi:10.1128/aac.01234-12"}),
    ("PubMed 19271781", {"pmid:19271781"}),
    ("PMID-19271781", {"pmid:19271781"}),
    ("PMID #19271781", {"pmid:19271781"}),
    ("https://www.ncbi.nlm.nih.gov/pubmed/19271781", {"pmid:19271781"}),
    ("PMID 1234567890", set()),
    ("https://doi.org/10.1093/jac/dkx123?utm_source=pubmed", {"doi:10.1093/jac/dkx123"}),
    ("https://x.org/doi/10.1093/jac/dkx123/#sec1", {"doi:10.1093/jac/dkx123"}),
    ("doi:10.1093/jac/dkx123;PMID:12345678", {"doi:10.1093/jac/dkx123", "pmid:12345678"}),
    ("PMIDs: 12345678, 23456789", {"pmid:12345678", "pmid:23456789"}),
    ("PMID 12345678 and 99999999", {"pmid:12345678", "pmid:99999999"}),
    ("PMIDs 12345678, 23456789, and 99999999", {"pmid:12345678", "pmid:23456789", "pmid:99999999"}),
    ("PMID 19271781 and 20000 doses", {"pmid:19271781"}),
    ("https://doi.org/10.1093%2Fjac%2Fdkx123", {"doi:10.1093/jac/dkx123"}),
    ("PMCID: PMC1234567", {"pmcid:pmc1234567"}),
])
def test_citation_forms_are_normalised(text, expected):
    from engine.target_concentration import citation_ids
    assert citation_ids(text) == expected


def test_a_blocked_regimen_carries_its_reason_as_an_alert():
    r = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0, fm={}))
    assert r["blocked"] and r["alerts"] == [r["block_reason"]], r["alerts"]


def test_a_pma_below_the_gestational_age_is_refused_whatever_else_is_given():
    for extra in ({"postnatal_age_weeks": 2.0}, {"age_years": 0.1}):
        with pytest.raises(ValueError):
            target_concentration_regimen(dict(VANCO, weight_kg=3.0, gestational_age_weeks=39.0,
                                              pma_weeks=36.0, **{"age_years": 0.0, **extra}))


def test_a_blocked_engine_case_keeps_its_warnings_and_alerts_are_a_subset():
    for fm in ({}, {"renal_gfr": 2.0}):
        r = target_concentration_regimen(dict(VANCO, weight_kg=8.0, age_years=0.5, fm=fm))
        assert r["blocked"] and r["block_reason"] in r["alerts"]
        assert set(r["alerts"]) <= set(r["warnings"]), r
        assert any("assumed TERM" in w for w in r["warnings"]), r["warnings"]
    toxic = target_concentration_regimen(dict(VANCO, weight_kg=20.0, age_years=6.0,
                                              adult_dose_mg_per_day=None,
                                              toxic_dose_mg_per_kg_per_day=10.0))
    assert toxic["warnings"].count(toxic["block_reason"]) == 1


def test_postnatal_weeks_without_a_gestational_age_build_a_term_pma():
    # engine/ages.py: assumed term (40 wk) + 20 weeks of life = PMA 60, so no age alert.
    r = target_concentration_regimen(dict(VANCO, weight_kg=6.0, age_years=0.0,
                                          postnatal_age_weeks=20.0))
    assert r["predicted_pk"]["pma_weeks"] == 60.0
    assert not any("postnatal_age_weeks" in a for a in r["alerts"]), r["alerts"]
    assert any("assumed term" in w.lower() for w in r["warnings"]), r["warnings"]  # CLAUDE.md: surface it


def test_postnatal_weeks_that_agree_with_the_age_raise_no_alert():
    for age, weeks in ((0.4, 20.8), (2.0, 104.0)):
        r = target_concentration_regimen(dict(VANCO, weight_kg=8.0, age_years=age,
                                              postnatal_age_weeks=weeks))
        assert not any("postnatal_age_weeks" in a for a in r["alerts"]), (age, r["alerts"])


def test_ages_the_dose_accepts_are_accepted_for_the_regimen_too():
    # engine/ages.py is the one age resolver: age 1 y with 46 weeks of life is within its
    # tolerance, so the dose is computed, and the regimen must not refuse the same ages.
    case = dict(VANCO, weight_kg=9.0, age_years=1.0, postnatal_age_weeks=46.0)
    compute_pediatric_dose(**case)
    r = target_concentration_regimen(case)
    assert r["target_id"] == "vancomycin_auc24"
