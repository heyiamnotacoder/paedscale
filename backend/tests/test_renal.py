"""
Kidney function → renal organ-function modifier (OF).

The child's creatinine-based GFR is compared with the GFR the engine ALREADY expects for that
child's weight and PMA (Rhodin 2009: 121.2 mL/min/70 kg, WT^0.75, Anderson–Holford maturation),
so immaturity is not counted twice. Expected values below are worked by hand from the published
equations, not recomputed the way the code does.

Run:  python3 -m pytest -q tests/test_renal.py
"""

import pytest

from engine.renal import assess_renal_function


def test_healthy_term_neonate_is_not_double_penalised_for_immaturity():
    # Term neonate, 14 days old, 3.8 kg, 52 cm, SCr 0.35 mg/dL (normal for age).
    # Smeets 2022 neonatal Schwartz: eGFR = 0.31 * 52 / 0.35 = 46.1 mL/min/1.73 m^2.
    # Mosteller BSA = sqrt(52 * 3.8 / 3600) = 0.2343 m^2 -> 6.24 mL/min absolute.
    # Expected for 3.8 kg at PMA 42 wk: 121.2 * (3.8/70)^0.75 * MF(42) = 5.36 mL/min.
    # Ratio ~1.16 -> OF capped at 1.0. The old fixed-100 comparison gave 0.46.
    r = assess_renal_function(
        weight_kg=3.8, height_cm=52, serum_creatinine_mg_dl=0.35,
        gestational_age_weeks=40, postnatal_age_weeks=2,
    )
    assert r.schwartz_k == pytest.approx(0.31)
    assert r.egfr_ml_min_1_73m2 == pytest.approx(46.1, abs=0.2)
    assert r.gfr_ml_min == pytest.approx(6.24, abs=0.05)
    assert r.expected_gfr_ml_min == pytest.approx(5.36, abs=0.05)
    assert r.gfr_ratio == pytest.approx(1.16, abs=0.02)
    assert r.renal_function_fraction == 1.0


def test_school_age_child_with_raised_creatinine_gets_renal_clearance_cut():
    # 6 y, 20 kg, 120 cm, SCr 1.5: bedside Schwartz 0.413*120/1.5 = 33.0 mL/min/1.73 m^2.
    # BSA sqrt(120*20/3600) = 0.8165 -> 15.6 mL/min. Expected 121.2*(20/70)^0.75*MF(352) = 47.3.
    # From age 2 the fraction is eGFR / 90 (KDIGO lower limit of normal) = 33.0/90 = 0.37.
    r = assess_renal_function(
        weight_kg=20, height_cm=120, serum_creatinine_mg_dl=1.5, age_years=6,
    )
    assert r.schwartz_k == pytest.approx(0.413)
    assert r.egfr_ml_min_1_73m2 == pytest.approx(33.0, abs=0.1)
    assert r.expected_gfr_ml_min == pytest.approx(47.3, abs=0.2)
    assert r.renal_function_fraction == pytest.approx(0.37, abs=0.01)


def test_preterm_neonate_abstains_no_cited_coefficient():
    # GA 30 wk, 1 wk old: neither Schwartz 2009 (ages 1-16) nor Smeets 2022 (term-born) covers it.
    r = assess_renal_function(
        weight_kg=1.4, height_cm=39, serum_creatinine_mg_dl=0.9,
        gestational_age_weeks=30, postnatal_age_weeks=1,
    )
    assert r.egfr_ml_min_1_73m2 is None and r.gfr_ratio is None
    assert r.renal_function_fraction == 1.0
    assert any("preterm" in n.lower() for n in r.notes)


def test_infant_outside_schwartz_derivation_range_is_flagged():
    # 4 months: past the neonatal window, below the 1-16 y CKiD range -> bedside k, flagged.
    r = assess_renal_function(
        weight_kg=6.5, height_cm=63, serum_creatinine_mg_dl=0.3, age_years=4 / 12,
    )
    assert r.schwartz_k == pytest.approx(0.413)
    assert any("1-16" in n for n in r.notes)


