"""The no-key /pk engine check accepts co-medications (issue #15)."""

import pytest
from fastapi.testclient import TestClient

from api.main import app

CHILD = {"drug": "clindamycin", "weight_kg": 20.0, "age_years": 6.0}


def _pk(**extra):
    r = TestClient(app).post("/pk", json=dict(CHILD, **extra))
    assert r.status_code == 200, r.text
    return r.json()


def test_no_comedications_gives_the_same_response_as_before():
    base = _pk()
    assert "interactions" not in base
    assert _pk(comedications=None) == base
    assert _pk(comedications=[]) == base


def test_a_cited_inhibitor_adjusts_the_dose_and_reports_why():
    base, hit = _pk(), _pk(comedications=["clarithromycin"])
    ix = hit["interactions"]
    assert ix["auc_ratio"] > 1
    assert ix["unadjusted_dose_mg_per_day"] == pytest.approx(base["recommended_dose_mg_per_day"], abs=0.01)
    assert hit["recommended_dose_mg_per_day"] == pytest.approx(ix["adjusted_dose_mg_per_day"], abs=0.01)
    assert hit["recommended_dose_mg_per_day"] < base["recommended_dose_mg_per_day"]
    assert hit["pathways"][0]["interaction_modifier"] == pytest.approx(0.06)
    assert "interaction.clarithromycin.CYP3A4.IR" in \
        hit["parameter_uncertainty"]["parameters_without_uncertainty"]


def test_an_unknown_comedication_is_reported_and_changes_nothing_else():
    base, hit = _pk(), _pk(comedications=["paracetamol"])
    assert hit["interactions"]["comedications"][0]["status"] == "not_assessed"
    assert {k: v for k, v in hit.items() if k != "interactions"} == base


def test_comedications_and_a_size_descriptor_work_together():
    tall = dict(CHILD, weight_kg=40.0, height_cm=130.0, sex="male")
    r = TestClient(app).post("/pk", json=dict(tall, size_descriptor="ibw",
                                               comedications=["clarithromycin"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["body_size"]["descriptor"] == "ibw"
    ibw_only = TestClient(app).post("/pk", json=dict(tall, size_descriptor="ibw")).json()
    # The unadjusted dose is the IBW dose: size first, then the interaction on top.
    assert body["interactions"]["unadjusted_dose_mg_per_day"] == pytest.approx(
        ibw_only["recommended_dose_mg_per_day"], abs=0.01)
    assert body["recommended_dose_mg_per_day"] < ibw_only["recommended_dose_mg_per_day"]
