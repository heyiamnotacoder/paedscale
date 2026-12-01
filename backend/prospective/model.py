"""
The index test (issue #19): PaedScale's a priori prediction of each measured level.

For one study record, `a_priori` runs the deterministic web-calculator path
(engine/calculator.py: calculator_dose, without its uncertainty band) with the frozen, cited adult PK in index_test.json and
the child's de-identified covariates (weight, ages, kidney function, ECMO / hypothermia,
co-medications). That gives the child's predicted clearance and volume, exactly as a clinician
would see them on the calculator. `concentrations` then predicts every sampled level from the
doses actually given: a one-compartment model with zero-order infusions, superposed.

Nothing here talks to the network or the agent; the live agent path is outside the primary
analysis because it would send data to external services.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

from engine.body_size import size_refusal_for_case
from engine.calculator import engine_kwargs
from engine.critical_illness import attach_critical_illness_report, with_critical_illness
from engine.interactions import assess_interactions
from engine.pk_engine import compute_pediatric_dose, result_to_dict
from engine.renal import renal_assessment_for_case, renal_to_dict
# The target windows are chosen exactly as engine/target_concentration.py chooses them; its
# selection helpers are private, so tests/test_prospective_model.py checks this choice against
# target_concentration_regimen for every drug and age band.
from engine.target_concentration import TARGETS, _applies, _patient_bands, solve_regimen
from prospective.schema import ENGINE_SEX

INDEX_TEST = json.loads((Path(__file__).with_name("index_test.json")).read_text())
_GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}   # as engine/pediatric_hi.py orders grades


def concentrations(doses: list[dict], times_h: list[float], *, cl_l_h: float,
                   vd_l: float) -> list[float]:
    """Predicted concentration (mg/L) at each time, superposing every dose started before it.

    A dose is {"time_h", "dose_mg", "infusion_h"}; infusion_h 0 is a bolus.
    """
    k = cl_l_h / vd_l
    out = []
    for t in times_h:
        c = 0.0
        for d in doses:
            dt = t - d["time_h"]
            if dt < 0:
                continue
            t_inf = d["infusion_h"]
            if t_inf <= 0:
                c += d["dose_mg"] / vd_l * math.exp(-k * dt)
                continue
            rate = d["dose_mg"] / t_inf
            if dt <= t_inf:
                c += rate / cl_l_h * (1 - math.exp(-k * dt))
            else:
                c += rate / cl_l_h * (1 - math.exp(-k * t_inf)) * math.exp(-k * (dt - t_inf))
        out.append(c)
    return out


def steady_state_exposure(*, dose_mg: float, interval_h: float, infusion_h: float,
                          cl_l_h: float, vd_l: float) -> dict:
    """Steady-state AUC24, end-of-infusion peak and pre-dose trough of a repeated regimen.

    The peak and trough come from `concentrations` over a dose train long enough for the first
    dose to have decayed to a millionth; AUC24 is dose × 24 / (interval × CL).
    """
    k = cl_l_h / vd_l
    n = min(5000, math.ceil(math.log(1e6) / (k * interval_h)) + 1)
    doses = [{"time_h": i * interval_h, "dose_mg": dose_mg, "infusion_h": infusion_h}
             for i in range(n)]
    last = (n - 1) * interval_h
    peak, trough = concentrations(doses, [last + infusion_h, last + interval_h - 1e-9],
                                  cl_l_h=cl_l_h, vd_l=vd_l)
    return {"auc24_mg_h_l": dose_mg * 24.0 / (interval_h * cl_l_h), "peak_mg_l": peak,
            "trough_mg_l": trough}


def _target_regimen(pk: dict, child: dict, weight_kg: float, cl: float, vd: float,
                    pma_weeks: float) -> tuple[Optional[dict], Optional[dict]]:
    """PaedScale's target-concentration regimen for this child, or (None, None) without one.

    The cited window is the one engine/target_concentration.py selects for the drug and age;
    the regimen is solved from the index test's own CL and V, so it is the regimen for the same
    prediction the levels are compared with.
    """
    bands = _patient_bands(engine_kwargs(pk, child), pma_weeks)
    target_id = next((k for k, t in TARGETS.items() if _applies(t, pk["drug"], bands)), None)
    if target_id is None:
        return None, None
    target = TARGETS[target_id]
    reg = solve_regimen(cl_l_h=cl, vd_l=vd, weight_kg=weight_kg, target=target)["regimen"]
    window = {"metric": target["metric"], "low": target["low"], "high": target["high"],
              "trough_max": target.get("trough_max"), "target_id": target_id}
    return ({"dose_mg": reg["dose_mg"], "interval_h": reg["interval_h"],
             "infusion_h": reg["infusion_h"]}, window)


def engine_prediction(pk: dict, child: dict, comedications: list[str]) -> dict:
    """The web calculator's engine result for one child, without its uncertainty band.

    The same steps, in the same order, as engine/calculator.py: calculator_dose (dosing-weight
    refusal, kidney function, cited interactions, critical illness, the engine dose). Its 90%
    band costs ~0.2 s of seeded draws per child and plays no part in a point prediction, so it is
    skipped; tests/test_prospective_model.py checks this matches calculator_dose. Raises
    ValueError for a request the calculator refuses.
    """
    refusal = size_refusal_for_case(child)
    if refusal:
        raise ValueError(refusal)
    renal = renal_assessment_for_case(child)
    if renal and renal.safety_stop:
        raise ValueError(" ".join(renal.notes))
    kwargs = engine_kwargs(pk, child)
    if renal:
        kwargs["renal_function_fraction"] = renal.renal_function_fraction
    interactions = assess_interactions(comedications, **kwargs)
    if interactions and interactions["pathway_modifiers"]:
        kwargs = dict(kwargs, pathway_modifiers=interactions["pathway_modifiers"])
    kwargs, interactions, critical = with_critical_illness(
        kwargs, interactions, comedications, ecmo=bool(child.get("ecmo")),
        therapeutic_hypothermia=bool(child.get("therapeutic_hypothermia")),
        serum_creatinine_mg_dl=child.get("serum_creatinine_mg_dl"),
        renal=renal_to_dict(renal), dossier=None)
    out = result_to_dict(compute_pediatric_dose(**kwargs))
    if interactions is not None:
        out["interactions"] = interactions
    if renal is not None:
        out["renal_assessment"] = renal_to_dict(renal)
    attach_critical_illness_report(out, critical)
    return out


def _child(record: dict) -> dict:
    """The calculator's child from a study record (covariates only, nothing identifying)."""
    days = record.get("postnatal_age_days")
    return {
        "weight_kg": record["weight_kg"],
        "age_years": record["age_years"],
        "sex": ENGINE_SEX.get(record.get("sex")),
        "height_cm": record.get("height_cm"),
        "gestational_age_weeks": record.get("gestational_age_weeks"),
        "postnatal_age_weeks": days / 7.0 if days is not None else None,
        "serum_creatinine_mg_dl": record.get("serum_creatinine_mg_dl"),
        "measured_crcl_ml_min_1_73m2": record.get("measured_crcl_ml_min_1_73m2"),
        "ecmo": record.get("ecmo", False),
        "therapeutic_hypothermia": record.get("therapeutic_hypothermia", False),
    }