def test_measured_gfr_above_expected_does_not_raise_the_dose_and_says_so():
    # 10 y, 32 kg, 138 cm, SCr 0.3: 0.413*138/0.3 = 190 mL/min/1.73 m^2 -> 121 mL/min,
    # ~1.8x the 67 mL/min expected. Starting dose is not increased; TDM is advised.
    r = assess_renal_function(
        weight_kg=32, height_cm=138, serum_creatinine_mg_dl=0.3, age_years=10,
    )
    assert r.gfr_ratio == pytest.approx(1.8, abs=0.05)
    assert r.renal_function_fraction == 1.0
    assert any("augmented" in n.lower() and "TDM" in n for n in r.notes)


def test_first_days_after_birth_creatinine_caveat():
    r = assess_renal_function(
        weight_kg=3.4, height_cm=50, serum_creatinine_mg_dl=0.8,
        gestational_age_weeks=39, postnatal_age_weeks=2 / 7,
    )
    assert r.schwartz_k == pytest.approx(0.31)
    assert any("maternal" in n.lower() for n in r.notes)


def test_missing_labs_means_nothing_to_assess():
    assert assess_renal_function(weight_kg=20, height_cm=None,
                                 serum_creatinine_mg_dl=1.0, age_years=6) is None
    assert assess_renal_function(weight_kg=20, height_cm=120,
                                 serum_creatinine_mg_dl=0, age_years=6) is None


def test_estimate_in_first_days_is_reported_but_not_applied():
    # Day 2: creatinine still reflects the mother's, so it must not cut the dose.
    r = assess_renal_function(
        weight_kg=3.4, height_cm=50, serum_creatinine_mg_dl=0.8,
        gestational_age_weeks=39, postnatal_age_weeks=2 / 7,
    )
    assert r.egfr_ml_min_1_73m2 == pytest.approx(19.4, abs=0.1)  # 0.31*50/0.8
    assert r.status == "abstained"
    assert r.renal_function_fraction == 1.0


def test_pma_only_cannot_choose_a_coefficient_so_abstains():
    r = assess_renal_function(weight_kg=1.6, height_cm=41, serum_creatinine_mg_dl=0.8,
                              pma_weeks=32)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("postnatal age" in n.lower() for n in r.notes)


def test_preterm_born_infant_under_one_year_abstains():
    # GA 28 wk, now 2 months old, age given in years: still no cited coefficient.
    r = assess_renal_function(weight_kg=2.8, height_cm=47, serum_creatinine_mg_dl=0.4,
                              gestational_age_weeks=28, age_years=2 / 12)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("preterm" in n.lower() for n in r.notes)


def test_assumed_term_is_surfaced_for_under_twos():
    r = assess_renal_function(weight_kg=6.5, height_cm=63, serum_creatinine_mg_dl=0.3,
                              age_years=4 / 12)
    assert r.status == "estimated"
    assert any("assumed term" in n.lower() for n in r.notes)


def test_postnatal_age_alone_does_not_crash():
    # A 6-month-old with only postnatal age: PMA from an assumed term birth, surfaced.
    r = assess_renal_function(weight_kg=7.5, height_cm=66, serum_creatinine_mg_dl=0.3,
                              postnatal_age_weeks=26)
    assert r.status == "estimated" and r.schwartz_k == pytest.approx(0.413)
    assert any("assumed term" in n.lower() for n in r.notes)


@pytest.mark.parametrize("kwargs", [
    dict(serum_creatinine_mg_dl=float("nan"), age_years=6),
    dict(serum_creatinine_mg_dl=1.0, age_years=-1),
    dict(serum_creatinine_mg_dl=1.0, pma_weeks=30, postnatal_age_weeks=40),  # PMA < PNA
    dict(serum_creatinine_mg_dl=1.0),                                         # no age at all
])
def test_unusable_inputs_never_cut_the_dose(kwargs):
    r = assess_renal_function(weight_kg=20, height_cm=120, **kwargs)
    assert r is None or (r.status == "abstained" and r.renal_function_fraction == 1.0)


