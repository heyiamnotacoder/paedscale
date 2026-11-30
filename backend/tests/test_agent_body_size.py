"""The agent builds the dose on the descriptor the CASE chose, never one the model passes
(#14; deterministic, no API key, no network).
Run: python3 -m pytest -q tests/test_agent_body_size.py
"""

import pytest

from agents.agent import _build_compute, _normalize_case

BOY = {"drug": "vancomycin", "age_years": 10, "weight_kg": 55, "height_cm": 140, "sex": "male"}


def _state():
    dossier = {"cl_adult_l_h": 4.6, "vd_adult_l": 49.0, "fm": {"renal_gfr": 0.9},
               "typical_adult_dose_mg_per_day": 2000.0, "target_metric": "auc"}
    return {"pk_ok": True, "pk_block_reason": None, "blocked_reason": None,
            "last_compute_renal_frac": None, "last_dossier": dossier}


def _compute(case, model_args):
    return _build_compute(_normalize_case(case), _state())({"drug": "vancomycin", **model_args})


def test_the_case_descriptor_wins_over_the_model():
    chosen = _compute({**BOY, "size_descriptor": "ibw"},
                      {"size_descriptor": "tbw", "height_cm": 200, "sex": "female"})
    assert chosen["body_size"]["descriptor"] == "ibw"
    assert chosen["body_size"]["dosing_weight_kg"] == pytest.approx(32.63, abs=0.1)


def test_the_model_cannot_choose_a_descriptor_the_case_did_not():
    plain = _compute(BOY, {})
    tried = _compute(BOY, {"size_descriptor": "ibw"})
    assert "body_size" not in tried
    assert tried["recommended_dose_mg_per_day"] == plain["recommended_dose_mg_per_day"]


def _run(case, model_compute_args):
    """End to end through the orchestrator loop with a scripted model (no key, no network)."""
    from types import SimpleNamespace as NS
    from unittest.mock import patch

    usage = NS(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
               cache_creation_input_tokens=0)
    tool = lambda i, name, inp: NS(type="tool_use", id=i, name=name, input=inp)
    script = iter([
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t1", "compute_pediatric_dose", {"drug": "vancomycin", **model_compute_args})]),
        NS(stop_reason="tool_use", usage=usage, content=[
            tool("t2", "submit_recommendation", {"drug": "vancomycin", "grade": "B",
                                                 "blocked": False, "flags": [],
                                                 "final_dose_mg_per_kg_per_day": 30.0})]),
    ])
    fake = NS(messages=NS(create=lambda **kw: next(script)))
    with patch("agents.agent.Anthropic", return_value=fake), \
         patch("agents.agent.PK_CACHE.get", return_value={"dossier": _state()["last_dossier"]}):
        from agents.agent import run_case
        return run_case({"indication": "sepsis", **case})["recommendation"]


def test_the_recommendation_names_the_dosing_weight_and_cites_its_method():
    rec = _run({**BOY, "size_descriptor": "adjbw"}, {"size_descriptor": "tbw"})
    assert rec["body_size"]["descriptor"] == "adjbw"
    assert rec["body_size"]["total_body_weight_kg"] == 55
    assert any("ADJUSTED BODY WEIGHT" in f.upper() and "55" in f for f in rec["flags"]), rec["flags"]
    assert any("PMID 22477800" in c.get("source", "") for c in rec.get("citations") or [])


def test_without_a_chosen_descriptor_the_recommendation_has_no_body_size_block():
    rec = _run(BOY, {"size_descriptor": "ibw"})
    assert "body_size" not in rec


def test_a_withheld_dose_does_not_claim_a_dosing_weight():
    state = _state()
    state["last_dossier"]["toxic_dose_mg_per_kg_per_day"] = 1.0     # engine dose is far above
    out = _build_compute(_normalize_case({**BOY, "size_descriptor": "ibw"}), state)(
        {"drug": "vancomycin"})
    assert out["blocked"]
    assert state["last_body_size"] is None


def test_obesity_by_percentile_reaches_the_recommendation_with_its_citations():
    """Deterministic at submit: the model never called assess_edge_cases here."""
    rec = _run(BOY, {})
    assert any(f.startswith("OBESITY") and "percentile" in f for f in rec["flags"]), rec["flags"]
    sources = " ".join(c.get("source", "") for c in rec.get("citations") or [])
    assert "PMID 12043359" in sources and "PMID 18055651" in sources


def test_edge_case_tool_uses_the_clinicians_measurements_not_the_models():
    from agents.agent import _assess_edge_cases
    model_case = {"drug": "vancomycin", "age_years": 10, "weight_kg": 30}   # no height, no sex
    out = _assess_edge_cases({"case": model_case}, _normalize_case(BOY))
    assert any(f.startswith("OBESITY") and "percentile" in f for f in out["flags"]), out


