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
    assert sweep(dict(PK, drug="vancomycin (uncached)")).status_code == 200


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
    # Uncached on both sides: the endpoint's LRU would make a repeat call trivially equal.
    from engine.calculator import calculator_sweep_uncached
    assert calculator_sweep_uncached(copy.deepcopy(PK)) == calculator_sweep_uncached(copy.deepcopy(PK))


def test_a_failed_uncertainty_band_is_flagged_not_silent(monkeypatch):
    import engine.calculator as calc

    def broken(**_):
        raise RuntimeError("internal-xyz-boom")
    monkeypatch.setattr(calc, "dose_uncertainty_interval", broken)
    def flag_of(body):
        return next(w for w in body["warnings"] if "no 90% band for the dose, clearance or half-life" in w)

    body = dose().json()
    assert body["recommended_dose_mg_per_kg_per_day"] > 0
    assert body["parameter_uncertainty"] is None
    assert "dominant parameter" in flag_of(body)
    assert "bound" not in flag_of(body)          # no bound was given, so no share went missing
    assert not any("internal-xyz-boom" in w for w in body["warnings"])   # no internals in a clinical flag

    bounded = copy.deepcopy(PK)
    bounded["toxic_dose_mg_per_kg_per_day"] = {"value": 60.0, "source": "PMID 12345678"}   # above this dose
    assert "past the toxic or effective bound" in flag_of(dose(pk=bounded).json())


def test_the_single_dose_band_is_reproducible():
    a, b = dose().json(), dose().json()
    assert a["parameter_uncertainty"] is not None and a == b


def test_renal_drug_sweep_rises_toward_adult_allometry_under_the_linear_line_in_neonates():
    pts = sweep().json()["points"]
    linear = 2000.0 / 70.0
    neonates = [p for p in pts if p["pma_weeks"] <= 44]
    assert neonates and all(p["weight_linear"] == linear and p["p50"] < linear for p in neonates)
    two_y = min(pts, key=lambda p: abs(p["age_years"] - 2))
    assert two_y["p50"] > 2 * neonates[0]["p50"]
    adult_allometric = linear * (pts[-1]["weight_kg"] / 70.0) ** -0.25
    assert abs(pts[-1]["p50"] / adult_allometric - 1) < 0.02, (pts[-1], adult_allometric)


def test_renal_drug_sweep_approaches_the_size_only_dose_monotonically():
    # Per kg, allometry gives a small child more than an adult, so the dose itself peaks in
    # childhood. What rises monotonically to 1 is the dose relative to the size-only
    # (allometric, fully mature) dose at that weight: the maturation the band is about.
    pts = sweep().json()["points"]
    linear = 2000.0 / 70.0
    term = [p for p in pts if p["gestational_age_weeks"] == 40]
    ratio = [p["p50"] / (linear * (p["weight_kg"] / 70.0) ** -0.25) for p in term]
    assert all(b >= a - 1e-9 for a, b in zip(ratio, ratio[1:])), ratio
    assert ratio[0] < 0.5 and ratio[-1] > 0.98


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


# ---------------------------------------------------------------------------
# Slice 4: what drives the band, obesity descriptor, co-medications, safety bounds.
# ---------------------------------------------------------------------------
MIDAZOLAM = {
    "drug": "midazolam", "target_metric": "css", "route": "iv",
    "cl_adult_l_h": {"value": 25.0, "source": "PMID 12345678"},
    "vd_adult_l": {"value": 70.0, "source": "PMID 12345678"},
    "adult_dose_mg_per_day": {"value": 100.0, "source": "PMID 12345678"},
    "fm": {"cyp3a4": {"value": 0.95, "source": "PMID 12345678"}},
}


def test_dose_names_the_parameter_that_drives_the_band():
    pu = dose().json()["parameter_uncertainty"]   # 42 wk PMA, near the renal TM50
    assert pu["dominant_parameter"]["key"] == "renal_gfr.tm50_weeks", pu["dominant_parameter"]
    assert pu["parameter_share"]["renal_gfr.tm50_weeks"] > 0.5