# --- Wiring: the agent's case normaliser, its deterministic flags, and the /pk endpoint ------

def _case(**kw):
    c = {"drug": "vancomycin", "calculator_mode": "pediatric", "hepatic_impairment": False}
    c.update(kw)
    return c


def test_agent_case_uses_age_expected_gfr_for_a_healthy_neonate():
    from agents.agent import _normalize_case

    n = _normalize_case(_case(
        age_years=0.04, weight_kg=3.8, height_cm=52, serum_creatinine_mg_dl=0.35,
        renal_impairment=True, gestational_age_weeks=40, postnatal_age_weeks=2,
    ))
    assert n["renal_function_fraction"] == 1.0           # was 0.46 against a fixed 100


def test_creatinine_is_used_even_when_the_renal_box_is_not_ticked():
    from agents.agent import _normalize_case, _organ_function_flags

    n = _normalize_case(_case(age_years=6, weight_kg=20, height_cm=120,
                              serum_creatinine_mg_dl=1.5))
    assert n["renal_function_fraction"] == pytest.approx(0.37, abs=0.01)
    flags = " ".join(_organ_function_flags(n))
    assert "RENAL" in flags and "expected" in flags and "0.37" in flags


def test_abstention_reason_reaches_the_flags():
    from agents.agent import _normalize_case, _organ_function_flags

    n = _normalize_case(_case(
        age_years=0.02, weight_kg=1.4, height_cm=39, serum_creatinine_mg_dl=0.9,
        renal_impairment=True, gestational_age_weeks=30, postnatal_age_weeks=1,
    ))
    assert n["renal_function_fraction"] == 1.0
    flags = " ".join(_organ_function_flags(n))
    assert "PRETERM" in flags and "NOT used" in flags


def test_pk_endpoint_applies_the_same_renal_adjustment():
    from fastapi.testclient import TestClient
    from api.main import app

    c = TestClient(app)
    base = {"drug": "vancomycin", "age_years": 6, "weight_kg": 20}
    normal = c.post("/pk", json=base).json()
    impaired = c.post("/pk", json={**base, "height_cm": 120, "serum_creatinine_mg_dl": 1.5}).json()
    ratio = impaired["recommended_dose_mg_per_day"] / normal["recommended_dose_mg_per_day"]
    assert ratio < 0.5, ratio   # vancomycin is mostly renal; OF 0.37 on that share


# --- Review of the wiring commit: implausible inputs, KDIGO normal band, one age resolver ----

@pytest.mark.parametrize("kwargs, reason", [
    (dict(gestational_age_weeks=-5, postnatal_age_weeks=10), "gestational age"),
    (dict(gestational_age_weeks=60, postnatal_age_weeks=10), "gestational age"),
    (dict(postnatal_age_weeks=-2, age_years=3), "postnatal age"),
    (dict(pma_weeks=42, age_years=1), "inconsistent"),
    (dict(pma_weeks=10, postnatal_age_weeks=20), "inconsistent"),
])
def test_implausible_ages_abstain_with_the_right_reason(kwargs, reason):
    r = assess_renal_function(weight_kg=8, height_cm=70, serum_creatinine_mg_dl=0.3, **kwargs)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    text = " ".join(r.notes).lower()
    assert reason in text and "preterm" not in text, r.notes


def test_creatinine_that_looks_like_umol_per_l_abstains():
    r = assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=50, age_years=6)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("µmol/L" in n for n in r.notes)


def test_implausible_height_abstains():
    r = assess_renal_function(weight_kg=20, height_cm=5, serum_creatinine_mg_dl=0.5, age_years=6)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0


def test_neonate_with_unknown_gestation_abstains():
    # A 1.2 kg 1-week-old may well be preterm: the coefficient depends on GA, so do not guess.
    r = assess_renal_function(weight_kg=1.2, height_cm=38, serum_creatinine_mg_dl=0.7,
                              postnatal_age_weeks=1)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("gestational age" in n.lower() for n in r.notes)


