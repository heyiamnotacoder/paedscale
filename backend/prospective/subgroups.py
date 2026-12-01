"""
Pre-specified subgroups for the AIIMS study (issue #19; definitions in docs/prospective/sap.md).

Every subgroup is read from the record (and, for kidney function and obesity, from the
engine's own assessment of it), never chosen after seeing the results.
"""

from __future__ import annotations

from typing import Optional

from engine.body_size import weight_status
from prospective.schema import DAYS_PER_YEAR, ENGINE_SEX

AGE_GROUPS = ("preterm neonate", "term neonate", "infant", "child", "adolescent")
NEONATAL_DAYS = 28
PRETERM_GA_WEEKS = 37
# Renal impairment: the engine judged kidney function below two-thirds of normal for the
# child's age and size (engine/renal.py: eGFR / 90 from 2 years, GFR / Rhodin-expected under 2).
RENAL_IMPAIRED_FRACTION = 2.0 / 3.0


def _days(rec: dict) -> float:
    days = rec.get("postnatal_age_days")
    return days if days is not None else rec["age_years"] * DAYS_PER_YEAR


def _preterm(rec: dict) -> bool:
    ga = rec.get("gestational_age_weeks")
    return ga is not None and ga < PRETERM_GA_WEEKS


def age_group(rec: dict) -> str:
    """preterm neonate / term neonate (< 28 days) / infant (< 1 y) / child (< 12 y) / adolescent.

    A neonate with no gestational age is grouped as term, as the engine assumes.
    """
    if _days(rec) < NEONATAL_DAYS:
        return "preterm neonate" if _preterm(rec) else "term neonate"
    if rec["age_years"] < 1:
        return "infant"
    return "child" if rec["age_years"] < 12 else "adolescent"


def subgroups(rec: dict, prediction: dict) -> dict[str, Optional[bool]]:
    """Membership of each pre-specified subgroup (None when it cannot be classified)."""
    renal = prediction.get("renal") or {}
    status = None
    if renal.get("status") == "estimated":
        status = renal["renal_function_fraction"] < RENAL_IMPAIRED_FRACTION
    elif renal.get("status") == "augmented":
        status = False
    size = weight_status(weight_kg=rec["weight_kg"], height_cm=rec.get("height_cm"),
                         sex=ENGINE_SEX.get(rec.get("sex")), age_years=rec["age_years"])
    return {
        "neonatal_or_preterm": _days(rec) < NEONATAL_DAYS or
                               (_preterm(rec) and rec["age_years"] < 1),
        "critical_illness": bool(rec["ecmo"] or rec["therapeutic_hypothermia"]
                                 or rec.get("critical_illness_change_h") is not None
                                 or renal.get("status") == "augmented"),
        "renal_impairment": status,
        "obesity": size["obese"] if size else None,
        "female": rec["sex"] == "F",
    }