def test_a_recommendation_blocked_at_submit_does_not_name_a_dosing_weight():
    from agents.agent import attach_body_size
    state = {"last_body_size": {"descriptor": "ibw", "label": "Ideal body weight",
                                "dosing_weight_kg": 32.6, "total_body_weight_kg": 55,
                                "formula": "", "citations": [], "warnings": []}}
    rec = attach_body_size({"blocked": True, "final_dose_mg_per_kg_per_day": None, "flags": []},
                           state, _normalize_case(BOY))
    assert "body_size" not in rec
    assert not any(f.startswith("DOSING WEIGHT") for f in rec["flags"])


def test_a_height_the_model_made_up_cannot_raise_an_obesity_flag():
    from agents.agent import _assess_edge_cases
    clinician = _normalize_case({"drug": "vancomycin", "age_years": 10, "weight_kg": 55})
    out = _assess_edge_cases({"case": {**BOY, "weight_kg": 55}}, clinician)
    assert not any("percentile" in f for f in out["flags"]), out


def test_the_recommendation_carries_the_four_weight_comparison():
    rec = _run({**BOY, "size_descriptor": "ibw"}, {})
    assert [r["descriptor"] for r in rec["body_size"]["comparison"]] == \
        ["tbw", "ibw", "lbw", "adjbw"]


def test_a_mg_per_day_only_dose_still_names_its_dosing_weight():
    from agents.agent import attach_body_size
    state = {"last_body_size": {"descriptor": "ibw", "label": "Ideal body weight",
                                "dosing_weight_kg": 32.6, "total_body_weight_kg": 55,
                                "formula": "", "citations": [], "warnings": []}}
    rec = attach_body_size({"blocked": False, "final_dose_mg_per_kg_per_day": None,
                            "final_dose_mg_per_day": 1100.0, "flags": []},
                           state, _normalize_case(BOY))
    assert rec["body_size"]["descriptor"] == "ibw"


def test_a_failing_comparison_never_discards_the_engine_dose():
    from unittest.mock import patch
    with patch("agents.agent.size_descriptor_comparison", side_effect=RuntimeError("boom")):
        out = _compute({**BOY, "size_descriptor": "ibw"}, {})
    assert out["recommended_dose_mg_per_day"] and out["body_size"]["comparison"] is None


def test_a_withheld_dose_keeps_the_obesity_flag_but_does_not_say_what_it_was_built_on():
    from agents.agent import attach_body_size
    rec = attach_body_size({"blocked": True, "final_dose_mg_per_kg_per_day": None, "flags": []},
                           {}, _normalize_case({**BOY, "weight_kg": 55}))
    obesity = [f for f in rec["flags"] if f.startswith("OBESITY")]
    assert obesity and "Dose built on" not in obesity[0]


def test_an_obesity_flag_the_model_copied_is_replaced_not_duplicated():
    """The model may merge the edge-case flag (built for a given dose); the deterministic one wins."""
    from agents.agent import attach_body_size
    copied = "OBESITY: BMI 28.1 kg/m² is at the 98.9th percentile ... Dose built on total body weight."
    rec = attach_body_size({"blocked": True, "final_dose_mg_per_kg_per_day": None,
                            "flags": [copied, "TDM: confirm by levels."]},
                           {}, _normalize_case({**BOY, "weight_kg": 55}))
    obesity = [f for f in rec["flags"] if f.startswith("OBESITY")]
    assert len(obesity) == 1 and "Dose built on" not in obesity[0], rec["flags"]
    assert "TDM: confirm by levels." in rec["flags"]


def test_a_model_written_obesity_note_survives_and_a_withheld_fallback_flag_loses_its_weight():
    from agents.agent import attach_body_size
    note = "OBESITY: vancomycin is hydrophilic; ideal weight is often favoured for loading."
    fallback = ("OBESITY / high weight-for-age (30.0 kg at 4.00 y). Weight-linear or allometric "
                "dose on total body weight may overestimate exposure for some drugs — consider "
                "adjusted body weight and TDM where used. Dose built on total body weight.")
    rec = attach_body_size({"blocked": True, "final_dose_mg_per_kg_per_day": None,
                            "flags": [note, fallback]}, {}, None)
    assert note in rec["flags"]
    assert not any("Dose built on" in f for f in rec["flags"]), rec["flags"]


def test_a_withheld_dose_drops_the_weight_from_the_real_percentile_flag_text():
    """The clause sits mid-flag in the percentile text; with no case context it must still go."""
    from agents.agent import attach_body_size
    from engine.edge_cases import _percentile_obesity_flag
    real = _percentile_obesity_flag({"bmi": 28.1, "percentile": 98.9}, "ideal body weight")
    note = "OBESITY: give the loading dose on day 1. Dose built on day 1."
    rec = attach_body_size({"blocked": True, "final_dose_mg_per_kg_per_day": None,
                            "flags": [real, note]}, {}, None)
    assert "Dose built on ideal" not in " ".join(rec["flags"])
    assert rec["flags"][0].startswith("OBESITY: BMI 28.1") and "Consider TDM" in rec["flags"][0]
    assert note in rec["flags"]
