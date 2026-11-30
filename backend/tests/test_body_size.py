"""Obesity size descriptors (#14): the weight a dose is built on, chosen by the clinician.

Expected weights are hand-worked from the published sources, not from the code:
  IBW  = CDC 2000 BMI-for-age P50 (bmiagerev.csv, column P50) x height(m)^2
         boy 120.5 mo: 16.64613844 kg/m^2; girl 180.5 mo: 19.9305662 kg/m^2
Run: python3 -m pytest -q tests/test_body_size.py
"""

import pytest

from engine.body_size import dosing_weight
from engine.pk_engine import compute_pediatric_dose

BOY_10Y = dict(weight_kg=55.0, height_cm=140.0, sex="male", age_years=10.0)
GIRL_15Y = dict(weight_kg=95.0, height_cm=165.0, sex="female", age_years=15.0)
VANCO = dict(drug="vancomycin", cl_adult_l_h=4.6, vd_adult_l=49.0, fm={"renal_gfr": 0.9},
             target_metric="auc", adult_dose_mg_per_day=2000.0)


def test_ideal_body_weight_uses_the_cdc_median_bmi_for_age_and_sex():
    assert dosing_weight("ibw", **BOY_10Y).weight_kg == pytest.approx(32.63, abs=0.1)
    assert dosing_weight("ibw", **GIRL_15Y).weight_kg == pytest.approx(54.26, abs=0.1)


def test_ideal_body_weight_cites_the_method_and_the_growth_table():
    cites = " ".join(dosing_weight("ibw", **BOY_10Y).citations)
    assert "PMID 17374798" in cites and "PMID 12043359" in cites


@pytest.mark.parametrize("missing, word", [("height_cm", "height"), ("sex", "sex")])
def test_ideal_body_weight_never_guesses_a_missing_input(missing, word):
    with pytest.raises(ValueError, match=word):
        dosing_weight("ibw", **{**BOY_10Y, missing: None})


@pytest.mark.parametrize("ages", [dict(age_years=1.5),
                                  dict(age_years=None, postnatal_age_weeks=30)])
def test_no_descriptor_other_than_tbw_under_two_years(ages):
    with pytest.raises(ValueError, match="2 years"):
        dosing_weight("ibw", **{**BOY_10Y, **ages})


def test_an_implausible_height_for_the_weight_is_refused_as_an_entry_error():
    with pytest.raises(ValueError, match="BMI"):
        dosing_weight("ibw", **{**BOY_10Y, "height_cm": 60.0})


def test_ideal_weight_dose_is_lower_than_the_total_weight_dose_for_an_obese_child():
    tbw = compute_pediatric_dose(**VANCO, **BOY_10Y)
    ibw = compute_pediatric_dose(**VANCO, **BOY_10Y, size_descriptor="ibw")
    assert ibw.body_size.descriptor == "ibw"
    assert ibw.body_size.weight_kg == pytest.approx(32.63, abs=0.1)
    assert ibw.weight_kg == 55.0  # the child's weight is never rewritten
    assert ibw.cl_child_l_h < tbw.cl_child_l_h
    assert ibw.vd_child_l < tbw.vd_child_l
    assert ibw.recommended_dose_mg_per_day < tbw.recommended_dose_mg_per_day


# ---- API (/pk, no key) --------------------------------------------------------------------
from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402

PK_BOY = {"drug": "vancomycin", "weight_kg": 55, "age_years": 10, "height_cm": 140,
          "sex": "male"}


def test_pk_reports_the_descriptor_the_dosing_weight_and_total_body_weight():
    body = TestClient(app).post("/pk", json={**PK_BOY, "size_descriptor": "ibw"}).json()
    size = body["body_size"]
    assert size["descriptor"] == "ibw"
    assert size["dosing_weight_kg"] == pytest.approx(32.63, abs=0.1)
    assert size["total_body_weight_kg"] == 55
    assert any("PMID 17374798" in c for c in size["citations"])


@pytest.mark.parametrize("case, word", [
    ({**PK_BOY, "size_descriptor": "ibw", "height_cm": None}, "height"),
    ({**PK_BOY, "size_descriptor": "ibw", "age_years": 1, "weight_kg": 14, "height_cm": 75},
     "2 years"),
])
def test_pk_refuses_a_descriptor_it_cannot_compute_with_a_reason(case, word):
    r = TestClient(app).post("/pk", json=case)
    assert r.status_code == 400
    assert word in r.json()["detail"]
