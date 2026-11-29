"""Target-concentration regimen reaches the agent tool and the final recommendation
(deterministic; no API key, no network)."""

import json

from agents.agent import _build_compute, _build_target_regimen, _normalize_case, attach_target_regimen

VANCO_DOSSIER = {"cl_adult_l_h": 4.2, "vd_adult_l": 49.0, "fm": {"renal_gfr": 0.95},
                 "typical_adult_dose_mg_per_day": 2000.0, "target_metric": "auc"}
GENTA_DOSSIER = {"cl_adult_l_h": 5.4, "vd_adult_l": 17.5, "fm": {"renal_gfr": 1.0},
                 "typical_adult_dose_mg_per_day": 350.0, "target_metric": "cmax"}


def _state(dossier):
    return {"pk_ok": True, "pk_block_reason": None, "blocked_reason": None,
            "last_compute_renal_frac": None, "last_dossier": dict(dossier)}


def _child(drug="vancomycin"):
    return _normalize_case({"drug": drug, "age_years": 6.0, "weight_kg": 20.0})


def test_the_tool_solves_from_the_last_engine_call_and_is_json_safe():
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    out = _build_target_regimen(state)({})
    assert out["available"] is True and out["target_id"] == "vancomycin_auc24"
    assert "DECISION SUPPORT ONLY" in out["label"]
    # 500 × 1.6396 L/h (worked in test_target_concentration) = 819.8 mg/day
    assert abs(out["regimen"]["daily_dose_mg"] - 819.8) < 0.2
    assert state["last_target_regimen"] == out
    json.dumps(out, allow_nan=False)


def test_the_tool_refuses_before_the_engine_has_run():
    out = _build_target_regimen(_state(VANCO_DOSSIER))({})
    assert "error" in out and "compute_pediatric_dose" in out["error"]


def test_a_wrong_target_or_uncited_volume_comes_back_as_a_tool_error():
    case, state = _child("gentamicin"), _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 20.0, "age_years": 6.0})
    tool = _build_target_regimen(state)
    assert "error" in tool({"target_id": "gentamicin_neonate"})
    assert "error" in tool({"vd_l_per_kg": 0.3})
    state["last_dossier"]["citations"] = [{"claim": "pediatric Vd 0.3 L/kg", "source": "PMID: 12345678"}]
    assert "error" in tool({"vd_l_per_kg": 0.35, "vd_citation": 0})  # not the value the citation reports
    ok = tool({"vd_l_per_kg": 0.3, "vd_citation": 0})
    assert any("supplied by the agent" in w for w in ok["warnings"]), ok["warnings"]
    assert ok["predicted_pk"]["vd_l"] == 6.0


def test_a_new_engine_call_clears_a_stale_regimen():
    case, state = _child(), _state(VANCO_DOSSIER)
    compute = _build_compute(case, state)
    compute({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    _build_target_regimen(state)({})
    compute({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    assert state.get("last_target_regimen") is None


def test_the_recommendation_gets_the_default_regimen_when_the_model_did_not_ask():
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    rec = attach_target_regimen({"blocked": False, "final_dose_mg_per_kg_per_day": 40.0}, state)
    assert rec["target_regimen"]["target_id"] == "vancomycin_auc24"


def test_no_regimen_on_a_blocked_recommendation_or_a_drug_without_a_target():
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    assert attach_target_regimen({"blocked": True}, state)["target_regimen"] is None
    case, state = _child("cefazolin"), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "cefazolin", "weight_kg": 20.0, "age_years": 6.0})
    assert attach_target_regimen({"blocked": False}, state)["target_regimen"] is None


def test_run_case_attaches_the_regimen_to_the_final_recommendation():
    """End to end through the orchestrator loop with a scripted model (no key, no network)."""
    from types import SimpleNamespace as NS
    from unittest.mock import patch

    usage = NS(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    tool = lambda i, name, inp: NS(type="tool_use", id=i, name=name, input=inp)
    script = iter([
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t1", "compute_pediatric_dose", {"drug": "vancomycin", "weight_kg": 3.4, "pma_weeks": 41})]),
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t2", "compute_target_regimen", {"aim": 450})]),
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t3", "submit_recommendation", {"drug": "vancomycin", "grade": "B", "blocked": False,
                                                 "final_dose_mg_per_kg_per_day": 30.0, "flags": []})]),
    ])
    fake = NS(messages=NS(create=lambda **kw: next(script)))
    with patch("agents.agent.Anthropic", return_value=fake), \
         patch("agents.agent.PK_CACHE.get", return_value={"dossier": dict(VANCO_DOSSIER)}):
        from agents.agent import run_case
        out = run_case({"drug": "vancomycin", "indication": "sepsis", "age_years": 0.02,
                        "weight_kg": 3.4, "pma_weeks": 41})
    reg = out["recommendation"]["target_regimen"]
    assert reg["target_id"] == "vancomycin_auc24_infant" and reg["aim"] == 450


def test_no_regimen_on_a_grade_d_recommendation():
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    assert attach_target_regimen({"blocked": False, "grade": "D"}, state)["target_regimen"] is None


def test_a_regimen_far_from_the_recommended_dose_is_flagged():
    # The regimen is ~41 mg/kg/day (819.8 mg / 20 kg); 15 mg/kg/day is outside 0.67–1.5×.
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    far = attach_target_regimen({"blocked": False, "final_dose_mg_per_kg_per_day": 15.0}, state)
    assert any("recommended dose" in w.lower() for w in far["target_regimen"]["warnings"])
    near = attach_target_regimen({"blocked": False, "final_dose_mg_per_kg_per_day": 40.0}, state)
    assert not any("recommended dose" in w.lower() for w in near["target_regimen"]["warnings"])


