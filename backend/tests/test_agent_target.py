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


def test_a_wrong_target_comes_back_as_a_tool_error():
    case, state = _child("gentamicin"), _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 20.0, "age_years": 6.0})
    assert "error" in _build_target_regimen(state)({"target_id": "gentamicin_neonate"})


def test_the_model_cannot_supply_a_pediatric_volume():
    # A model-chosen Vd cannot be tied to a source reliably, so the tool takes none: the
    # adult-scaled volume is used and, for a peak target, flagged as likely too low.
    case, state = _child("gentamicin"), _state(dict(GENTA_DOSSIER, citations=[
        {"claim": "pediatric gentamicin Vd 0.4 L/kg in children", "source": "PMID 19271781"}]))
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 20.0, "age_years": 6.0})
    tool = _build_target_regimen(state)
    for args in ({"vd_l_per_kg": 0.4}, {"vd_l_per_kg": 0.4, "vd_citation": 0},
                 {"vd_l_per_kg": 0.4, "vd_source": "PMID 19271781"}):
        out = tool(args)
        assert "error" in out and "volume" in out["error"].lower(), (args, out)
    ok = tool({})
    assert ok["predicted_pk"]["vd_basis"].startswith("adult")
    assert any("likely too LOW" in a for a in ok["alerts"]), ok["alerts"]
    schema = next(t for t in __import__("agents.agent", fromlist=["TOOLS"]).TOOLS
                  if t["name"] == "compute_target_regimen")["input_schema"]["properties"]
    assert not {"vd_l_per_kg", "vd_citation", "vd_source"} & set(schema)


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
    for bad in ({"interval_h": 1e6}, {"interval_h": 1e300}, {"interval_h": True},
                {"aim": float("nan")}, {"aim": "500"}):
        out = tool(bad)
        assert "error" in out, (bad, out)


def test_a_discordant_daily_dose_in_mg_is_flagged_too():
    # 819.8 mg/day regimen vs 300 mg/day recommended (15 mg/kg/day at 20 kg): 2.7×.
    case, state = _child(), _state(VANCO_DOSSIER)
    _build_compute(case, state)({"drug": "vancomycin", "weight_kg": 20.0, "age_years": 6.0})
    rec = attach_target_regimen({"blocked": False, "final_dose_mg_per_day": 300.0}, state)
    warns, alerts = rec["target_regimen"]["warnings"], rec["target_regimen"]["alerts"]
    assert warns[0].startswith("DISCORDANT") and alerts[0] == warns[0], warns


def test_the_patients_weight_and_ages_win_over_the_models():
    # Obesity is flag-only (CLAUDE.md): the model must not rewrite the weight, and with it the
    # regimen's volume and dose.
    case, state = _child("gentamicin"), _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 60.0, "age_years": 12.0})
    assert state["last_compute_case"]["weight_kg"] == 20.0
    assert state["last_compute_case"]["age_years"] == 6.0
    assert _build_target_regimen(state)({})["predicted_pk"]["vd_l"] == 5.0  # 17.5 × 20/70


def test_a_model_pma_cannot_override_the_patients_gestational_and_postnatal_age():
    case = _normalize_case({"drug": "gentamicin", "age_years": 0.04, "weight_kg": 1.0,
                            "gestational_age_weeks": 26.0, "postnatal_age_weeks": 2.0})
    state = _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 1.0, "pma_weeks": 40.0})
    assert state["last_compute_case"].get("pma_weeks") is None
    assert _build_target_regimen(state)({})["predicted_pk"]["pma_weeks"] == 28.0


def test_the_model_cannot_supply_any_age_the_case_does_not_have():
    # Unknown gestation must stay "assumed TERM" and be said so (CLAUDE.md, PMA for under-2s).
    for extra in ({"gestational_age_weeks": 26.0}, {"postnatal_age_weeks": 2.0}, {}):
        case = _normalize_case(dict({"drug": "gentamicin", "age_years": 0.04, "weight_kg": 1.0},
                                    **extra))
        state = _state(GENTA_DOSSIER)
        _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 1.0, "pma_weeks": 40.0,
                                     "gestational_age_weeks": 30.0})
        used = state["last_compute_case"]
        assert used.get("pma_weeks") is None, (extra, used)
        assert used.get("gestational_age_weeks") == extra.get("gestational_age_weeks"), (extra, used)


def test_a_gestational_age_with_only_age_in_years_sets_the_postnatal_age():
    # GA 26 weeks at 0.04 y (about 2 weeks old): PMA about 28, not a term assumption.
    case = _normalize_case({"drug": "gentamicin", "age_years": 0.04, "weight_kg": 1.0,
                            "gestational_age_weeks": 26.0})
    assert abs(case["postnatal_age_weeks"] - 2.08) < 0.01
    state = _state(GENTA_DOSSIER)
    _build_compute(case, state)({"drug": "gentamicin", "weight_kg": 1.0, "assume_term": False})
    pk = _build_target_regimen(state)({})["predicted_pk"]
    assert abs(pk["pma_weeks"] - 28.08) < 0.01, pk


def test_the_model_cannot_switch_off_the_assumed_term_flag():
    case, state = _normalize_case({"drug": "gentamicin", "age_years": 0.04, "weight_kg": 3.0}), \
        _state(GENTA_DOSSIER)
    out = _build_compute(case, state)({"drug": "gentamicin", "assume_term": False})
    assert any("assumed TERM" in w for w in out["warnings"]), out


def test_a_whole_number_age_does_not_set_the_postnatal_age():
    # 0 or 1 may be an age rounded down to whole years: it cannot give the weeks of life.
    for age in (0.0, 1.0):
        case = _normalize_case({"drug": "gentamicin", "age_years": age, "weight_kg": 8.0,
                                "gestational_age_weeks": 26.0})
        assert case.get("postnatal_age_weeks") is None, (age, case.get("postnatal_age_weeks"))
