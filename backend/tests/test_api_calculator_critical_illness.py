"""Critical illness in the web calculator (issue #17, user story 14): the same inputs as /pk, on
one child's dose. The age sweep has no child, so it takes none of them. No key, no network."""

import copy

import pytest
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

GENTAMICIN = {
    "drug": "gentamicin",
    "target_metric": "cmax",
    "route": "iv",
    "cl_adult_l_h": {"value": 5.4, "source": "PMID 12345678"},
    "vd_adult_l": {"value": 18.0, "source": "doi:10.1000/example.1"},
    "adult_dose_mg_per_day": {"value": 350.0, "source": "setid 00000000-0000-4000-8000-000000000001"},
    "fm": {"renal_gfr": {"value": 0.95, "source": "PMID 12345678"}},
}
COOLED = {"age_years": 0.0, "weight_kg": 3.3, "gestational_age_weeks": 40.0,
          "postnatal_age_weeks": 2 / 7}
SCHOOL = {"age_years": 10.0, "weight_kg": 30.0, "height_cm": 135.0}


def dose(child, pk=GENTAMICIN):
    r = client.post("/calculator/dose", json={"pk": pk, "child": child})
    assert r.status_code == 200, r.text
    return r.json()


def test_defaults_leave_the_calculator_dose_unchanged():
    plain = dose(COOLED)
    assert "critical_illness" not in plain and "renal_assessment" not in plain
    same = dose(dict(COOLED, ecmo=False, therapeutic_hypothermia=False,
                     measured_crcl_ml_min_1_73m2=None, serum_creatinine_mg_dl=None))
    assert same == plain


def test_hypothermia_uses_the_population_model_and_stays_ungraded():
    out = dose(dict(COOLED, therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9))
    ci = out["critical_illness"]
    assert ci["status"] == "population_model" and ci["model"]["pmid"] == "23553582"
    assert out["cl_child_l_h"] == pytest.approx(0.118, abs=0.0015)
    assert out["suggested_interval_h"] == 36
    assert out["parameter_uncertainty"] is None
    assert out["graded"] is False


def test_ecmo_is_flagged_and_does_not_change_the_dose():
    plain = dose(SCHOOL)
    out = dose(dict(SCHOOL, ecmo=True))
    assert out["critical_illness"]["status"] == "not_adjusted"
    assert out["recommended_dose_mg_per_day"] == plain["recommended_dose_mg_per_day"]
    assert "circuit loss not assessed" in out["critical_illness"]["sequestration_note"]


def test_a_measured_augmented_clearance_raises_an_exposure_matched_dose():
    vanco = dict(copy.deepcopy(GENTAMICIN), drug="vancomycin", target_metric="auc")
    plain = dose(SCHOOL, vanco)
    out = dose(dict(SCHOOL, measured_crcl_ml_min_1_73m2=180.0), vanco)
    assert out["renal_assessment"]["status"] == "augmented"
    assert out["cl_child_l_h"] > plain["cl_child_l_h"]
    assert out["recommended_dose_mg_per_day"] > plain["recommended_dose_mg_per_day"]
    assert out["critical_illness"]["tdm_required"] is True


def test_a_creatinine_safety_stop_is_refused():
    r = client.post("/calculator/dose", json={"pk": GENTAMICIN,
                                              "child": dict(SCHOOL, serum_creatinine_mg_dl=11.0)})
    assert r.status_code == 400


def test_a_non_positive_measured_clearance_is_a_422():
    r = client.post("/calculator/dose", json={"pk": GENTAMICIN,
                                              "child": dict(SCHOOL, measured_crcl_ml_min_1_73m2=0)})
    assert r.status_code == 422


def test_the_sweep_takes_no_critical_illness_input():
    pk = copy.deepcopy(GENTAMICIN)
    r = client.post("/calculator/sweep", json={"pk": pk, "therapeutic_hypothermia": True})
    assert r.status_code == 200, r.text
    assert "critical_illness" not in r.json()