def test_normal_egfr_from_age_two_is_not_cut():
    # KDIGO 2012: eGFR >= 90 is the normal category (categories apply from age 2 y).
    # 10 y, 32 kg, 138 cm, SCr 0.6 -> 0.413*138/0.6 = 95 -> treated as normal.
    r = assess_renal_function(weight_kg=32, height_cm=138, serum_creatinine_mg_dl=0.6,
                              age_years=10)
    assert r.egfr_ml_min_1_73m2 == pytest.approx(95.0, abs=0.1)
    assert r.renal_function_fraction == 1.0


def test_no_augmented_clearance_note_for_ordinary_healthy_children():
    r = assess_renal_function(weight_kg=5.0, height_cm=58, serum_creatinine_mg_dl=0.25,
                              gestational_age_weeks=40, postnatal_age_weeks=8)
    assert r.renal_function_fraction == 1.0
    assert not any("augmented" in n.lower() for n in r.notes)


def test_adults_are_out_of_scope():
    r = assess_renal_function(weight_kg=70, height_cm=175, serum_creatinine_mg_dl=1.0,
                              age_years=40)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0


def test_dose_and_renal_assessment_use_the_same_pma_when_ga_and_age_years_are_given():
    from engine.pk_engine import compute_pediatric_dose
    # GA 30, 6 months old (age in years only). PMA must be 30 + 26 = 56 wk for both.
    r = compute_pediatric_dose(drug="x", weight_kg=6, cl_adult_l_h=4.2, vd_adult_l=49,
                               fm={"renal_gfr": 0.9}, gestational_age_weeks=30, age_years=0.5,
                               adult_dose_mg_per_day=2000)
    assert r.pma_weeks == pytest.approx(56.0)


def test_agent_converts_postnatal_days_before_assessing_kidneys():
    from agents.agent import _normalize_case

    n = _normalize_case(_case(postnatal_age_days=14, gestational_age_weeks=40,
                              weight_kg=3.8, height_cm=52, serum_creatinine_mg_dl=0.35))
    assert n["renal_assessment"]["schwartz_k"] == pytest.approx(0.31)


def test_pk_endpoint_returns_the_renal_assessment():
    from fastapi.testclient import TestClient
    from api.main import app

    out = TestClient(app).post("/pk", json={
        "drug": "vancomycin", "age_years": 6, "weight_kg": 20,
        "height_cm": 120, "serum_creatinine_mg_dl": 1.5,
    }).json()
    assert out["renal_assessment"]["renal_function_fraction"] == pytest.approx(0.37, abs=0.01)


def test_ticked_box_with_abstained_estimate_does_not_claim_a_reduction():
    from engine.edge_cases import assess_edge_cases

    out = assess_edge_cases({"drug": "vancomycin", "renal_impairment": True,
                             "renal_function_fraction": 1.0})
    assert not any("modifier applied" in f for f in out["flags"]), out["flags"]



# --- Review of commit 3: no KDIGO cliff, adolescents, safety stop, one PMA for dose and kidneys --

def test_from_age_two_the_fraction_is_continuous_across_egfr_90():
    # eGFR 80 -> 80/90 = 0.89; eGFR just under 90 -> ~1.0 (no step).
    r80 = assess_renal_function(weight_kg=40, height_cm=150, serum_creatinine_mg_dl=0.413 * 150 / 80,
                                age_years=12)
    r89 = assess_renal_function(weight_kg=40, height_cm=150, serum_creatinine_mg_dl=0.413 * 150 / 89.9,
                                age_years=12)
    assert r80.renal_function_fraction == pytest.approx(0.889, abs=0.002)
    assert r89.renal_function_fraction == pytest.approx(0.999, abs=0.002)


def test_over_sixteen_abstains_outside_the_bedside_schwartz_range():
    r = assess_renal_function(weight_kg=65, height_cm=176, serum_creatinine_mg_dl=1.0, age_years=17)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("1-16" in n for n in r.notes)


