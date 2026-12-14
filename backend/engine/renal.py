"""
PaedScale — kidney function (creatinine + height) → renal organ-function modifier (OF).

OF multiplies the maturation-adjusted renal clearance in pk_engine.compute_pediatric_dose. It
represents impairment ON TOP OF age maturation, so the child's estimated GFR is compared with
what is normal for that child, never with a fixed adult value (that counted immaturity twice).

- Under 2 years: measured GFR (Schwartz eGFR, de-indexed with Mosteller BSA) divided by the GFR
  the engine already assumes for this weight and PMA (Rhodin 2009 size x maturation).
- From 2 to 16 years: eGFR / 90 mL/min/1.73 m^2 (KDIGO lower limit of normal), capped at 1.
  Continuous, and it does not penalise the known under-reading of bedside Schwartz against
  Rhodin's measured-GFR scale.
- Anything a cited equation does not cover abstains: OF stays 1.0 and the notes say why.

Pure functions only — no I/O, no LLM.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from engine.ages import NEONATAL_PERIOD_WEEKS, non_negative, resolve_ages
from engine.constants import CL_EXPONENT, MATURATION
from engine.pk_engine import allometric_scale, maturation_factor

# Bedside Schwartz (Schwartz GJ et al., J Am Soc Nephrol 2009;20:629-637, PMID 19158356):
# eGFR = 0.413 x height(cm) / SCr(mg/dL), derived in children aged 1-16 y with CKD.
# Cockcroft-Gault is adult-derived and is deliberately NOT used.
SCHWARTZ_K_BEDSIDE = 0.413
BEDSIDE_MIN_AGE_YEARS, BEDSIDE_MAX_AGE_YEARS = 1.0, 16.0
# Smeets NJL et al., J Am Soc Nephrol 2022;33:1277-1292 (PMID 35474022): k = 0.31 for healthy
# TERM-born neonates over the first 4 weeks; GFR roughly doubles over days 1-5.
SCHWARTZ_K_TERM_NEONATE = 0.31
FIRST_DAYS_WEEKS = 5.0 / 7.0
PRETERM_BELOW_GA_WEEKS = 37.0   # born before 37 weeks = preterm (WHO)
# Rhodin MM et al., Pediatr Nephrol 2009;24:67-76 (PMID 18846389): mature GFR 121.2 mL/min per
# 70 kg with an allometric exponent of 3/4 — the exponent and curve the engine uses for renal_gfr.
ADULT_GFR_ML_MIN_PER_70KG = 121.2
# KDIGO 2012 CKD guideline (Kidney Int Suppl 2013;3:1-150): G1 (>= 90 mL/min/1.73 m^2) is
# normal; the GFR categories do not apply under 2 years.
KDIGO_NORMAL_EGFR = 90.0
KDIGO_MIN_AGE_YEARS = 2.0
# Augmented renal clearance: eGFR >= 130 mL/min/1.73 m^2 is the adult critical-care definition,
# also used in pediatric ARC studies (some use higher). Words a warning only; never a dose.
ARC_EGFR = 130.0
OF_FLOOR = 0.1
# Input sanity limits (not PK values): outside these the entry is almost certainly an error.
MIN_SCR_MG_DL = 0.1
SAFETY_STOP_SCR_MG_DL = 10.0       # a µmol/L value typed as mg/dL, or kidney failure
MIN_BMI, MAX_BMI = 5.0, 80.0       # weight / height^2, kg/m^2


@dataclass
class RenalAssessment:
    status: str                            # "estimated" (OF applied) | "abstained" (OF = 1.0)
    equation: str
    schwartz_k: Optional[float]
    egfr_ml_min_1_73m2: Optional[float]
    bsa_m2: Optional[float]
    gfr_ml_min: Optional[float]            # absolute, de-indexed from 1.73 m^2
    expected_gfr_ml_min: Optional[float]   # Rhodin 2009 for this weight and PMA
    gfr_ratio: Optional[float]             # measured / expected, unclamped (information)
    renal_function_fraction: float         # OF actually applied (1.0 when abstained)
    notes: list[str] = field(default_factory=list)
    safety_stop: bool = False              # the dose must be held until the labs are checked


def renal_reduction_applied(fraction) -> bool:
    """True when a renal OF below 1 was applied. The one cut-off every caller uses."""
    try:
        return float(fraction) < 0.999
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class RenalFraction:
    """The renal fraction the dose uses, and what the case supplied."""
    fraction: float                 # OF passed to the engine for renal pathways
    supplied: Optional[float]       # the usable supplied fraction (after cap/floor), else None
    note: Optional[str] = None      # set when a supplied value was capped, floored or ignored


def _usable_supplied_fraction(raw) -> tuple[Optional[float], Optional[str]]:
    """A supplied renal fraction made safe to use, and a note when it was changed or ignored.

    Never above 1 (the starting dose is never raised for kidney function), never below the
    engine floor; blank means not supplied; anything else unusable is ignored, with a note.
    """
    if raw is None or raw == "":
        return None, None
    value = None if isinstance(raw, bool) else non_negative(raw)
    if value is None:
        return None, (f"RENAL function: the renal fraction supplied with the case ({raw!r}) "
                      "was ignored because it is not a number from 0 to 1.")
    if value > 1.0:
        return 1.0, (f"RENAL function: the supplied renal fraction {value:g} was capped at "
                     "1.0; the starting dose is never raised for kidney function.")
    if value < OF_FLOOR:
        return OF_FLOOR, (f"RENAL function: the supplied renal fraction {value:g} was raised "
                          f"to the engine floor of {OF_FLOOR:g}. Severe impairment or "
                          "dialysis needs a specialist regimen; dose by TDM.")
    return value, None


def renal_fraction_for_dose(assessment: Optional[RenalAssessment], supplied_raw) -> RenalFraction:
    """The renal fraction for the dose, from the creatinine assessment and any supplied value.

    A usable supplied fraction is used, except that a lower creatinine estimate wins
    (conservative starting dose). With nothing supplied, the lab fraction (1.0 without labs).
    """
    supplied, note = _usable_supplied_fraction(supplied_raw)
    lab = assessment.renal_function_fraction if assessment else 1.0
    if not supplied:
        return RenalFraction(lab, None, note)
    estimated = assessment is not None and assessment.status == "estimated"
    return RenalFraction(min(supplied, lab) if estimated else supplied, supplied, note)


def renal_safety_stop_reason(assessment: Optional[RenalAssessment]) -> Optional[str]:
    """Why the dose must be held for the creatinine safety stop, else None."""
    if assessment is None or not assessment.safety_stop:
        return None
    return " ".join(assessment.notes) or "SAFETY STOP — implausible serum creatinine."


def mosteller_bsa_m2(height_cm: float, weight_kg: float) -> float:
    """Mosteller RD, N Engl J Med 1987;317:1098 (PMID 3657876)."""
    return math.sqrt(height_cm * weight_kg / 3600.0)


def expected_gfr_ml_min(weight_kg: float, pma_weeks: float) -> float:
    """GFR (mL/min) the engine assumes for this child: Rhodin 2009 size x maturation."""
    p = MATURATION["renal_gfr"]
    return (
        ADULT_GFR_ML_MIN_PER_70KG
        * allometric_scale(weight_kg, CL_EXPONENT)
        * maturation_factor(pma_weeks, p["tm50_weeks"], p["hill"])
    )


def _positive(x) -> Optional[float]:
    v = non_negative(x)
    return v if v else None


def assess_renal_function(
    *,
    weight_kg: float,
    height_cm: Optional[float],
    serum_creatinine_mg_dl: Optional[float],
    age_years: Optional[float] = None,
    pma_weeks: Optional[float] = None,
    gestational_age_weeks: Optional[float] = None,
    postnatal_age_weeks: Optional[float] = None,
) -> Optional[RenalAssessment]:
    """Creatinine-based GFR -> renal OF, relative to what is normal for this child.

    Returns None when creatinine, height or weight is missing (nothing to assess).
    """
    h = _positive(height_cm)
    scr = _positive(serum_creatinine_mg_dl)
    wt = _positive(weight_kg)
    if h is None or scr is None or wt is None:
        return None

    notes: list[str] = []

    def abstain(reason: str, *, k=None, egfr=None, expected=None,
                equation="none (abstained)", safety_stop=False):
        notes.append(
            f"{reason} GFR was NOT used to adjust the dose (renal clearance follows maturation "
            "only). Use TDM for renally cleared drugs."
        )
        return RenalAssessment(
            status="abstained", equation=equation, schwartz_k=k, egfr_ml_min_1_73m2=egfr,
            bsa_m2=None, gfr_ml_min=None, expected_gfr_ml_min=expected, gfr_ratio=None,
            renal_function_fraction=1.0, notes=notes, safety_stop=safety_stop,
        )

    if scr > SAFETY_STOP_SCR_MG_DL:
        return abstain(
            f"SAFETY STOP — serum creatinine {scr:g} mg/dL: either a µmol/L value typed as "
            f"mg/dL ({scr:g} µmol/L = {scr / 88.4:.2f} mg/dL) or kidney failure, which needs a "
            "specialist regimen. No dose until creatinine is re-entered in mg/dL.",
            safety_stop=True,
        )
    if scr < MIN_SCR_MG_DL:
        return abstain(f"Serum creatinine {scr:g} mg/dL is implausibly low; check the entry.")
    bmi = wt / (h / 100.0) ** 2
    if not (MIN_BMI <= bmi <= MAX_BMI):
        return abstain(
            f"Height {h:g} cm is implausible for weight {wt:g} kg (BMI {bmi:.0f}); check the entry."
        )

    ages = resolve_ages(age_years, pma_weeks, gestational_age_weeks, postnatal_age_weeks)
    if ages.problem:
        return abstain(f"Ages are unusable ({ages.problem}).")
    pma, ga, pna = ages.pma_weeks, ages.gestational_age_weeks, ages.postnatal_age_weeks
    expected = expected_gfr_ml_min(wt, pma)
    if pna is None:
        return abstain(
            "Postnatal age is unknown (only postmenstrual age given), so no Schwartz "
            "coefficient can be chosen.", expected=expected,
        )
    age_y = pna / 52.0
    if age_y > BEDSIDE_MAX_AGE_YEARS:
        return abstain(
            f"Age {age_y:.1f} y is outside the 1-16 y range in which bedside Schwartz was "
            "derived (Schwartz 2009); adolescent and adult equations are not implemented.",
            expected=expected,
        )
    if ga is not None and ga < PRETERM_BELOW_GA_WEEKS and pna < 52.0:
        return abstain(
            f"PRETERM-born infant (GA {ga:.1f} wk, {pna:.1f} wk old): no cited creatinine-GFR "
            "coefficient (bedside Schwartz 2009 covers ages 1-16 y; Smeets 2022 covers "
            "term-born neonates).", expected=expected,
        )
    if ages.assumed_term:
        if pna < NEONATAL_PERIOD_WEEKS:
            return abstain(
                "Gestational age not given for a neonate: the Schwartz coefficient depends on "
                "it (k=0.31 is for term-born neonates only), so it was not guessed.",
                expected=expected,
            )
        notes.append(
            "Gestational age not given: ASSUMED TERM (40 wk) for postmenstrual age. For a "
            "preterm-born infant this overstates expected GFR."
        )

    if pna < NEONATAL_PERIOD_WEEKS:
        k, equation = SCHWARTZ_K_TERM_NEONATE, "Schwartz, term-neonate k=0.31 (Smeets 2022)"
        notes.append(
            "Neonatal eGFR uses k=0.31 (Smeets 2022), which its authors say still needs "
            "validation in a large neonatal cohort."
        )
        if pna < FIRST_DAYS_WEEKS:
            egfr = k * h / scr
            return abstain(
                f"First days after birth (eGFR ~{egfr:.0f} mL/min/1.73m^2 for information): "
                "creatinine partly reflects MATERNAL creatinine and GFR roughly doubles over "
                "days 1-5 (Smeets 2022). Repeat creatinine after day 5.",
                k=k, egfr=egfr, expected=expected, equation=equation,
            )
    else:
        k, equation = SCHWARTZ_K_BEDSIDE, "bedside Schwartz k=0.413 (Schwartz 2009)"
        if age_y < BEDSIDE_MIN_AGE_YEARS:
            notes.append(
                f"Age {age_y:.2f} y is below the 1-16 y range in which bedside Schwartz was "
                "derived (Schwartz 2009); the estimate is extrapolated (k=0.413 from 4 weeks; "
                "the switch from the neonatal k=0.31 at 4 weeks is a step, not a curve)."
            )
        if age_y < KDIGO_MIN_AGE_YEARS:
            notes.append(
                "Under 2 y the comparison is with Rhodin's measured-GFR scale, which bedside "
                "Schwartz was not calibrated against; a normal infant can read slightly below "
                "1x, which errs towards a lower dose."
            )
        notes.append(
            "Schwartz 2009 was derived in children with CKD (measured GFR mostly 15-75) using "
            "enzymatic, IDMS-traceable creatinine; Jaffe creatinine and GFR near or above "
            "normal are less reliable."
        )

    egfr = k * h / scr
    bsa = mosteller_bsa_m2(h, wt)
    gfr_abs = egfr * bsa / 1.73
    ratio = gfr_abs / expected
    if age_y >= KDIGO_MIN_AGE_YEARS:
        raw, basis = egfr / KDIGO_NORMAL_EGFR, f"eGFR / {KDIGO_NORMAL_EGFR:.0f} (KDIGO normal)"
    else:
        raw, basis = ratio, "GFR / expected for weight and age (Rhodin 2009)"
    frac = max(OF_FLOOR, min(1.0, raw))
    if age_y >= KDIGO_MIN_AGE_YEARS and egfr >= ARC_EGFR:
        notes.append(
            f"eGFR ~{egfr:.0f} mL/min/1.73m^2 (>= {ARC_EGFR:.0f}): possible AUGMENTED renal "
            "clearance. The starting dose was NOT increased; use TDM to titrate."
        )
    elif raw < OF_FLOOR:
        notes.append(
            f"Renal function is {raw:.2f}x normal, below the engine floor of {OF_FLOOR}; "
            "renal clearance was floored. Severe impairment or dialysis needs a specialist "
            "regimen and TDM, not this estimate."
        )
    return RenalAssessment(
        status="estimated", equation=f"{equation}; fraction = {basis}", schwartz_k=k,
        egfr_ml_min_1_73m2=egfr, bsa_m2=bsa, gfr_ml_min=gfr_abs, expected_gfr_ml_min=expected,
        gfr_ratio=ratio, renal_function_fraction=frac, notes=notes,
    )


def renal_assessment_for_case(case: dict) -> Optional[RenalAssessment]:
    """assess_renal_function from a case dict (agent and API share this mapping)."""
    return assess_renal_function(
        weight_kg=case.get("weight_kg"),
        height_cm=case.get("height_cm"),
        serum_creatinine_mg_dl=case.get("serum_creatinine_mg_dl"),
        age_years=case.get("age_years"),
        pma_weeks=case.get("pma_weeks"),
        gestational_age_weeks=case.get("gestational_age_weeks"),
        postnatal_age_weeks=case.get("postnatal_age_weeks"),
    )