def _grade_cap(out: dict) -> Optional[str]:
    """The lowest grade the engine's own flags allow (None when nothing caps it)."""
    caps = [report["grade_cap"] for report in (out.get("critical_illness"),
                                               out.get("interactions"))
            if report and report.get("grade_cap")]
    return max(caps, key=_GRADE_ORDER.get) if caps else None


def _abstained(reason: str) -> dict:
    return {"status": "abstained", "reason": reason, "cl_l_h": None, "vd_l": None,
            "pma_weeks": None, "dose_mg_per_kg_per_day": None, "grade_cap": None,
            "renal": None, "regimen": None, "target": None, "warnings": [],
            "predicted_mg_l": None}


def a_priori(record: dict, index_test: dict = INDEX_TEST) -> dict:
    """Predicted clearance, volume and level for every sample in one (valid) study record.

    status "abstained" (with the reason) when the engine refuses the child or blocks the dose:
    abstention is a study outcome, not a missing value. `regimen` and `target` are PaedScale's
    target-concentration regimen and its cited window (None for a drug without one), for the
    simulated target-attainment endpoint.
    """
    pk = index_test["drugs"][record["drug"]]
    try:
        out = engine_prediction(pk, _child(record), record.get("comedications") or [])
    except ValueError as exc:
        return _abstained(str(exc))
    if out.get("blocked"):
        return _abstained(out.get("block_reason") or "blocked by the engine")
    cl, vd = out["cl_child_l_h"], out["vd_child_l"]
    if not (cl and vd and cl > 0 and vd > 0):
        return _abstained("The engine predicted no usable clearance or volume.")
    regimen, target = _target_regimen(pk, _child(record), record["weight_kg"], cl, vd,
                                      out["pma_weeks"])
    return {
        "status": "predicted", "reason": None, "cl_l_h": cl, "vd_l": vd,
        "pma_weeks": out["pma_weeks"],
        "dose_mg_per_kg_per_day": out["recommended_dose_mg_per_kg_per_day"],
        "grade_cap": _grade_cap(out),
        "renal": out.get("renal_assessment"),
        "regimen": regimen,
        "target": target,
        "warnings": list(out.get("warnings") or []),
        "predicted_mg_l": concentrations(record["doses"],
                                         [lv["time_h"] for lv in record["levels"]],
                                         cl_l_h=cl, vd_l=vd),
    }
