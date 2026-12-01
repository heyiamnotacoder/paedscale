"""The no-key /pk engine check accepts the critical-illness inputs (issue #17)."""

import pytest
from fastapi.testclient import TestClient

from api.main import app

COOLED = {"drug": "gentamicin", "weight_kg": 3.3, "age_years": 0.0,
          "gestational_age_weeks": 40.0, "postnatal_age_weeks": 2 / 7}


def _pk(case, status=200):
    r = TestClient(app).post("/pk", json=case)
    assert r.status_code == status, r.text
    return r.json()


@pytest.mark.parametrize("case", [
    COOLED,
    {"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0, "height_cm": 115.0,
     "serum_creatinine_mg_dl": 0.4},
    {"drug": "midazolam", "weight_kg": 12.0, "age_years": 2.0, "comedications": ["fluconazole"]},
])
def test_defaults_give_the_same_response_as_before(case):
    base = _pk(case)
    assert "critical_illness" not in base
    same = _pk(dict(case, ecmo=False, therapeutic_hypothermia=False,
                    measured_crcl_ml_min_1_73m2=None))
    assert same == base


def test_cooled_neonate_on_gentamicin_uses_the_population_model():
    base, cooled = _pk(COOLED), _pk(dict(COOLED, therapeutic_hypothermia=True,
                                         serum_creatinine_mg_dl=0.9))
    ci = cooled["critical_illness"]
    assert ci["status"] == "population_model" and ci["model"]["pmid"] == "23553582"
    assert cooled["cl_child_l_h"] == pytest.approx(0.118, abs=0.0015)  # Frymoyer 2013
    assert cooled["suggested_interval_h"] == 36
    assert cooled["population_model"]["pmid"] == "23553582"
    assert cooled["cl_child_l_h"] != base["cl_child_l_h"]
    # The maturation band does not apply; the paper's variability is reported instead.
    assert cooled["parameter_uncertainty"] is None
    assert "16.1%" in ci["variability"]


def test_measured_crcl_must_be_positive():
    _pk(dict(COOLED, measured_crcl_ml_min_1_73m2=0), status=422)


ARC_CHILD = {"drug": "vancomycin", "weight_kg": 30.0, "age_years": 10.0, "height_cm": 135.0}


def test_measured_arc_raises_the_dose_with_tdm_and_a_grade_cap():
    base = _pk(ARC_CHILD)
    arc = _pk(dict(ARC_CHILD, measured_crcl_ml_min_1_73m2=180.0))
    assert arc["renal_assessment"]["status"] == "augmented"
    assert arc["recommended_dose_mg_per_day"] > base["recommended_dose_mg_per_day"]
    ci = arc["critical_illness"]
    assert ci["grade_cap"] == "B"
    assert any("TDM REQUIRED" in a and "28640009" in a for a in ci["alerts"])


def test_renal_assessment_shape_is_unchanged_without_measured_clearance():
    case = dict(ARC_CHILD, serum_creatinine_mg_dl=0.4)
    ra = _pk(case)["renal_assessment"]
    assert "measured_crcl_ml_min_1_73m2" not in ra
