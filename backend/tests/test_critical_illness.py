"""Critical illness (issue #17): ECMO, therapeutic hypothermia and augmented renal clearance.

Engine seam: assess_critical_illness + compute_pediatric_dose. Expected values come from the
papers (numbers printed in their abstract, results or tables), never from the code.
"""

import json

import pytest

from engine.critical_illness import POPULATION_MODELS, assess_critical_illness
from engine.pk_engine import compute_pediatric_dose, result_to_dict

# Gentamicin as the /pk oracle carries it (cmax, renal). Term neonate in its first days, cooled.
GENTA = dict(drug="gentamicin", cl_adult_l_h=5.4, vd_adult_l=18.0, fm={"renal_gfr": 0.95},
             target_metric="cmax", adult_dose_mg_per_day=350.0)
COOLED_TERM = dict(weight_kg=3.3, age_years=0.0, gestational_age_weeks=40.0,
                   postnatal_age_weeks=2 / 7)


def _dose(report, **case):
    kw = dict(case)
    if report and report.get("population_model"):
        kw["population_model"] = report["population_model"]
    return compute_pediatric_dose(**kw)


# --- defaults --------------------------------------------------------------------------------
def test_no_critical_illness_input_means_no_report():
    assert assess_critical_illness(**GENTA, **COOLED_TERM) is None
    assert assess_critical_illness(ecmo=False, therapeutic_hypothermia=False,
                                   **GENTA, **COOLED_TERM) is None


# --- hypothermia: gentamicin (Frymoyer 2013) ---------------------------------------------------
def test_cooled_term_neonate_on_gentamicin_gets_the_frymoyer_model():
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **GENTA, **COOLED_TERM)
    assert report["status"] == "population_model"
    model = report["model"]
    assert model["pmid"] == "23553582" and model["doi"] == "10.1002/phar.1263"
    # Frymoyer 2013 Discussion: typical neonate (BW 3.3 kg, SCr 0.9 mg/dL) CL 0.118 L/h;
    # Table 2: V 1.56 L at 3.3 kg.
    assert model["cl_l_h"] == pytest.approx(0.118, abs=0.0015)
    assert model["vd_l"] == pytest.approx(1.56, abs=0.005)
    r = _dose(report, **GENTA, **COOLED_TERM)
    assert r.cl_child_l_h == pytest.approx(0.118, abs=0.0015)
    assert r.vd_child_l == pytest.approx(1.56, abs=0.005)
    # 4-5 mg/kg every 36 h (Frymoyer 2013; 5 mg/kg q36h, Frymoyer 2013 J Perinatol).
    assert r.suggested_interval_h == 36
    assert "36" in model["dosing_note"]
    assert any("23553582" in a for a in report["alerts"])
    assert report["grade_cap"] == "B"
    assert report["tdm_required"] is True
    json.dumps(report, allow_nan=False)
    json.dumps(result_to_dict(r), allow_nan=False)


def test_gentamicin_clearance_falls_with_creatinine_as_published():
    lo = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.8,
                                 **GENTA, **COOLED_TERM)
    hi = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=1.4,
                                 **GENTA, **COOLED_TERM)
    # Frymoyer 2013 Results: SCr 1.4 mg/dL gives a clearance 27% lower than SCr 0.8 mg/dL.
    assert hi["model"]["cl_l_h"] / lo["model"]["cl_l_h"] == pytest.approx(0.73, abs=0.01)


def test_missing_creatinine_uses_the_study_median_and_says_so():
    report = assess_critical_illness(therapeutic_hypothermia=True, **GENTA, **COOLED_TERM)
    assert report["status"] == "population_model"
    # Table 1 median SCr on PNA day 1: 0.9 mg/dL.
    assert report["model"]["covariates"]["serum_creatinine_mg_dl"] == 0.9
    assert any("ASSUMED" in f and "0.9" in f for f in report["flags"])


def test_population_model_replaces_allometry_but_no_input_change_without_it():
    plain = compute_pediatric_dose(**GENTA, **COOLED_TERM)
    assert "population_model" not in result_to_dict(plain)
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **GENTA, **COOLED_TERM)
    cooled = _dose(report, **GENTA, **COOLED_TERM)
    out = result_to_dict(cooled)
    assert out["population_model"]["pmid"] == "23553582"
    assert cooled.cl_child_l_h != pytest.approx(plain.cl_child_l_h)
    # cmax: dose matched on the model's volume.
    assert cooled.recommended_dose_mg_per_day == pytest.approx(350.0 * 1.56 / 18.0 * 24 / 36,
                                                               rel=0.01)


# --- schema --------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", sorted(POPULATION_MODELS))
def test_every_population_model_is_cited_with_its_studied_range(key):
    m = POPULATION_MODELS[key]
    assert m["pmid"].isdigit() and m["doi"].startswith("10.")
    assert m["citation"] and m["cl_equation"] and m["v_equation"] and m["dosing_note"]
    rng = m["studied_range"]
    for k in ("gestational_age_weeks", "postnatal_age_days", "weight_kg", "temperature_c"):
        assert k in rng and rng[k].get("source"), (key, k)
    assert m["variability"]


