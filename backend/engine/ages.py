"""
PaedScale — one resolver for a child's ages (postmenstrual, gestational, postnatal).

Used by the dose (pk_engine.compute_pediatric_dose) and by the renal assessment
(engine.renal) so both see the same postmenstrual age. Pure, no I/O.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

# Input sanity limits (not PK values): outside these an entry is almost certainly an error.
MIN_GA_WEEKS, MAX_GA_WEEKS = 20.0, 45.0
GA_TOLERANCE_WEEKS = 2.0          # PMA - postnatal age may differ from the entered GA by this
AGE_AGREEMENT_WEEKS = 4.0         # age_years vs postnatal_age_weeks: absolute tolerance ...
AGE_AGREEMENT_FRACTION = 0.25     # ... or this share of the larger value, whichever is wider
UNDER_TWO_WEEKS = 104.0
NEONATAL_PERIOD_WEEKS = 4.0       # the first 4 weeks of life; "age 0 y" with a PMA must still be a neonate
ASSUMED_TERM_GA_WEEKS = 40.0      # gestation assumed when neither PMA nor GA is given


@dataclass
class Ages:
    pma_weeks: Optional[float]
    gestational_age_weeks: Optional[float]   # None = unknown
    postnatal_age_weeks: Optional[float]     # None = unknown
    assumed_term: bool = False               # PMA built from an assumed 40-wk gestation (< 2 y)
    problem: Optional[str] = None            # why the ages are unusable or inconsistent


def non_negative(x) -> Optional[float]:
    """float(x) when finite and >= 0, else None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v >= 0 else None


def postnatal_weeks_from_case(case: dict) -> object:
    """postnatal_age_weeks, else postnatal_age_days / 7. Raw: may be a non-number, which
    resolve_ages then reports, so callers must pass the result through resolve_ages."""
    if case.get("postnatal_age_weeks") not in (None, ""):
        return case["postnatal_age_weeks"]
    days = case.get("postnatal_age_days")
    if days in (None, ""):
        return None
    try:
        return float(days) / 7.0
    except (TypeError, ValueError):
        return days  # let resolve_ages report it as not a number


def resolve_ages(age_years, pma_weeks, gestational_age_weeks, postnatal_age_weeks) -> Ages:
    """Resolve PMA, GA and postnatal age once, from whichever values were supplied.

    PMA: explicit pma_weeks > GA + postnatal age > assumed term (40 wk) + postnatal age.
    Postnatal age: postnatal_age_weeks > age_years x 52 > PMA - GA.
    `pma_weeks` is None only when no usable PMA can be formed; `problem` then says why. When
    a PMA exists but the inputs disagree, `problem` is set too: the dose refuses, the renal
    step abstains and Child-Pugh is not scored from labs.
    """
    raw = (("postmenstrual age", pma_weeks), ("gestational age", gestational_age_weeks),
           ("postnatal age", postnatal_age_weeks), ("age", age_years))
    for name, value in raw:
        if value is not None and non_negative(value) is None:  # "" counts as not a number
            return Ages(None, None, None, problem=f"{name} is negative or not a number")
    pma = non_negative(pma_weeks)
    ga = non_negative(gestational_age_weeks)
    pna = non_negative(postnatal_age_weeks)
    age_weeks = None if age_years is None else non_negative(age_years) * 52.0
    if ga is not None and not (MIN_GA_WEEKS <= ga <= MAX_GA_WEEKS):
        return Ages(None, None, None, problem=(
            f"gestational age {ga:g} wk is outside {MIN_GA_WEEKS:g}-{MAX_GA_WEEKS:g} wk"))

    problems: list[str] = []
    if pma is not None and pma < MIN_GA_WEEKS:
        problems.append(f"postmenstrual age {pma:g} wk is below any viable gestation")
    # age_years = 0 means "neonate" (API contract): it stands for day 0 only when no
    # postnatal age or PMA was given. With a PMA, the postnatal age comes from PMA - GA and
    # must still be neonatal.
    neonate_with_pma = age_weeks == 0 and pna is None and pma is not None
    if age_weeks == 0 and (pna is not None or pma is not None):
        age_weeks = None
    if pna is not None and age_weeks is not None:
        tolerance = max(AGE_AGREEMENT_WEEKS, AGE_AGREEMENT_FRACTION * max(pna, age_weeks))
        if abs(pna - age_weeks) > tolerance:
            problems.append(f"ages are inconsistent: age {age_weeks / 52:g} y but postnatal "
                            f"age {pna:g} wk")
    if pna is None:
        pna = age_weeks
    if pna is None and pma is not None and ga is not None:
        pna = pma - ga
    if neonate_with_pma and pna is not None and pna > NEONATAL_PERIOD_WEEKS:
        problems.append(f"ages are inconsistent: age 0 y (neonate) but postmenstrual {pma:g} wk "
                        f"minus gestational {ga:g} wk is {pna:g} wk")
    elif neonate_with_pma and pna is None and pma > MAX_GA_WEEKS + NEONATAL_PERIOD_WEEKS:
        problems.append(f"ages are inconsistent: age 0 y (neonate) but postmenstrual "
                        f"age {pma:g} wk")

    assumed_term = False
    if pma is None and pna is not None:
        if ga is None:
            assumed_term = pna < UNDER_TWO_WEEKS
            pma = ASSUMED_TERM_GA_WEEKS + pna
        else:
            pma = ga + pna
    if pma is None:
        return Ages(None, ga, pna, problem="no age was given")

    if pna is not None and pna < 0:
        problems.append("ages are inconsistent: postnatal age comes out negative")
    elif pna is not None and pma_weeks is not None:
        implied_ga = pma - pna
        if ga is None:
            if MIN_GA_WEEKS <= implied_ga <= MAX_GA_WEEKS:
                ga = implied_ga
            else:
                problems.append(f"ages are inconsistent: postmenstrual {pma:g} wk minus "
                                f"postnatal {pna:g} wk implies a gestational age of "
                                f"{implied_ga:g} wk")
        elif abs(implied_ga - ga) > GA_TOLERANCE_WEEKS:
            problems.append(f"ages are inconsistent: postmenstrual {pma:g} wk, postnatal "
                            f"{pna:g} wk and gestational {ga:g} wk do not add up")
    return Ages(pma, ga, pna, assumed_term=assumed_term,
                problem="; ".join(problems) or None)


def resolve_case_ages(case: dict) -> Ages:
    """resolve_ages for a case dict (postnatal days accepted)."""
    return resolve_ages(case.get("age_years"), case.get("pma_weeks"),
                        case.get("gestational_age_weeks"), postnatal_weeks_from_case(case))


def age_refusal(ages: Ages) -> Optional[str]:
    """The message every dose path refuses with when the ages are unusable, else None."""
    return f"Cannot resolve postmenstrual age: {ages.problem}." if ages.problem else None
