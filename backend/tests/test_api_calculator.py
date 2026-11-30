"""Web dosing calculator (issue #16): deterministic, no API key, user-supplied PK with a
source on every value. Tested through the FastAPI client, the seam the page uses."""

import copy

from fastapi.testclient import TestClient

from api.main import app
from engine.pk_engine import compute_pediatric_dose

client = TestClient(app)

# A renally cleared drug typed in by a clinician. Numbers only need to be plausible, and the
# sources are format-valid placeholders (the endpoint checks form, not content).
PK = {
    "drug": "vancomycin",
    "target_metric": "auc",
    "route": "iv",
    "cl_adult_l_h": {"value": 4.6, "source": "PMID 12345678"},
    "vd_adult_l": {"value": 49.0, "source": "doi:10.1000/example.1"},
    "adult_dose_mg_per_day": {"value": 2000.0, "source": "setid 00000000-0000-4000-8000-000000000001"},
    "fm": {"renal_gfr": {"value": 0.9, "source": "PMID 12345678"}},
}
NEONATE = {"age_years": 0.02, "weight_kg": 3.5, "pma_weeks": 42}


def dose(pk=PK, child=NEONATE, **extra):
    return client.post("/calculator/dose", json={"pk": pk, "child": child, **extra})


def test_dose_is_the_engine_dose_with_a_band_and_is_ungraded():
    r = dose()
    assert r.status_code == 200, r.text
    body = r.json()
    engine = compute_pediatric_dose(
        drug="vancomycin", weight_kg=3.5, cl_adult_l_h=4.6, vd_adult_l=49.0,
        fm={"renal_gfr": 0.9}, target_metric="auc", age_years=0.02, pma_weeks=42,
        adult_dose_mg_per_day=2000.0, route="iv")
    assert body["graded"] is False and body["pk_source"] == "user"
    assert "grade" not in body
    assert abs(body["recommended_dose_mg_per_kg_per_day"]
               - engine.recommended_dose_mg_per_kg_per_day) < 1e-3
    q = body["parameter_uncertainty"]["dose_mg_per_kg_per_day"]
    assert q["p05"] <= body["recommended_dose_mg_per_kg_per_day"] <= q["p95"]
    for k in ("cl_child_l_h", "half_life_h"):
        assert body["parameter_uncertainty"][k]["p05"] <= body["parameter_uncertainty"][k]["p95"]


def test_a_value_without_a_valid_looking_source_is_refused_naming_the_field():
    for field, bad in (("cl_adult_l_h", ""), ("vd_adult_l", "Goodman & Gilman"),
                       ("adult_dose_mg_per_day", "PMID 123456789")):
        pk = copy.deepcopy(PK)
        pk[field]["source"] = bad
        r = dose(pk)
        assert r.status_code == 400, (field, r.text)
        assert field in r.json()["detail"], r.text
    pk = copy.deepcopy(PK)
    del pk["fm"]["renal_gfr"]["source"]
    r = dose(pk)
    assert r.status_code == 400 and "fm.renal_gfr" in r.json()["detail"], r.text


def test_pmid_doi_and_dailymed_set_id_forms_are_accepted():
    for src in ("12345678", "PMID: 12345678", "10.1000/example.2",
                "https://doi.org/10.1000/example.3", "doi:10.1000/example-4",
                "00000000-0000-4000-8000-000000000001"):
        pk = copy.deepcopy(PK)
        pk["cl_adult_l_h"]["source"] = src
        assert dose(pk).status_code == 200, src


def test_an_unknown_pathway_is_refused_with_the_known_ones():
    pk = copy.deepcopy(PK)
    pk["fm"] = {"cyp2c19": {"value": 0.9, "source": "PMID 12345678"}}
    r = dose(pk)
    assert r.status_code == 400
    assert "cyp2c19" in r.json()["detail"] and "renal_gfr" in r.json()["detail"]


def test_runs_without_an_api_key_and_never_opens_eval_data(monkeypatch):
    import builtins
    real_open = builtins.open

    def guarded_open(path, *a, **kw):
        assert "eval_data" not in str(path), f"calculator opened {path}"
        return real_open(path, *a, **kw)

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(builtins, "open", guarded_open)
    assert dose().status_code == 200


def test_calculator_module_does_not_mention_eval_data():
    import inspect
    import engine.calculator
    assert "eval_data" not in inspect.getsource(engine.calculator)
