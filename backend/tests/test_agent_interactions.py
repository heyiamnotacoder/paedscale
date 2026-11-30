"""Co-medication interactions reach the agent tool and the final recommendation, and the
model can neither supply nor remove them (issue #15). No API key, no network."""

import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from agents.agent import TOOLS, _build_compute, _normalize_case

# CYP3A4 drug (clindamycin's own curve covers CYP3A4); dossier as the retrieval returns it.
DOSSIER = {"cl_adult_l_h": 16.0, "vd_adult_l": 66.0, "fm": {"clindamycin": 0.9},
           "typical_adult_dose_mg_per_day": 1800.0, "target_metric": "auc"}
CHILD = {"drug": "clindamycin", "age_years": 6.0, "weight_kg": 20.0}


def _state():
    return {"pk_ok": True, "pk_block_reason": None, "blocked_reason": None,
            "last_compute_renal_frac": None, "last_dossier": dict(DOSSIER)}


def _compute(case, args=None):
    state = _state()
    out = _build_compute(_normalize_case(case), state)(dict({"drug": "clindamycin"}, **(args or {})))
    return out, state


def test_no_comedications_leaves_the_tool_output_unchanged():
    plain, _ = _compute(CHILD)
    assert "interactions" not in plain
    assert _compute(dict(CHILD, comedications=[]))[0] == plain
    assert _compute(dict(CHILD, comedications=None))[0] == plain


def test_the_case_comedications_adjust_the_engine_dose():
    plain, _ = _compute(CHILD)
    out, state = _compute(dict(CHILD, comedications=["clarithromycin"]))
    ix = out["interactions"]
    assert ix["auc_ratio"] > 5
    assert out["recommended_dose_mg_per_day"] == pytest.approx(ix["adjusted_dose_mg_per_day"], abs=0.01)
    assert out["recommended_dose_mg_per_day"] < plain["recommended_dose_mg_per_day"]
    assert "interaction.clarithromycin.CYP3A4.IR" in \
        out["parameter_uncertainty"]["parameters_without_uncertainty"]
    assert state["last_interactions"] is ix
    json.dumps(out, allow_nan=False)


def test_the_model_cannot_pass_modifiers_or_change_the_comedications():
    plain, _ = _compute(CHILD)
    out, _ = _compute(CHILD, {"pathway_modifiers": {"clindamycin": 0.01},
                              "comedications": ["ritonavir"]})
    assert out == plain
    hit, _ = _compute(dict(CHILD, comedications=["clarithromycin"]),
                      {"pathway_modifiers": {"clindamycin": 1.0}, "comedications": []})
    assert hit["interactions"]["auc_ratio"] > 5
    schema = next(t for t in TOOLS if t["name"] == "compute_pediatric_dose")["input_schema"]
    assert not {"pathway_modifiers", "comedications"} & set(schema["properties"])


def _run(case, grade="A", compute_args=None, blocked=False):
    usage = NS(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    tool = lambda i, name, inp: NS(type="tool_use", id=i, name=name, input=inp)
    script = iter([
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t1", "compute_pediatric_dose", dict({"drug": "clindamycin"}, **(compute_args or {})))]),
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t2", "submit_recommendation", {"drug": "clindamycin", "grade": grade,
                                                 "blocked": blocked, "flags": [],
                                                 "final_dose_mg_per_kg_per_day": 20.0})]),
    ])
    fake = NS(messages=NS(create=lambda **kw: next(script)))
    with patch("agents.agent.Anthropic", return_value=fake), \
         patch("agents.agent.PK_CACHE.get", return_value={"dossier": dict(DOSSIER)}):
        from agents.agent import run_case
        return run_case(dict(case, indication="infection"))["recommendation"]


def test_an_applied_interaction_caps_the_grade_and_surfaces_alerts_and_flags():
    rec = _run(dict(CHILD, comedications=["clarithromycin", "paracetamol"]))
    assert rec["grade"] == "B"
    assert "interaction" in rec["grade_rationale"].lower()
    ix = rec["interactions"]
    assert any("STRONG INTERACTION" in a for a in ix["alerts"])
    flags = " ".join(rec["flags"])
    assert "STRONG INTERACTION" in flags and "ADULT INHIBITION/INDUCTION VALUE ASSUMED" in flags
    assert "INTERACTION NOT ASSESSED: paracetamol" in flags
    # A guideline-anchored final dose does not include the interaction: say so.
    assert "GUIDELINE DOSES DO NOT INCLUDE" in flags


def test_no_comedications_no_interactions_field_and_no_cap():
    rec = _run(CHILD)
    assert "interactions" not in rec and rec["grade"] == "A"


def test_only_unknown_comedications_do_not_cap_the_grade_but_are_flagged():
    rec = _run(dict(CHILD, comedications=["paracetamol"]))
    assert rec["grade"] == "A"
    assert any("INTERACTION NOT ASSESSED: paracetamol" in f for f in rec["flags"])


def test_the_model_cannot_pass_modifiers_through_the_orchestrator_loop():
    plain = _run(CHILD)
    tried = _run(CHILD, compute_args={"pathway_modifiers": {"clindamycin": 0.01},
                                      "comedications": ["ritonavir"]})
    assert "interactions" not in tried and tried["grade"] == "A"
    assert tried["parameter_uncertainty"] == plain["parameter_uncertainty"]
    kept = _run(dict(CHILD, comedications=["clarithromycin"]),
                compute_args={"pathway_modifiers": {"clindamycin": 1.0}, "comedications": []})
    assert kept["interactions"]["auc_ratio"] > 5


def test_a_blocked_recommendation_keeps_the_report_but_gets_no_dose_advice():
    rec = _run(dict(CHILD, comedications=["clarithromycin"]), grade="D", blocked=True)
    assert rec["interactions"]["auc_ratio"] > 5
    flags = " ".join(rec["flags"])
    assert "adjusted dose" not in flags and "GUIDELINE DOSES" not in flags


def test_comedications_are_never_dropped_silently_when_no_engine_call_ran():
    from agents.agent import attach_interactions
    rec = attach_interactions({"grade": "B", "flags": []}, {}, {"comedications": ["rifampicin"]})
    assert rec["interactions"] is None
    assert any("CO-MEDICATIONS NOT ASSESSED" in f and "rifampicin" in f for f in rec["flags"])


def test_the_adult_hi_calculator_flags_comedications_it_does_not_assess():
    from agents.agent import _run_adult_hi_case
    with patch("agents.agent._load_adult_hi_dossier", return_value=({}, "unavailable", {})):
        rec = _run_adult_hi_case(_normalize_case(dict(CHILD, calculator_mode="adult_hi",
                                                      child_pugh="B",
                                                      comedications=["rifampicin"])))["recommendation"]
    assert any("CO-MEDICATIONS NOT ASSESSED" in f for f in rec["flags"])


def test_a_refused_interaction_caps_the_grade_with_its_own_reason():
    rec = _run(dict(CHILD, comedications=["clarithromycin", "rifampicin"]))
    assert rec["grade"] == "B"
    assert "not assessed" in rec["grade_rationale"] and "adult value" not in rec["grade_rationale"]