def test_tool_inputs_that_break_the_maths_come_back_as_errors_not_crashes():
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    tool = _build_target_regimen(state)
    for bad in ({"interval_h": 1e6}, {"interval_h": 1e300},
                {"vd_l_per_kg": 1e-9, "vd_citation": 0}, {"vd_l_per_kg": True, "vd_citation": 0},
                {"vd_l_per_kg": 5.0, "vd_citation": 0}):
        out = tool(bad)
        assert "error" in out, (bad, out)


def test_a_pediatric_volume_needs_a_pmid_or_doi():
    case, state = _child("gentamicin"), _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 20.0, "age_years": 6.0})
    state["last_dossier"]["citations"] = [{"claim": "Vd", "source": "trust me"}]
    assert "error" in _build_target_regimen(state)({"vd_l_per_kg": 0.3, "vd_citation": 0})


def test_a_pediatric_volume_must_point_at_a_retrieved_dossier_citation():
    # The model cannot write its own source: it picks a citation the retrieval subagent returned.
    touw = "Touw DJ. Clin Pharmacokinet. 2009;48(2):71-88. PMID: 19271781."
    case, state = _child("gentamicin"), _state(dict(GENTA_DOSSIER, citations=[
        {"claim": "adult CL", "source": "openFDA label"},
        {"claim": "pediatric gentamicin Vd 0.4 L/kg", "source": touw},
        {"claim": "adult CL 5 L/h; see PMID 22222222", "source": "openFDA label"},
        {"claim": "pediatric Vd 0.45 L/kg", "source": "Example. PMCID: PMC1234567"}]))
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 20.0, "age_years": 6.0})
    tool = _build_target_regimen(state)
    for bad in ({"vd_l_per_kg": 0.4}, {"vd_l_per_kg": 0.4, "vd_citation": 4},
                {"vd_l_per_kg": 0.4, "vd_citation": 2},  # a PMID in the claim is not the source
                {"vd_l_per_kg": 1.5, "vd_citation": 1},  # the citation reports 0.4, not 1.5
                {"vd_l_per_kg": "0.4", "vd_citation": 1}, {"vd_l_per_kg": True, "vd_citation": 1},
                {"vd_l_per_kg": 0.4, "vd_citation": -1}, {"vd_l_per_kg": 0.4, "vd_citation": True},
                {"vd_l_per_kg": 0.4, "vd_citation": 0},  # a citation without a PMID or DOI
                {"vd_l_per_kg": 0.4, "vd_source": "PMID 99999999"}):
        assert "error" in tool(bad), bad
    ok = tool({"vd_l_per_kg": 0.4, "vd_citation": 1})
    assert ok["available"] is True and touw in ok["predicted_pk"]["vd_basis"], ok["predicted_pk"]
    assert tool({"vd_l_per_kg": 0.45, "vd_citation": 3})["available"] is True


def test_the_volume_error_reads_sensibly_with_no_citations():
    case, state = _child("gentamicin"), _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 20.0, "age_years": 6.0})
    err = _build_target_regimen(state)({"vd_l_per_kg": 0.4, "vd_citation": 0})["error"]
    assert "-1" not in err and "no citations" in err, err


def test_a_discordant_daily_dose_in_mg_is_flagged_too():
    # 819.8 mg/day regimen vs 300 mg/day recommended (15 mg/kg/day at 20 kg): 2.7×.
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    rec = attach_target_regimen({"blocked": False, "final_dose_mg_per_day": 300.0}, state)
    warns, alerts = rec["target_regimen"]["warnings"], rec["target_regimen"]["alerts"]
    assert warns[0].startswith("DISCORDANT") and alerts[0] == warns[0], warns


def test_only_the_number_stated_as_the_pediatric_vd_in_l_per_kg_counts():
    from agents.agent import _vd_citation_problem
    cite = lambda claim: [{"claim": claim, "source": "PMID 19271781"}]
    for claim, vd in (("pediatric Vd 0.3 L/kg; CL 1.2 mL/min/kg", 1.2),
                      ("Vd 0.3 L/kg (range 0.2-1.4)", 1.4),
                      ("Vd 0.3 L/kg in 1.5 yr olds", 1.5),
                      ("adult Vd 0.25 L/kg", 0.25),
                      ("Neonatal gentamicin Vd 1.2 L (mean weight 3 kg)", 1.2),
                      ("Vd 0.7 L/kg in children aged 1 year", 1.0),
                      ("CL 0.4 L/h/kg; Vd 0.7 L/kg", 0.4),
                      ("Vd 0.25 L/kg in healthy volunteers", 0.25),
                      ("Vd in rats 0.3 L/kg", 0.3),
                      ("infant volume 0.4 L/kg/h", 0.4),
                      ("Vd and CL were 0.1 L/kg/h and 0.3 L/kg in children", 0.1),
                      ("Vd up to 1.4 L/kg in children", 1.4),
                      ("Vd increased by 0.3 L/kg in neonates", 0.3),
                      ("Vd/F 2.0 L/kg in children", 2.0)):
        assert _vd_citation_problem(cite(claim), 0, vd), (claim, vd)
    for claim, vd in (("pediatric Vd 0.3 L/kg; CL 1.2 mL/min/kg", 0.3),
                      ("Neonatal volume of distribution 0.45 L/kg", 0.45),
                      ("Vd = 0.62 L/kg (preterm)", 0.62),
                      ("In neonates Vd was 0.3 ± 0.1 L/kg", 0.3)):
        assert _vd_citation_problem(cite(claim), 0, vd) is None, (claim, vd)
    assert _vd_citation_problem({"0": cite("Vd 0.3 L/kg")[0]}, 0, 0.3)  # not a list: refused