def test_height_implausible_for_weight_abstains():
    r = assess_renal_function(weight_kg=30, height_cm=26, serum_creatinine_mg_dl=0.5, age_years=10)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0


@pytest.mark.parametrize("scr", [15.0, 44.0])
def test_creatinine_above_10_is_a_safety_stop(scr):
    r = assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=scr, age_years=6)
    assert r.safety_stop and r.status == "abstained"
    assert any("µmol/L" in n and "kidney failure" in n for n in r.notes)


def test_implausibly_low_creatinine_abstains():
    r = assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=0.05, age_years=6)
    assert r.status == "abstained" and not r.safety_stop


def test_preterm_note_keeps_one_decimal_of_gestation():
    r = assess_renal_function(weight_kg=2.6, height_cm=46, serum_creatinine_mg_dl=0.4,
                              gestational_age_weeks=36.9, postnatal_age_weeks=2)
    assert any("GA 36.9" in n for n in r.notes)


def test_age_and_postnatal_age_that_disagree_abstain():
    r = assess_renal_function(weight_kg=30, height_cm=135, serum_creatinine_mg_dl=0.5,
                              age_years=10, postnatal_age_weeks=2)
    assert r.status == "abstained" and any("inconsistent" in n for n in r.notes)


def test_dose_refuses_when_explicit_pma_disagrees_with_other_ages():
    # A 10-week-old entered with PMA 80 would be dosed as a much older baby: refuse, don't warn.
    import pytest
    from engine.pk_engine import compute_pediatric_dose
    with pytest.raises(ValueError, match="inconsistent"):
        compute_pediatric_dose(drug="x", weight_kg=5, cl_adult_l_h=4.2, vd_adult_l=49,
                               fm={"renal_gfr": 0.9}, age_years=0.2, pma_weeks=80,
                               postnatal_age_weeks=40, adult_dose_mg_per_day=2000)


def test_pk_endpoint_refuses_an_explicit_pma_that_disagrees_with_the_ages():
    from fastapi.testclient import TestClient
    from api.main import app

    res = TestClient(app).post("/pk", json={"drug": "vancomycin", "age_years": 0.2,
                                            "weight_kg": 5, "postnatal_age_weeks": 40,
                                            "pma_weeks": 80})
    assert res.status_code == 400 and "inconsistent" in res.json()["detail"]


def test_ckd_derivation_note_is_only_on_the_bedside_schwartz_estimate():
    neonate = assess_renal_function(weight_kg=3.8, height_cm=52, serum_creatinine_mg_dl=0.35,
                                    gestational_age_weeks=39, postnatal_age_weeks=2)
    child = assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=1.5,
                                  age_years=6)
    assert not any("children with CKD" in n for n in neonate.notes)
    assert any("children with CKD" in n for n in child.notes)


def test_infant_calibration_note_states_no_unsourced_number():
    r = assess_renal_function(weight_kg=8, height_cm=70, serum_creatinine_mg_dl=0.3,
                              age_years=1.5)
    note = next(n for n in r.notes if "Rhodin" in n and "scale" in n)
    assert "12%" not in note and "0.9x" not in note


def test_supplied_renal_fraction_does_not_skip_the_creatinine_safety_stop():
    from agents.agent import _normalize_case
    c = _normalize_case({"drug": "vancomycin", "age_years": 6, "weight_kg": 20,
                         "height_cm": 120, "serum_creatinine_mg_dl": 44,
                         "renal_function_fraction": 0.8})
    assert c["renal_assessment"]["safety_stop"] is True
    assert c["renal_function_fraction"] == 0.8


def test_assumed_term_warning_is_always_surfaced():
    from engine.pk_engine import compute_pediatric_dose
    r = compute_pediatric_dose(drug="x", weight_kg=4, cl_adult_l_h=4.2, vd_adult_l=49,
                               fm={"renal_gfr": 0.9}, age_years=0.1, adult_dose_mg_per_day=2000)
    assert any("assumed TERM" in w for w in r.warnings)


