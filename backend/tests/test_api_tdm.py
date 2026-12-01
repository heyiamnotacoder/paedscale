"""POST /tdm: Bayesian dose refinement from measured levels (issue #18). Deterministic, no key.
Tested through the FastAPI client, the seam the page and the prospective validation use."""

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

Q6H = [{"time_h": 6.0 * i, "dose_mg": 300.0, "infusion_h": 1.0} for i in range(12)]
BODY = {
    "drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0,
    "prior": {"cl_l_h": 2.0, "vd_l": 14.0, "basis": "PaedScale target-concentration card"},
    "doses": Q6H,
    "levels": [{"time_h": 71.9, "conc_mg_l": 9.0}],
}


def post(**changes):
    return client.post("/tdm", json={**BODY, **changes})


def test_tdm_returns_individual_estimates_and_a_refined_regimen():
    r = post()
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["available"] is True
    ind = out["individual"]
    assert ind["cl_ci90"][0] < ind["cl_l_h"] < ind["cl_ci90"][1]
    assert out["refined"]["regimen"]["interval_h"] > 0
    assert 0.0 <= out["refined"]["pta"] <= 1.0
    assert out["levels"][0]["observed_mg_l"] == 9.0
    assert len(out["curve"]["times_h"]) == len(out["curve"]["individual_mg_l"])
    assert "pharmacist review" in out["label"].lower()


def test_impossible_entries_are_a_400_naming_every_reason():
    r = post(levels=[{"time_h": 10.0, "conc_mg_l": -1.0}, {"time_h": 5.0, "conc_mg_l": 4.0}])
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "above zero" in detail and "order" in detail


def test_unusable_ages_are_a_400():
    r = post(age_years=0.0, pma_weeks=10.0)
    assert r.status_code == 400


def test_a_drug_without_cited_variability_is_refused_not_an_error():
    r = post(drug="amikacin")
    assert r.status_code == 200
    assert r.json()["available"] is False
    assert "cite" in r.json()["reason"].lower()


def test_same_request_same_answer():
    assert post().json() == post().json()
