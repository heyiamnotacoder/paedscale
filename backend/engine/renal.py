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
from dataclasses import asdict, dataclass, field, replace
from typing import Optional

from engine.ages import resolve_ages
from engine.body_size import MAX_BMI, MIN_BMI  # input sanity limits, shared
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
NEONATAL_PERIOD_WEEKS = 4.0
FIRST_DAYS_WEEKS = 5.0 / 7.0
TERM_GA_WEEKS = 37.0
# Rhodin MM et al., Pediatr Nephrol 2009;24:67-76 (PMID 18846389): mature GFR 121.2 mL/min per
# 70 kg with an allometric exponent of 3/4 — the exponent and curve the engine uses for renal_gfr.
ADULT_GFR_ML_MIN_PER_70KG = 121.2
# KDIGO 2012 CKD guideline (Kidney Int Suppl 2013;3:1-150): G1 (>= 90 mL/min/1.73 m^2) is
# normal; the GFR categories do not apply under 2 years.
KDIGO_NORMAL_EGFR = 90.0
KDIGO_MIN_AGE_YEARS = 2.0
# Augmented renal clearance: >= 130 mL/min/1.73 m^2, the adult critical-care definition, used in
# critically ill children aged 1-21 y by Avedissian SN et al., Pediatr Crit Care Med
# 2017;18:e388-e394 (PMID 28640009). From bedside eGFR it words a warning only; from a MEASURED
# creatinine clearance above it (issue #17) renal clearance may rise above normal.
ARC_EGFR = 130.0
OF_FLOOR = 0.1
# Input sanity limits (not PK values): outside these the entry is almost certainly an error.
MIN_SCR_MG_DL = 0.1
SAFETY_STOP_SCR_MG_DL = 10.0       # a µmol/L value typed as mg/dL, or kidney failure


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
    # Only with a measured (timed urine) creatinine clearance; dropped from renal_to_dict otherwise.
    measured_crcl_ml_min_1_73m2: Optional[float] = None
    arc_threshold_ml_min_1_73m2: Optional[float] = None


_MEASURED_FIELDS = ("measured_crcl_ml_min_1_73m2", "arc_threshold_ml_min_1_73m2")


def renal_to_dict(r: Optional["RenalAssessment"]) -> Optional[dict]:
    """JSON form; the measured-clearance fields appear only when one was given."""
    if r is None:
        return None
    d = asdict(r)
    if r.measured_crcl_ml_min_1_73m2 is None:
        for k in _MEASURED_FIELDS:
            d.pop(k)
    return d


def renal_reduction_applied(fraction) -> bool:
    """True when a renal OF below 1 was applied. The one cut-off every caller uses."""
    try:
        return float(fraction) < 0.999
    except (TypeError, ValueError):
        return False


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
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def assess_renal_function(
    *,
    weight_kg: float,
    height_cm: Optional[float],
    serum_creatinine_mg_dl: Optional[float],
    age_years: Optional[float] = None,
    pma_weeks: Optional[float] = None,
    gestational_age_weeks: Optional[float] = None,
    postnatal_age_weeks: Optional[float] = None,
    measured_crcl_ml_min_1_73m2: Optional[float] = None,
) -> Optional[RenalAssessment]:
    """Kidney function -> renal OF, relative to what is normal for this child.

    Creatinine (bedside Schwartz) can only lower renal clearance. A MEASURED creatinine clearance
    above ARC_EGFR raises it to measured / expected for weight and age (status "augmented"); at
    or below the threshold it changes nothing. A creatinine safety stop always wins. Returns None
    when there is nothing to assess.
    """
    ages = dict(age_years=age_years, pma_weeks=pma_weeks,
                gestational_age_weeks=gestational_age_weeks, postnatal_age_weeks=postnatal_age_weeks)
    base = _assess_creatinine(weight_kg=weight_kg, height_cm=height_cm,
                              serum_creatinine_mg_dl=serum_creatinine_mg_dl, **ages)
    measured = _positive(measured_crcl_ml_min_1_73m2)
    if measured is None or (base is not None and base.safety_stop):
        return base
    return _apply_measured_crcl(base, measured, weight_kg=weight_kg, height_cm=height_cm, **ages)


