"""
The index test (issue #19): PaedScale's a priori prediction of each measured level.

For one study record, `a_priori` runs the deterministic web-calculator path
(engine/calculator.py: calculator_dose) with the frozen, cited adult PK in index_test.json and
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

from engine.calculator import calculator_dose

INDEX_TEST = json.loads((Path(__file__).with_name("index_test.json")).read_text())
_GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}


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


def _child(record: dict) -> dict:
    """The calculator's child from a study record (covariates only, nothing identifying)."""
    days = record.get("postnatal_age_days")
    return {
        "weight_kg": record["weight_kg"],
        "age_years": record["age_years"],
        "sex": record.get("sex"),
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
    caps = []
    critical = out.get("critical_illness") or {}
    if critical.get("grade_cap"):
        caps.append(critical["grade_cap"])
    if (out.get("interactions") or {}).get("pathway_modifiers"):
        caps.append("B")          # CLAUDE.md: any interaction adjustment caps grade B
    return max(caps, key=_GRADE_ORDER.get) if caps else None


def _abstained(reason: str) -> dict:
    return {"status": "abstained", "reason": reason, "cl_l_h": None, "vd_l": None,
            "pma_weeks": None, "dose_mg_per_kg_per_day": None, "grade_cap": None,
            "warnings": [], "predicted_mg_l": None}


def a_priori(record: dict, index_test: dict = INDEX_TEST) -> dict:
    """Predicted clearance, volume and level for every sample in one (valid) study record.

    status "abstained" (with the reason) when the engine refuses the child or blocks the dose:
    abstention is a study outcome, not a missing value.
    """
    pk = index_test["drugs"][record["drug"]]
    try:
        out = calculator_dose(pk, _child(record), record.get("comedications") or [])
    except ValueError as exc:
        return _abstained(str(exc))
    if out.get("blocked"):
        return _abstained(out.get("block_reason") or "blocked by the engine")
    cl, vd = out["cl_child_l_h"], out["vd_child_l"]
    if not (cl and vd and cl > 0 and vd > 0):
        return _abstained("The engine predicted no usable clearance or volume.")
    return {
        "status": "predicted", "reason": None, "cl_l_h": cl, "vd_l": vd,
        "pma_weeks": out["pma_weeks"],
        "dose_mg_per_kg_per_day": out["recommended_dose_mg_per_kg_per_day"],
        "grade_cap": _grade_cap(out),
        "warnings": list(out.get("warnings") or []),
        "predicted_mg_l": concentrations(record["doses"],
                                         [lv["time_h"] for lv in record["levels"]],
                                         cl_l_h=cl, vd_l=vd),
    }