def test_pk_endpoint_returns_400_for_impossible_gestation():
    from fastapi.testclient import TestClient
    from api.main import app

    res = TestClient(app).post("/pk", json={"drug": "vancomycin", "age_years": 5, "weight_kg": 18,
                                            "gestational_age_weeks": 19})
    assert res.status_code == 400 and "gestational age" in res.json()["detail"]


def test_edge_case_flag_says_when_the_estimate_was_normal():
    from agents.agent import _normalize_case
    from engine.edge_cases import assess_edge_cases

    n = _normalize_case(_case(age_years=10, weight_kg=32, height_cm=138,
                              serum_creatinine_mg_dl=0.5, renal_impairment=True))
    flags = " ".join(assess_edge_cases(n)["flags"])
    assert "normal for age" in flags and "no usable" not in flags


def _compute_state():
    return {"pk_ok": True, "pk_block_reason": None, "blocked_reason": None,
            "last_compute_renal_frac": None,
            "last_dossier": {"cl_adult_l_h": 4.2, "vd_adult_l": 49.0, "fm": {"renal_gfr": 0.9},
                             "typical_adult_dose_mg_per_day": 2000}}


def test_case_ages_override_ages_the_model_adds():
    from agents.agent import _build_compute, _normalize_case

    case = _normalize_case(_case(age_years=0.5, gestational_age_weeks=30, weight_kg=6))
    out = _build_compute(case, _compute_state())({
        "drug": "vancomycin", "weight_kg": 6, "cl_adult_l_h": 4.2, "vd_adult_l": 49,
        "fm": {"renal_gfr": 0.9}, "pma_weeks": 80, "adult_dose_mg_per_day": 2000,
    })
    assert out["pma_weeks"] == pytest.approx(56.0)


def test_creatinine_safety_stop_blocks_the_dose():
    from agents.agent import _build_compute, _normalize_case

    case = _normalize_case(_case(age_years=6, weight_kg=20, height_cm=120,
                                 serum_creatinine_mg_dl=44))
    out = _build_compute(case, _compute_state())({
        "drug": "vancomycin", "weight_kg": 20, "cl_adult_l_h": 4.2, "vd_adult_l": 49,
        "fm": {"renal_gfr": 0.9}, "age_years": 6, "adult_dose_mg_per_day": 2000,
    })
    assert out.get("blocked") and out.get("recommended_dose_mg_per_kg_per_day") is None



# --- Review of the renal.py / ages.py commit -------------------------------------------------

def test_dose_refuses_when_age_and_postnatal_age_disagree_without_explicit_pma():
    # 10 y but "1 week" postnatal: dosing at a newborn's maturation would be a gross error.
    from engine.pk_engine import compute_pediatric_dose
    with pytest.raises(ValueError, match="inconsistent"):
        compute_pediatric_dose(drug="x", weight_kg=30, cl_adult_l_h=4.2, vd_adult_l=49,
                               fm={"renal_gfr": 0.9}, age_years=10, postnatal_age_weeks=1,
                               adult_dose_mg_per_day=2000)


def test_age_zero_with_postnatal_days_is_not_a_conflict():
    # The API documents age_years=0 as "neonate"; the postnatal age then carries the age.
    r = assess_renal_function(weight_kg=4.2, height_cm=55, serum_creatinine_mg_dl=0.3,
                              age_years=0, gestational_age_weeks=40, postnatal_age_weeks=6)
    assert r.status == "estimated"


def test_estimate_discloses_the_derivation_population():
    r = assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=1.5, age_years=6)
    assert any("enzymatic" in n.lower() for n in r.notes)


def test_run_case_hard_stops_on_the_creatinine_safety_stop():
    from agents.agent import run_case

    out = run_case(_case(age_years=6, weight_kg=20, height_cm=120, serum_creatinine_mg_dl=44))
    assert out["recommendation"] is None and "SAFETY STOP" in out["error"]