def _apply_measured_crcl(base: Optional[RenalAssessment], measured: float, *, weight_kg,
                         height_cm, **ages) -> RenalAssessment:
    """ARC from a measured clearance on top of the creatinine assessment (which may be None)."""
    tags = dict(measured_crcl_ml_min_1_73m2=measured, arc_threshold_ml_min_1_73m2=ARC_EGFR)

    def unchanged(note: str) -> RenalAssessment:
        if base is None:
            return RenalAssessment(
                status="abstained", equation="none (abstained)", schwartz_k=None,
                egfr_ml_min_1_73m2=None, bsa_m2=None, gfr_ml_min=None, expected_gfr_ml_min=None,
                gfr_ratio=None, renal_function_fraction=1.0, notes=[note], **tags)
        return replace(base, notes=base.notes + [note], **tags)

    if measured <= ARC_EGFR:
        return unchanged(
            f"Measured creatinine clearance {measured:g} mL/min/1.73m^2 is not above the ARC "
            f"threshold ({ARC_EGFR:.0f}, Avedissian 2017); a measured clearance is used only to "
            "detect ARC, so it did not change the dose.")
    h, wt = _positive(height_cm), _positive(weight_kg)
    if h is None or wt is None:
        return unchanged(
            f"Measured creatinine clearance {measured:g} mL/min/1.73m^2 is above the ARC threshold, "
            "but height is needed to compare it with the GFR expected for this child; renal "
            "clearance was NOT raised. Use TDM.")
    a = resolve_ages(ages["age_years"], ages["pma_weeks"], ages["gestational_age_weeks"],
                     ages["postnatal_age_weeks"])
    if a.problem:
        return unchanged(f"Ages are unusable ({a.problem}); the measured clearance was not used.")
    bsa = mosteller_bsa_m2(h, wt)
    gfr_abs = measured * bsa / 1.73
    expected = expected_gfr_ml_min(wt, a.pma_weeks)
    ratio = gfr_abs / expected
    if ratio <= 1.0:
        return unchanged(
            f"Measured creatinine clearance {measured:g} mL/min/1.73m^2 (~{gfr_abs:.1f} mL/min) is "
            f"not above the ~{expected:.1f} mL/min expected for this weight and age (Rhodin 2009); "
            "renal clearance was not raised.")
    kept = [n for n in (base.notes if base else []) if "possible AUGMENTED" not in n]
    return RenalAssessment(
        status="augmented",
        equation=("measured (timed urine) creatinine clearance; fraction = measured / expected "
                  "for weight and age (Rhodin 2009)"),
        schwartz_k=base.schwartz_k if base else None,
        egfr_ml_min_1_73m2=base.egfr_ml_min_1_73m2 if base else None,
        bsa_m2=bsa, gfr_ml_min=gfr_abs, expected_gfr_ml_min=expected, gfr_ratio=ratio,
        renal_function_fraction=ratio, notes=kept + [
            f"AUGMENTED RENAL CLEARANCE: measured creatinine clearance {measured:g} "
            f"mL/min/1.73m^2 (> {ARC_EGFR:.0f}, Avedissian 2017) = ~{gfr_abs:.1f} mL/min, "
            f"{ratio:.2f}x the ~{expected:.1f} mL/min expected for this weight and age (Rhodin "
            "2009). Renal clearance raised by that factor, with no cited upper cap. Creatinine "
            "is also secreted, so a creatinine clearance can read above the true GFR. TDM "
            "required."],
        **tags)


def _assess_creatinine(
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
    if ga is not None and ga < TERM_GA_WEEKS and pna < 52.0:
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
        measured_crcl_ml_min_1_73m2=case.get("measured_crcl_ml_min_1_73m2"),
    )
