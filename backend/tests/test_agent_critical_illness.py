"""Critical-illness inputs reach the agent tool and the final recommendation, and the model can
neither switch them on or off nor pass a population model (issue #17). No key, no network."""

import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agents.agent import TOOLS, _build_compute, _normalize_case

# Gentamicin dossier as the retrieval returns it; a cooled term neonate on day 2.
DOSSIER = {"cl_adult_l_h": 5.4, "vd_adult_l": 18.0, "fm": {"renal_gfr": 0.95},
           "typical_adult_dose_mg_per_day": 350.0, "target_metric": "cmax",
           "protein_binding_percent": 10.0}
COOLED = {"drug": "gentamicin", "age_years": 0.0, "weight_kg": 3.3,
          "gestational_age_weeks": 40.0, "postnatal_age_weeks": 2 / 7}


def _state():
    return {"pk_ok": True, "pk_block_reason": None, "blocked_reason": None,
            "last_compute_renal_frac": None, "last_dossier": dict(DOSSIER)}


def _compute(case, args=None):
    state = _state()
    out = _build_compute(_normalize_case(case), state)(dict({"drug": "gentamicin"}, **(args or {})))
    return out, state


def test_defaults_leave_the_tool_output_unchanged():
    plain, _ = _compute(COOLED)
    assert "critical_illness" not in plain
    same, _ = _compute(dict(COOLED, ecmo=False, therapeutic_hypothermia=False,
                            measured_crcl_ml_min_1_73m2=None))
    assert same == plain


def test_hypothermia_from_the_case_uses_the_population_model():
    out, state = _compute(dict(COOLED, therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9))
    ci = out["critical_illness"]
    assert ci["status"] == "population_model"
    assert out["cl_child_l_h"] == pytest.approx(0.118, abs=0.0015)   # Frymoyer 2013
    assert out["suggested_interval_h"] == 36
    assert out["parameter_uncertainty"] is None
    assert state["last_critical_illness"] is ci
    assert state["last_compute_case"]["population_model"]["pmid"] == "23553582"
    json.dumps(out, allow_nan=False)


def test_the_model_cannot_toggle_the_states_or_pass_a_population_model():
    plain, _ = _compute(COOLED)
    tried, _ = _compute(COOLED, {"therapeutic_hypothermia": True, "ecmo": True,
                                 "population_model": {"cl_l_h": 9.0, "vd_l": 9.0},
                                 "measured_crcl_ml_min_1_73m2": 300})
    assert tried == plain
    cooled, _ = _compute(dict(COOLED, therapeutic_hypothermia=True),
                         {"therapeutic_hypothermia": False, "ecmo": False})
    assert cooled["critical_illness"]["status"] == "population_model"
    schema = next(t for t in TOOLS if t["name"] == "compute_pediatric_dose")["input_schema"]
    assert not {"ecmo", "therapeutic_hypothermia", "population_model",
                "measured_crcl_ml_min_1_73m2"} & set(schema["properties"])


def _run(case, grade="A", blocked=False):
    usage = NS(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    tool = lambda i, name, inp: NS(type="tool_use", id=i, name=name, input=inp)
    script = iter([
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t1", "compute_pediatric_dose", {"drug": case["drug"]})]),
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t2", "submit_recommendation", {"drug": case["drug"], "grade": grade,
                                                 "blocked": blocked, "flags": [],
                                                 "final_dose_mg_per_kg_per_day": 5.0})]),
    ])
    fake = NS(messages=NS(create=lambda **kw: next(script)))
    with patch("agents.agent.Anthropic", return_value=fake), \
         patch("agents.agent.PK_CACHE.get", return_value={"dossier": dict(DOSSIER)}):
        from agents.agent import run_case
        return run_case(dict(case, indication="sepsis"))["recommendation"]


def test_a_population_model_caps_the_grade_and_surfaces_its_alerts():
    rec = _run(dict(COOLED, therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9))
    assert rec["grade"] == "B"
    assert rec["critical_illness"]["model"]["pmid"] == "23553582"
    flags = " ".join(rec["flags"])
    assert "POPULATION-SPECIFIC MODEL USED" in flags
    assert "DISCORDANT with the population model paper's dose" in flags


def test_ecmo_without_a_model_caps_the_grade_at_c():
    rec = _run({"drug": "gentamicin", "age_years": 6.0, "weight_kg": 20.0, "ecmo": True})
    assert rec["grade"] == "C"
    assert any(f.startswith("ECMO:") and "NOT adjusted" in f for f in rec["flags"])
    assert any("protein binding 10%" in f for f in rec["flags"])


def test_no_critical_illness_input_no_field_and_no_cap():
    rec = _run({"drug": "gentamicin", "age_years": 6.0, "weight_kg": 20.0})
    assert "critical_illness" not in rec and rec["grade"] == "A"


def test_critical_illness_is_never_dropped_silently_when_no_engine_call_ran():
    from agents.agent import attach_critical_illness
    rec = attach_critical_illness({"grade": "B", "flags": []}, {}, {"ecmo": True})
    assert rec["critical_illness"] is None
    assert any("CRITICAL ILLNESS NOT ASSESSED" in f for f in rec["flags"])
    assert rec["grade"] == "C"


def test_measured_arc_reaches_the_recommendation():
    case = {"drug": "gentamicin", "age_years": 10.0, "weight_kg": 30.0, "height_cm": 135.0,
            "measured_crcl_ml_min_1_73m2": 180.0}
    rec = _run(case)
    assert rec["grade"] == "B"
    assert any("TDM REQUIRED" in f for f in rec["flags"])


def test_the_model_cannot_steer_the_population_model_through_the_drug_name():
    out, _ = _compute(dict(COOLED, therapeutic_hypothermia=True), {"drug": "vancomycin"})
    assert out["critical_illness"]["model"]["drug"] == "gentamicin"


def test_interaction_doses_match_the_population_model_dose():
    out, _ = _compute(dict(COOLED, therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9,
                           comedications=["paracetamol"]))
    assert out["critical_illness"]["status"] == "population_model"
    assert out["interactions"]["unadjusted_dose_mg_per_day"] == \
        pytest.approx(out["recommended_dose_mg_per_day"], abs=0.01)


def test_a_measured_clearance_without_arc_adds_no_critical_illness_field():
    """A CrCl below the ARC threshold is a renal input only: no null report for the UI to read
    as 'not assessed'."""
    from agents.agent import attach_critical_illness
    rec = attach_critical_illness({"grade": "A", "flags": []}, {},
                                  {"measured_crcl_ml_min_1_73m2": 100.0})
    assert "critical_illness" not in rec and rec["grade"] == "A"
