"""
Characteristics of the children analysed in the AIIMS study (issue #19; TRIPOD+AI 20b,
STROBE 14): counts, medians with quartiles, and missing data, overall and by drug.
"""

from __future__ import annotations

import statistics
from typing import Optional

from prospective.schema import DRUGS
from prospective.subgroups import AGE_GROUPS, age_group

UNITS = ("NICU", "PICU", "ward")
SEXES = ("F", "M")


def _quartiles(values: list[float]) -> Optional[dict]:
    """Median and inclusive quartiles (linear interpolation), or None with no values."""
    if not values:
        return None
    if len(values) == 1:
        return {"median": values[0], "q1": values[0], "q3": values[0]}
    q1, median, q3 = statistics.quantiles(values, n=4, method="inclusive")
    return {"median": median, "q1": q1, "q3": q3}


def _describe(records: list[dict]) -> dict:
    under_2 = [r for r in records if r["age_years"] < 2]
    levels = [lv for r in records for lv in r["levels"]]
    return {
        "n": len(records),
        "unit": {u: sum(r["unit"] == u for r in records) for u in UNITS},
        "sex": {s: sum(r["sex"] == s for r in records) for s in SEXES},
        "age_group": {g: sum(age_group(r) == g for r in records) for g in AGE_GROUPS},
        "age_years": _quartiles([r["age_years"] for r in records]),
        "weight_kg": _quartiles([r["weight_kg"] for r in records]),
        "ecmo": sum(r["ecmo"] for r in records),
        "therapeutic_hypothermia": sum(r["therapeutic_hypothermia"] for r in records),
        "any_comedication": sum(bool(r["comedications"]) for r in records),
        "levels_per_child": _quartiles([float(len(r["levels"])) for r in records]),
        "levels": {"total": len(levels), "below_lloq": sum(lv["blq"] for lv in levels)},
        "missing": {
            "height_cm": sum(r.get("height_cm") is None for r in records),
            "serum_creatinine_mg_dl": sum(r.get("serum_creatinine_mg_dl") is None
                                          for r in records),
            "gestational_age_weeks_under_2y": sum(r.get("gestational_age_weeks") is None
                                                  for r in under_2),
        },
    }


def characteristics(records: list[dict]) -> dict:
    """{"all": ..., "<drug>": ...} for valid study records (see docs/prospective/sap.md)."""
    return {"all": _describe(records),
            **{d: _describe([r for r in records if r["drug"] == d]) for d in DRUGS}}
