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
                       ("adult_dose_mg_per_day", "PMID 12")):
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


def test_calculator_code_never_imports_or_names_eval_data():
    import inspect
    import pathlib
    import re
    import api.main
    import engine.calculator
    import engine.growth
    root = pathlib.Path(__file__).resolve().parents[1]
    for pkg in ("engine", "api", "agents", "retrieval"):
        for f in (root / pkg).rglob("*.py"):
            assert not re.search(r"^\s*(from|import)\s+eval_data\b", f.read_text(), re.M), f
    for code in (engine.calculator, engine.growth, api.main.calculator_dose_endpoint,
                 api.main.calculator_sweep_endpoint, api.main._enforce_sources):
        assert "eval_data" not in inspect.getsource(code), code


# ---------------------------------------------------------------------------
# Age sweep: dose per kg across age, 90% band, weight-linear line for contrast.
# ---------------------------------------------------------------------------
def sweep(pk=PK, **extra):
    return client.post("/calculator/sweep", json={"pk": pk, **extra})


def test_sweep_spans_preterm_to_18_years_with_ordered_bands():
    r = sweep()
    assert r.status_code == 200, r.text
    body = r.json()
    pts = body["points"]
    assert 35 <= len(pts) <= 45
    assert pts[0]["pma_weeks"] == 24 and abs(pts[-1]["age_years"] - 18) < 1e-6
    assert all(b["pma_weeks"] > a["pma_weeks"] for a, b in zip(pts, pts[1:]))
    for p in pts:
        assert p["p05"] <= p["p50"] <= p["p95"], p
    assert body["graded"] is False and body["pk_source"] == "user"
    assert body["growth_reference"], "weights must cite their growth reference"


def test_sweep_is_reproducible():
    assert sweep().json() == sweep().json()


def test_renal_drug_sweep_rises_toward_adult_allometry_under_the_linear_line_in_neonates():
    pts = sweep().json()["points"]
    linear = 2000.0 / 70.0
    neonates = [p for p in pts if p["pma_weeks"] <= 44]
    assert neonates and all(p["weight_linear"] == linear and p["p50"] < linear for p in neonates)
    two_y = min(pts, key=lambda p: abs(p["age_years"] - 2))
    assert two_y["p50"] > 2 * neonates[0]["p50"]
    adult_allometric = linear * (pts[-1]["weight_kg"] / 70.0) ** -0.25
    assert abs(pts[-1]["p50"] / adult_allometric - 1) < 0.02, (pts[-1], adult_allometric)


def test_sweep_band_at_a_grid_age_is_the_single_dose_band_with_the_same_draws():
    from engine.calculator import SWEEP_DRAWS
    from engine.uncertainty import dose_uncertainty_interval
    p = sweep().json()["points"][10]
    band = dose_uncertainty_interval(
        n_draws=SWEEP_DRAWS, drug="vancomycin", weight_kg=p["weight_kg"], cl_adult_l_h=4.6,
        vd_adult_l=49.0, fm={"renal_gfr": 0.9}, target_metric="auc",
        adult_dose_mg_per_day=2000.0, age_years=p["age_years"],
        gestational_age_weeks=p["gestational_age_weeks"],
        postnatal_age_weeks=p["postnatal_age_weeks"])["dose_mg_per_kg_per_day"]
    for k in ("p05", "p50", "p95"):
        assert abs(p[k] - band[k]) < 1e-9, (k, p[k], band[k])


def test_sweep_refuses_unsourced_pk_like_the_dose():
    pk = copy.deepcopy(PK)
    pk["vd_adult_l"]["source"] = "textbook"
    r = sweep(pk)
    assert r.status_code == 400 and "vd_adult_l" in r.json()["detail"]


def test_an_engine_safety_stop_comes_back_as_a_stop_not_a_server_error():
    pk = copy.deepcopy(PK)
    pk["fm"]["cyp3a4"] = {"value": 0.5, "source": "PMID 12345678"}   # fm sums to 1.4
    r = dose(pk, child={"age_years": 6, "weight_kg": 20})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["blocked"] and "SAFETY STOP" in body["block_reason"]
    assert body["recommended_dose_mg_per_kg_per_day"] is None and body["half_life_h"] is None