def test_pk_endpoint_does_not_turn_engine_errors_into_400():
    # Only unusable AGES are the caller's fault (400); the age check happens before the engine.
    from fastapi.testclient import TestClient
    from api.main import app

    res = TestClient(app).post("/pk", json={"drug": "vancomycin", "age_years": 10,
                                            "weight_kg": 30, "postnatal_age_weeks": 1})
    assert res.status_code == 400 and "inconsistent" in res.json()["detail"]


def test_supplied_fraction_is_not_credited_to_the_labs_but_the_labs_are_shown():
    from agents.agent import _normalize_case, _organ_function_flags
    for supplied, labs_say in ((0.4, "1.00x"), (1.0, "0.18x")):
        scr = 0.5 if supplied == 0.4 else 3.0
        c = _normalize_case({"drug": "vancomycin", "age_years": 6, "weight_kg": 20,
                             "height_cm": 120, "serum_creatinine_mg_dl": scr,
                             "renal_impairment": True, "renal_function_fraction": supplied})
        assert abs(c["renal_function_fraction"] - min(supplied, float(labs_say[:-1]))) < 0.01
        flags = " ".join(_organ_function_flags(c, c["renal_function_fraction"]))
        assert "supplied" in flags and labs_say in flags, flags
        assert "were not provided" not in flags


def test_run_case_refuses_inconsistent_ages_before_the_model_runs():
    from agents.agent import run_case

    out = run_case(_case(age_years=5, weight_kg=18, postnatal_age_weeks=2))
    assert out["recommendation"] is None and "inconsistent" in out["error"]


def test_age_zero_with_an_explicit_pma_is_a_neonate_not_day_zero():
    from engine.ages import resolve_ages
    a = resolve_ages(0, 34, 30, None)
    assert a.problem is None and a.postnatal_age_weeks == 4
    b = resolve_ages(0, 46, None, None)
    assert b.problem is None and b.pma_weeks == 46
    c = resolve_ages(0, None, None, None)
    assert c.problem is None and c.pma_weeks == 40 and c.assumed_term


def test_age_zero_still_catches_an_impossible_pma():
    from engine.ages import resolve_ages
    for pma, ga in ((10, None), (0, None), (200, None), (70, None), (60, 30)):
        assert resolve_ages(0, pma, ga, None).problem, (pma, ga)


def test_an_explicit_pma_below_any_gestation_is_refused():
    from engine.ages import resolve_ages
    assert resolve_ages(None, 12, None, None).problem


def test_a_null_supplied_fraction_falls_back_to_the_labs():
    from agents.agent import _normalize_case
    c = _normalize_case({"drug": "vancomycin", "age_years": 6, "weight_kg": 20,
                         "height_cm": 120, "serum_creatinine_mg_dl": 2.0,
                         "renal_impairment": True, "renal_function_fraction": None})
    assert 0.2 < c["renal_function_fraction"] < 0.3


def _supplied(scr, frac):
    from agents.agent import _normalize_case
    return _normalize_case({"drug": "vancomycin", "age_years": 6, "weight_kg": 20,
                            "height_cm": 120, "serum_creatinine_mg_dl": scr,
                            "renal_impairment": True, "renal_function_fraction": frac})


def test_edge_case_flag_does_not_call_a_supplied_fraction_normal_for_age():
    from engine.edge_cases import assess_edge_cases
    severe = " ".join(assess_edge_cases(_supplied(3.0, 1.0))["flags"])
    assert "normal for age" not in severe and "modifier applied" in severe
    normal = " ".join(assess_edge_cases(_supplied(0.5, 1.0))["flags"])
    assert "supplied with the case was used" in normal


def test_an_abstained_lab_estimate_is_not_shown_as_a_value():
    from agents.agent import _organ_function_flags
    flags = " ".join(_organ_function_flags(_supplied(0.05, 1.0), 1.0))
    assert "1.00x (abstained)" not in flags and "abstained" in flags


def test_a_non_numeric_supplied_fraction_falls_back_to_the_labs():
    from agents.agent import _organ_function_flags
    for bad in ("", "abc"):
        c = _supplied(3.0, bad)
        assert abs(c["renal_function_fraction"] - 0.18) < 0.01, bad
        _organ_function_flags(c, None)