# --- hypothermia: morphine (Frymoyer 2017) and refusals -----------------------------------------
MORPHINE = dict(drug="morphine", cl_adult_l_h=90.0, vd_adult_l=230.0, fm={"ugt2b7": 0.7},
                target_metric="css", adult_dose_mg_per_day=None)


def test_cooled_neonate_on_morphine_gets_the_frymoyer_2017_model():
    case = dict(COOLED_TERM, weight_kg=3.5)
    report = assess_critical_illness(therapeutic_hypothermia=True, **MORPHINE, **case)
    assert report["status"] == "population_model"
    assert report["model"]["pmid"] == "27225747"
    # Abstract: for a 3.5-kg neonate CL 0.77 L/h (CV 48%) and steady-state V 8.0 L (CV 49%).
    assert report["model"]["cl_l_h"] == pytest.approx(0.77, abs=0.01)
    assert report["model"]["vd_l"] == pytest.approx(8.0, abs=0.05)
    assert "5 µg/kg/h" in report["model"]["dosing_note"]
    assert "48.2%" in report["variability"]
    assert any("M6G" in f for f in report["flags"])
    r = _dose(report, **MORPHINE, **case)
    assert r.cl_child_l_h == pytest.approx(0.77, abs=0.01)


@pytest.mark.parametrize("change, why", [
    ({"gestational_age_weeks": 34.0, "postnatal_age_weeks": 2 / 7}, "gestational age"),
    ({"weight_kg": 1.5}, "weight"),                       # below the 1.82 kg studied
    ({"age_years": 4.0, "weight_kg": 16.0, "gestational_age_weeks": None,
      "postnatal_age_weeks": None}, "postnatal age"),     # not a cooled neonate
])
def test_hypothermia_outside_the_studied_population_is_refused_with_the_reason(change, why):
    case = {k: v for k, v in {**COOLED_TERM, "weight_kg": 3.5, **change}.items() if v is not None}
    report = assess_critical_illness(therapeutic_hypothermia=True, **MORPHINE, **case)
    assert report["status"] == "not_adjusted"
    assert why in report["reason"]
    assert report["population_model"] is None
    assert report["grade_cap"] == "C" and report["tdm_required"]
    assert any("NOT adjusted" in a for a in report["alerts"])


def test_hypothermia_for_a_drug_with_no_model_flags_without_changing_the_dose():
    case = dict(drug="vancomycin", cl_adult_l_h=5.0, vd_adult_l=50.0, fm={"renal_gfr": 0.9},
                target_metric="auc", adult_dose_mg_per_day=2000.0, **COOLED_TERM)
    report = assess_critical_illness(therapeutic_hypothermia=True, **case)
    assert report["status"] == "not_adjusted" and report["population_model"] is None
    assert report["grade_cap"] == "C"
    assert any("THERAPEUTIC HYPOTHERMIA" in a for a in report["alerts"])


def test_an_oral_route_or_an_interaction_refuses_the_model():
    oral = assess_critical_illness(therapeutic_hypothermia=True, **dict(GENTA, route="oral"),
                                   **COOLED_TERM)
    assert oral["status"] == "not_adjusted" and "route" in oral["reason"]
    mixed = assess_critical_illness(therapeutic_hypothermia=True, **MORPHINE,
                                    pathway_modifiers={"ugt2b7": 0.5}, **COOLED_TERM)
    assert mixed["status"] == "not_adjusted" and "interaction" in mixed["reason"]


# --- ECMO: flag only (no seeded pediatric ECMO model) ----------------------------------------
MIDAZ = dict(drug="midazolam", cl_adult_l_h=24.0, vd_adult_l=77.0, fm={"cyp3a4": 0.95},
             target_metric="css", adult_dose_mg_per_day=None, weight_kg=12.0, age_years=2.0)


def test_ecmo_without_a_model_leaves_the_dose_and_notes_sequestration_risk():
    report = assess_critical_illness(ecmo=True, dossier={"logp": 3.9, "protein_binding_percent": 97},
                                     **MIDAZ)
    assert report["conditions"] == ["ecmo"]
    assert report["status"] == "not_adjusted" and report["population_model"] is None
    assert report["grade_cap"] == "C" and report["tdm_required"]
    assert any(a.startswith("ECMO") and "NOT adjusted" in a for a in report["alerts"])
    note = report["sequestration_note"]
    assert "logP 3.9" in note and "protein binding 97%" in note and "23068416" in note
    assert note in report["flags"]


def test_ecmo_with_no_logp_or_binding_says_the_risk_was_not_assessed():
    report = assess_critical_illness(ecmo=True, **MIDAZ)
    assert "not assessed" in report["sequestration_note"]


def test_ecmo_with_hypothermia_never_stacks_models():
    report = assess_critical_illness(ecmo=True, therapeutic_hypothermia=True,
                                     serum_creatinine_mg_dl=0.9, **GENTA, **COOLED_TERM)
    assert report["conditions"] == ["ecmo", "therapeutic_hypothermia"]
    assert report["status"] == "not_adjusted" and report["population_model"] is None
    assert report["grade_cap"] == "C"
    assert report["sequestration_note"]