def test_obesity_descriptor_builds_the_dose_on_the_chosen_weight():
    child = {"age_years": 10, "weight_kg": 60, "height_cm": 140, "sex": "male"}
    tbw = dose(child=child).json()
    ibw = dose(child=dict(child, size_descriptor="ibw")).json()
    assert ibw["body_size"]["descriptor"] == "ibw"
    assert ibw["body_size"]["dosing_weight_kg"] < 60
    assert ibw["recommended_dose_mg_per_day"] < tbw["recommended_dose_mg_per_day"]
    r = dose(child={"age_years": 10, "weight_kg": 60, "size_descriptor": "ibw"})
    assert r.status_code == 400 and "height" in r.json()["detail"].lower()


def test_a_cited_inhibitor_lowers_the_dose_and_an_unknown_comedication_is_not_assessed():
    child = {"age_years": 6, "weight_kg": 20}
    plain = dose(MIDAZOLAM, child).json()
    inhibited = dose(MIDAZOLAM, child, comedications=["clarithromycin", "mysterymab"]).json()
    ix = inhibited["interactions"]
    assert inhibited["recommended_dose_mg_per_day"] < 0.5 * plain["recommended_dose_mg_per_day"]
    statuses = {c["name"]: c["status"] for c in ix["comedications"]}
    assert statuses["mysterymab"] == "not_assessed", statuses
    assert any("interaction." in k for k in
               inhibited["parameter_uncertainty"]["parameters_without_uncertainty"])


def test_the_sweep_applies_the_same_interaction_at_every_age():
    plain = sweep(MIDAZOLAM).json()["points"]
    inhibited = sweep(MIDAZOLAM, comedications=["clarithromycin"]).json()
    assert inhibited["interactions"]["pathway_modifiers"]["cyp3a4"] < 1
    assert "alerts" not in inhibited["interactions"]   # their strength is age-specific
    for a, b in zip(plain, inhibited["points"]):
        assert b["p50"] < a["p50"]


def test_a_dose_above_the_toxic_bound_is_withheld_and_the_bound_is_on_the_sweep():
    pk = copy.deepcopy(PK)
    pk["toxic_dose_mg_per_kg_per_day"] = {"value": 20.0, "source": "PMID 12345678"}
    body = dose(pk, child={"age_years": 1, "weight_kg": 10}).json()
    assert body["blocked"] and "TOXIC" in body["block_reason"]
    sw = sweep(pk).json()
    assert sw["toxic_dose_mg_per_kg_per_day"] == 20.0
    over = [p for p in sw["points"] if p["p50"] > 20.0]
    assert over and all(p["share_above_toxic"] > 0.5 for p in over)
    assert len(sw["alerts"]) == 1 and "toxic" in sw["alerts"][0]
    assert f"at {len(over)} of {len(sw['points'])} ages" in sw["alerts"][0]
    assert "youngest" in sw["alerts"][0] and "oldest" in sw["alerts"][0]


def test_oral_without_bioavailability_is_a_stop_and_the_sweep_has_no_band():
    pk = dict(copy.deepcopy(PK), route="oral")
    assert dose(pk).json()["blocked"]
    sw = sweep(pk).json()
    assert all(p["p50"] is None and p["n_valid"] == 0 for p in sw["points"])
    assert sw["blocked"] and "bioavailability" in sw["block_reason"]


def test_the_chosen_weight_row_matches_the_dose_shown_with_an_interaction():
    child = {"age_years": 10, "weight_kg": 60, "height_cm": 140, "sex": "male",
             "size_descriptor": "ibw"}
    body = dose(MIDAZOLAM, child, comedications=["clarithromycin"]).json()
    row = next(w for w in body["body_size"]["comparison"] if w["descriptor"] == "ibw")
    assert abs(row["dose_mg_per_day"] - body["recommended_dose_mg_per_day"]) < 0.01, (row, body)