def test_a_supplied_fraction_above_one_never_raises_the_dose():
    from agents.agent import _normalize_case, _organ_function_flags
    c = _normalize_case({"drug": "vancomycin", "age_years": 6, "weight_kg": 20,
                         "renal_impairment": True, "renal_function_fraction": 1.5})
    assert c["renal_function_fraction"] == 1.0
    assert "capped" in " ".join(_organ_function_flags(c, 1.0))


def test_an_ignored_supplied_fraction_is_flagged():
    from agents.agent import _organ_function_flags
    for bad in ("abc", -1):
        flags = " ".join(_organ_function_flags(_supplied(3.0, bad), None))
        assert "ignored" in flags, bad
    zero = _supplied(None, 0)   # 0 may mean "no kidney function": floor it, never a full dose
    assert zero["renal_function_fraction"] == 0.1
    assert "floor" in " ".join(_organ_function_flags(zero, 0.1))


def test_edge_case_wording_on_a_safety_stop_with_a_supplied_fraction():
    from engine.edge_cases import assess_edge_cases
    flags = " ".join(assess_edge_cases(_supplied(44, 1.0))["flags"])
    assert "was used" not in flags


def test_a_boolean_renal_fraction_is_ignored_not_read_as_a_number():
    from agents.agent import _organ_function_flags
    for b in (True, False):
        flags = " ".join(_organ_function_flags(_supplied(3.0, b), None))
        assert "ignored" in flags, b


def test_a_floored_supplied_fraction_points_to_a_specialist_regimen():
    from agents.agent import _organ_function_flags
    assert "specialist" in " ".join(_organ_function_flags(_supplied(None, 0), 0.1))


def test_edge_case_wording_does_not_say_a_capped_fraction_was_used_as_given():
    from engine.edge_cases import assess_edge_cases
    flags = " ".join(assess_edge_cases(_supplied(None, 1.5))["flags"])
    assert "capped" in flags


# ---- which renal fraction the dose uses (engine policy, shared by every caller) ----

def _school_age_with_low_egfr():
    return assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=1.5,
                                 age_years=6)                  # lab fraction ~0.37


def test_the_lower_of_a_supplied_and_an_estimated_fraction_is_used():
    from engine.renal import renal_fraction_for_dose
    r = renal_fraction_for_dose(_school_age_with_low_egfr(), 0.8)
    assert r.fraction == pytest.approx(0.37, abs=0.01) and r.supplied == 0.8 and r.note is None
    assert renal_fraction_for_dose(_school_age_with_low_egfr(), 0.2).fraction == 0.2


def test_without_a_supplied_fraction_the_lab_fraction_or_1_is_used():
    from engine.renal import renal_fraction_for_dose
    assert renal_fraction_for_dose(_school_age_with_low_egfr(), None).fraction == \
        pytest.approx(0.37, abs=0.01)
    none = renal_fraction_for_dose(None, "")
    assert none.fraction == 1.0 and none.supplied is None and none.note is None


def test_a_supplied_fraction_is_never_above_1_or_below_the_floor_and_says_so():
    from engine.renal import OF_FLOOR, renal_fraction_for_dose
    high = renal_fraction_for_dose(None, 1.4)
    assert high.fraction == 1.0 and "capped" in high.note
    low = renal_fraction_for_dose(None, 0.01)
    assert low.fraction == OF_FLOOR and "floor" in low.note
    junk = renal_fraction_for_dose(None, True)
    assert junk.fraction == 1.0 and junk.supplied is None and "ignored" in junk.note


def test_the_safety_stop_reason_comes_from_the_assessment():
    from engine.renal import renal_safety_stop_reason
    stop = assess_renal_function(weight_kg=20, height_cm=120, serum_creatinine_mg_dl=12,
                                 age_years=6)
    assert stop.safety_stop and renal_safety_stop_reason(stop) == " ".join(stop.notes)
    assert renal_safety_stop_reason(_school_age_with_low_egfr()) is None
    assert renal_safety_stop_reason(None) is None
