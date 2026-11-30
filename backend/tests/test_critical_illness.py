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
    assert cooled.recommended_dose_mg_per_day == pytest.approx(350.0 * 1.56 / 18.0, rel=0.01)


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