# --- review fixes: per-administration dose and the paper's dose ---------------------------------
def test_peak_dose_on_a_36h_interval_is_reported_per_administration_and_per_day():
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **GENTA, **COOLED_TERM)
    r = _dose(report, **GENTA, **COOLED_TERM)
    per_dose = 350.0 * 1.56 / 18.0                     # adult peak matched on the model's V
    out = result_to_dict(r)
    assert out["population_model"]["dose_mg_per_administration"] == pytest.approx(per_dose, rel=0.01)
    assert r.recommended_dose_mg_per_day == pytest.approx(per_dose * 24 / 36, rel=0.01)
    assert "every 36 h" in r.dose_basis


def test_a_dose_far_from_the_papers_dose_is_flagged_discordant():
    from engine.critical_illness import check_against_paper
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **GENTA, **COOLED_TERM)
    out = result_to_dict(_dose(report, **GENTA, **COOLED_TERM))
    check_against_paper(report, out)
    # ~9.2 mg/kg per dose vs 4-5 mg/kg every 36 h (Frymoyer 2013): above 1.5x the top.
    assert any(a.startswith("DISCORDANT") and "4–5 mg/kg" in a for a in report["alerts"])
    assert report["paper_dose_ratio"] > 1.5


def test_a_dose_inside_the_papers_band_is_not_flagged():
    from engine.critical_illness import check_against_paper
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **dict(GENTA, adult_dose_mg_per_day=180.0), **COOLED_TERM)
    out = result_to_dict(_dose(report, **dict(GENTA, adult_dose_mg_per_day=180.0), **COOLED_TERM))
    check_against_paper(report, out)              # 180 * 1.56/18 / 3.3 = 4.7 mg/kg per dose
    assert not any(a.startswith("DISCORDANT") for a in report["alerts"])


def test_ecmo_note_is_neutral_for_a_low_binding_hydrophilic_drug():
    report = assess_critical_illness(ecmo=True, dossier={"protein_binding_percent": 10}, **GENTA,
                                     weight_kg=20.0, age_years=6.0)
    assert "protein binding 10%" in report["sequestration_note"]
    assert "RISK" not in report["sequestration_note"]


def test_arc_alert_follows_the_renal_fraction_actually_applied():
    renal = {"status": "augmented", "renal_function_fraction": 1.7,
             "measured_crcl_ml_min_1_73m2": 180.0}
    case = dict(drug="vancomycin", cl_adult_l_h=5.0, vd_adult_l=50.0, fm={"renal_gfr": 0.9},
                target_metric="auc", adult_dose_mg_per_day=2000.0, weight_kg=30.0, age_years=10.0)
    raised = assess_critical_illness(renal=renal, renal_function_fraction=1.7, **case)
    assert raised["grade_cap"] == "B" and any("TDM REQUIRED" in a for a in raised["alerts"])
    kept = assess_critical_illness(renal=renal, renal_function_fraction=0.8, **case)
    assert not any("raised" in a for a in kept["alerts"])
    assert any("NOT applied" in f for f in kept["flags"])


def test_a_blocked_peak_dose_leaks_no_per_administration_amount():
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **GENTA, **COOLED_TERM)
    r = _dose(report, **dict(GENTA, toxic_dose_mg_per_kg_per_day=1.0), **COOLED_TERM)
    assert r.blocked
    out = result_to_dict(r)
    assert "dose_mg_per_administration" not in json.dumps(out)


def test_a_divided_adult_reference_is_matched_per_administration():
    # Adult 350 mg/day given every 8 h: one adult dose is 350 * 8/24; matched on V.
    report = assess_critical_illness(therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                                     **GENTA, **COOLED_TERM)
    r = _dose(report, **dict(GENTA, adult_interval_h=8.0), **COOLED_TERM)
    per_dose = 350.0 * 8 / 24 * 1.56 / 18.0
    assert r.population_model["dose_mg_per_administration"] == pytest.approx(per_dose, rel=0.01)
    assert r.recommended_dose_mg_per_day == pytest.approx(per_dose * 24 / 36, rel=0.01)


def test_an_augmented_renal_fraction_raises_glomerular_filtration_only():
    """#17: an ARC fraction above 1 applies to renal_gfr only; tubular secretion is not raised."""
    from engine.pk_engine import compute_pediatric_dose
    kw = dict(drug="hydrochlorothiazide", weight_kg=20.0, age_years=6.0, cl_adult_l_h=20.0,
              vd_adult_l=200.0, fm={"renal_secretion": 1.0}, target_metric="css",
              adult_dose_mg_per_day=25.0)
    normal = compute_pediatric_dose(**kw)
    arc = compute_pediatric_dose(renal_function_fraction=1.95, **kw)
    assert arc.recommended_dose_mg_per_day == normal.recommended_dose_mg_per_day
    impaired = compute_pediatric_dose(renal_function_fraction=0.5, **kw)
    assert impaired.recommended_dose_mg_per_day < normal.recommended_dose_mg_per_day
