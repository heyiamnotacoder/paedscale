"""
PaedScale — deterministic pharmacokinetic engine.

This is the "trivial to code, must be exactly right" layer. It applies allometric
scaling (WT^0.75 for clearance) and the Anderson–Holford maturation function
(pathway by pathway) to turn adult PK into a pediatric clearance/volume, then solves
for the dose that reproduces the adult exposure on the drug's effect-driving metric.

Pure functions only — no I/O, no LLM. Callable both as a Claude tool and from unit
tests with no API key.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from engine.constants import (
    ADULT_PMA_WEEKS,
    CL_EXPONENT,
    MATURATION,
    REFERENCE_WEIGHT_KG,
    VD_EXPONENT,
)


# ---------------------------------------------------------------------------
# Renal function estimation (labs -> organ-function modifier)
# ---------------------------------------------------------------------------
# Bedside Schwartz constant (Schwartz GJ et al., J Am Soc Nephrol 2009;20:629-637,
# PMID 19158356; derived in children aged 1-16 y with CKD): a
# height/creatinine estimate validated in CHILDREN. Cockcroft-Gault is adult-
# derived (uses 140 - age) and materially overestimates GFR in the young, so it
# is deliberately NOT used here.
SCHWARTZ_K_BEDSIDE = 0.413

# Smeets NJL et al., J Am Soc Nephrol 2022;33:1277-1292 (PMID 35474022): updated Schwartz
# coefficient for healthy TERM-born neonates in the first 4 weeks after birth.
SCHWARTZ_K_TERM_NEONATE = 0.31
NEONATAL_PERIOD_WEEKS = 4.0
TERM_GA_WEEKS = 37.0
FIRST_DAYS_WEEKS = 5.0 / 7.0   # Smeets 2022: GFR doubles over days 1-5
# Input sanity limits (not PK values): outside these the input is almost certainly an entry or
# unit error, so the estimate abstains rather than cutting a dose on it.
MIN_GA_WEEKS, MAX_GA_WEEKS = 20.0, 45.0
MIN_HEIGHT_CM, MAX_HEIGHT_CM = 25.0, 220.0
MAX_SCR_MG_DL = 20.0           # higher is almost always a µmol/L value typed as mg/dL
# KDIGO 2012 CKD guideline (Kidney Int Suppl 2013;3:1-150): GFR category G1 (>= 90 mL/min/
# 1.73 m^2) is normal; the categories do not apply under 2 years. Bedside Schwartz was derived
# in children with CKD and under-reads normal GFR, so from age 2 a G1 value is not cut.
KDIGO_NORMAL_EGFR = 90.0
KDIGO_MIN_AGE_YEARS = 2.0
# Augmented renal clearance: eGFR >= 130 mL/min/1.73 m^2 is the adult critical-care definition,
# also used in pediatric ARC studies (some use higher). Used ONLY to word a warning; never a dose.
ARC_EGFR = 130.0
PEDIATRIC_MAX_AGE_YEARS = 18.0
# Rhodin MM et al., Pediatr Nephrol 2009;24:67-76 (PMID 18846389): mature GFR with an
# allometric exponent of 3/4 is 121.2 mL/min per 70 kg (95% CI 117-125). Same exponent and
# maturation curve the engine applies to the renal_gfr pathway, so the ratio below is
# "measured GFR / the GFR the engine already assumes for this child".
ADULT_GFR_ML_MIN_PER_70KG = 121.2
OF_FLOOR = 0.1


@dataclass
class RenalAssessment:
    status: str                            # "estimated" (OF applied) | "abstained" (OF = 1.0)
    equation: str
    schwartz_k: Optional[float]
    egfr_ml_min_1_73m2: Optional[float]
    bsa_m2: Optional[float]
    gfr_ml_min: Optional[float]            # absolute, de-indexed from 1.73 m^2
    expected_gfr_ml_min: Optional[float]   # Rhodin 2009 for this weight and PMA
    gfr_ratio: Optional[float]             # measured / expected, unclamped
    renal_function_fraction: float         # OF actually applied (1.0 when abstained)
    notes: list[str] = field(default_factory=list)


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


def _finite(x, *, allow_zero: bool) -> Optional[float]:
    """float(x) when finite and > 0 (or >= 0 with allow_zero); else None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return v if (v > 0 or (allow_zero and v == 0)) else None


@dataclass
class _Ages:
    pma_weeks: Optional[float]
    gestational_age_weeks: Optional[float]   # None = unknown
    postnatal_age_weeks: Optional[float]     # None = unknown
    assumed_term: bool = False               # PMA built from an assumed 40-wk gestation
    problem: Optional[str] = None            # set when the ages are unusable or inconsistent


def _resolve_ages(age_years, pma_weeks, gestational_age_weeks, postnatal_age_weeks) -> _Ages:
    """Resolve PMA, GA and postnatal age ONCE, from whichever values were supplied.

    Shared by the dose (compute_pediatric_dose) and the renal assessment so both use the same
    PMA. Priority for PMA: explicit pma_weeks > GA + postnatal age > assumed term + postnatal
    age. Postnatal age comes from postnatal_age_weeks, else age_years, else PMA - GA.
    """
    supplied = {
        "postmenstrual age": pma_weeks, "gestational age": gestational_age_weeks,
        "postnatal age": postnatal_age_weeks, "age": age_years,
    }
    vals = {k: _finite(v, allow_zero=True) for k, v in supplied.items()}
    for name, raw in supplied.items():
        if raw is not None and vals[name] is None:
            return _Ages(None, None, None, problem=f"{name} is negative or not a number")
    pma, ga, pna, age_y = (vals["postmenstrual age"], vals["gestational age"],
                           vals["postnatal age"], vals["age"])
    if ga is not None and not (MIN_GA_WEEKS <= ga <= MAX_GA_WEEKS):
        return _Ages(None, None, None, problem=(
            f"gestational age {ga:g} wk is outside {MIN_GA_WEEKS:g}-{MAX_GA_WEEKS:g} wk"))
    if pna is None and age_y is not None:
        pna = age_y * 52.0
    if pna is None and pma is not None and ga is not None:
        pna = pma - ga
    assumed_term = False
    if pma is None and pna is not None:
        if ga is None:
            assumed_term = pna < 104.0
            pma = 40.0 + pna
        else:
            pma = ga + pna
    if pma is None:
        return _Ages(None, ga, pna, problem="no age was given")
    problem = None
    if pna is not None:
        implied_ga = pma - pna
        if ga is None and not assumed_term and pma_weeks is not None:
            if MIN_GA_WEEKS <= implied_ga <= MAX_GA_WEEKS:
                ga = implied_ga
            else:
                problem = (f"ages are inconsistent: postmenstrual {pma:g} wk minus postnatal "
                           f"{pna:g} wk implies a gestational age of {implied_ga:g} wk")
        elif ga is not None and abs(implied_ga - ga) > 2.0:
            problem = (f"ages are inconsistent: postmenstrual {pma:g} wk, postnatal {pna:g} wk "
                       f"and gestational {ga:g} wk do not add up")
    if pna is not None and pna < 0:
        problem = "ages are inconsistent: postnatal age comes out negative"
    return _Ages(pma, ga, pna, assumed_term=assumed_term, problem=problem)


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
    """Creatinine-based GFR -> renal organ-function modifier, relative to the AGE-EXPECTED GFR.

    Returns None when creatinine, height or weight is missing (nothing to assess). Whenever the
    labs cannot be interpreted with a cited equation the result is status="abstained" with
    OF = 1.0: maturation alone governs, and the notes say why.
    """
    h = _finite(height_cm, allow_zero=False)
    scr = _finite(serum_creatinine_mg_dl, allow_zero=False)
    wt = _finite(weight_kg, allow_zero=False)
    if h is None or scr is None or wt is None:
        return None

    notes: list[str] = []

    def abstain(reason: str, *, k=None, egfr=None, expected=None, equation="none (abstained)"):
        notes.append(
            f"{reason} GFR was NOT used to adjust the dose (renal clearance follows maturation "
            "only). Use TDM for renally cleared drugs."
        )
        return RenalAssessment(
            status="abstained", equation=equation, schwartz_k=k, egfr_ml_min_1_73m2=egfr,
            bsa_m2=None, gfr_ml_min=None, expected_gfr_ml_min=expected, gfr_ratio=None,
            renal_function_fraction=1.0, notes=notes,
        )

    if scr > MAX_SCR_MG_DL:
        return abstain(
            f"Serum creatinine {scr:g} mg/dL is implausible: it looks like a µmol/L value "
            f"(divide by 88.4 for mg/dL)."
        )
    if not (MIN_HEIGHT_CM <= h <= MAX_HEIGHT_CM):
        return abstain(f"Height {h:g} cm is implausible; check the entry.")

    ages = _resolve_ages(age_years, pma_weeks, gestational_age_weeks, postnatal_age_weeks)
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
    if age_y > PEDIATRIC_MAX_AGE_YEARS:
        return abstain(
            f"Age {age_y:.0f} y is adult: the pediatric Schwartz equations do not apply.",
            expected=expected,
        )
    if ga is not None and ga < TERM_GA_WEEKS and pna < 52.0:
        return abstain(
            f"PRETERM-born infant (GA {ga:.0f} wk, {pna:.0f} wk old): no cited creatinine-GFR "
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
        if not (1.0 <= age_y <= 16.0):
            notes.append(
                f"Age {age_y:.1f} y is outside the 1-16 y range in which bedside Schwartz "
                "was derived (Schwartz 2009, CKiD); the estimate is extrapolated."
            )

    egfr = k * h / scr
    bsa = mosteller_bsa_m2(h, wt)
    gfr_abs = egfr * bsa / 1.73
    ratio = gfr_abs / expected
    frac = max(OF_FLOOR, min(1.0, ratio))
    if age_y >= KDIGO_MIN_AGE_YEARS and egfr >= KDIGO_NORMAL_EGFR:
        frac = 1.0  # KDIGO G1: normal; bedside Schwartz under-reads normal GFR
    if age_y >= KDIGO_MIN_AGE_YEARS and egfr >= ARC_EGFR:
        notes.append(
            f"eGFR ~{egfr:.0f} mL/min/1.73m^2 (>= {ARC_EGFR:.0f}): possible AUGMENTED renal "
            "clearance. The starting dose was NOT increased; use TDM to titrate."
        )
    elif ratio < OF_FLOOR:
        notes.append(
            f"Estimated GFR is {ratio:.2f}x expected, below the engine floor of {OF_FLOOR}; "
            "renal clearance was floored. Severe impairment or dialysis needs a specialist "
            "regimen and TDM, not this estimate."
        )
    return RenalAssessment(
        status="estimated", equation=equation, schwartz_k=k, egfr_ml_min_1_73m2=egfr,
        bsa_m2=bsa, gfr_ml_min=gfr_abs, expected_gfr_ml_min=expected, gfr_ratio=ratio,
        renal_function_fraction=frac, notes=notes,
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


# ---------------------------------------------------------------------------
# Core maturation math
# ---------------------------------------------------------------------------
def maturation_factor(pma_weeks: float, tm50_weeks: float, hill: float) -> float:
    """Anderson–Holford sigmoidal maturation: fraction of adult activity at a given PMA.

    Normalised so that an adult (PMA = ADULT_PMA_WEEKS) returns ~1.0.
    """
    def _hill(pma: float) -> float:
        return pma ** hill / (tm50_weeks ** hill + pma ** hill)

    mf = _hill(pma_weeks)
    mf_adult = _hill(ADULT_PMA_WEEKS)
    return mf / mf_adult if mf_adult else mf


def allometric_scale(weight_kg: float, exponent: float) -> float:
    """(WT / 70) ** exponent."""
    return (weight_kg / REFERENCE_WEIGHT_KG) ** exponent


# ---------------------------------------------------------------------------
# I/O containers
# ---------------------------------------------------------------------------
@dataclass
class PathwayResult:
    pathway: str
    label: str
    fraction: float                # fm for this pathway
    maturation_factor: float       # MF(PMA) for this pathway (0..1)
    organ_function_modifier: float # OF (renal/hepatic impairment), 1.0 = normal
    cl_child_l_h: float            # this pathway's contribution to child clearance
    source: str


@dataclass
class DoseResult:
    # child physiology
    pma_weeks: float
    weight_kg: float
    cl_child_l_h: float
    vd_child_l: float
    half_life_h: float
    cl_fraction_of_adult: float    # child CL as fraction of adult CL (the headline gap)
    # per-pathway breakdown
    pathways: list[PathwayResult] = field(default_factory=list)
    # dose
    target_metric: str = ""
    recommended_dose_mg_per_day: Optional[float] = None
    recommended_dose_mg_per_kg_per_day: Optional[float] = None
    suggested_interval_h: Optional[float] = None
    dose_basis: str = ""           # human-readable explanation of the solve
    # safety
    warnings: list[str] = field(default_factory=list)
    # hard stop: set when the case is NOT prescribable (non-viable route / above-toxic dose).
    # When True, recommended_dose_* is held at None and block_reason carries the message.
    blocked: bool = False
    block_reason: str = ""


def _resolve_pma_weeks(
    age_years: Optional[float],
    pma_weeks: Optional[float],
    gestational_age_weeks: Optional[float],
    postnatal_age_weeks: Optional[float],
    assume_term: bool = True,
) -> tuple[float, list[str]]:
    """Postmenstrual age (weeks) for the dose, via the same resolver as the renal assessment.

    If a child < 2 yr has no gestational age, term is assumed and a warning is returned.
    """
    ages = _resolve_ages(age_years, pma_weeks, gestational_age_weeks, postnatal_age_weeks)
    if ages.pma_weeks is None:
        raise ValueError(
            "Provide one of: pma_weeks, (gestational+postnatal), or age_years"
            + (f" ({ages.problem})." if ages.problem else ".")
        )
    warnings: list[str] = []
    if ages.assumed_term and assume_term:
        warnings.append(
            "PMA not supplied for a child < 2 yr — assumed TERM gestation (40 wk). "
            "For a preterm infant this understates immaturity and OVER-estimates the dose."
        )
    return ages.pma_weeks, warnings


def compute_pediatric_dose(
    *,
    drug: str,
    weight_kg: float,
    cl_adult_l_h: float,
    vd_adult_l: float,
    fm: dict[str, float],
    target_metric: str = "css",
    age_years: Optional[float] = None,
    pma_weeks: Optional[float] = None,
    gestational_age_weeks: Optional[float] = None,
    postnatal_age_weeks: Optional[float] = None,
    adult_dose_mg_per_day: Optional[float] = None,
    adult_interval_h: Optional[float] = None,
    renal_function_fraction: float = 1.0,   # OF for renal pathways (1.0 = normal)
    hepatic_function_fraction: float = 1.0, # OF for hepatic pathways (1.0 = normal)
    toxic_dose_mg_per_kg_per_day: Optional[float] = None,
    effective_dose_mg_per_kg_per_day: Optional[float] = None,
    route: str = "iv",                      # child administration route ("iv" | "oral")
    # None = unknown F (oral hard-stops as data gap). Do not default to 1.0 — that invents absorption.
    oral_bioavailability: Optional[float] = None,
    routes_allowed: Optional[list[str]] = None,  # explicit viable routes; None = infer from F
    assume_term: bool = True,
    # Sampled curves from engine/uncertainty.py only. Not in the agent tool schema or
    # _COMPUTE_KEYS, so the model can never pass invented curves.
    maturation: Optional[dict] = None,
) -> DoseResult:
    """Scale adult PK to a pediatric dose via allometry × pathway-wise maturation.

    `fm` maps MATURATION pathway keys -> fraction of clearance (should sum to ~1 for the
    cleared fraction). Any pathway key not present in MATURATION raises — the engine will
    not invent a maturation curve (cite-or-abstain at the code level).

    `target_metric`: css/auc (maintenance, clearance-matched), cmax (peak, volume-matched),
    or time_mic (β-lactam fT>MIC — solved like css but flagged as a proxy only).
    `route`/`oral_bioavailability`: for route="oral" the systemic-matched dose is divided by
    F to give the administered oral dose (F is treated as the adult value — a data-gap flag
    is raised because pediatric absorption can differ).
    """
    pma, warnings = _resolve_pma_weeks(
        age_years, pma_weeks, gestational_age_weeks, postnatal_age_weeks, assume_term
    )

    fm = fm or {}
    fm_total = sum(fm.values()) if fm else 0.0
    # Structurally invalid attribution → hard stop (no invented maturation, no double-count).
    # Empty fm would otherwise dose 100% unattributed mature allometry (over-dose risk in young).
    # Over-sum (>1.05) double-counts pathway clearance. Under-sum still allowed with flag below.
    if not fm or fm_total <= 0:
        blocked = DoseResult(
            pma_weeks=pma, weight_kg=weight_kg, cl_child_l_h=0.0, vd_child_l=0.0,
            half_life_h=float("inf"), cl_fraction_of_adult=0.0, target_metric=target_metric,
            warnings=list(warnings), blocked=True,
            block_reason=(
                "SAFETY STOP — empty or zero fm attribution; refusing to dose without a "
                "maturing pathway map (cite-or-abstain)."
            ),
        )
        blocked.dose_basis = blocked.block_reason
        blocked.warnings.append(blocked.block_reason)
        return blocked
    if fm_total > 1.05:
        blocked = DoseResult(
            pma_weeks=pma, weight_kg=weight_kg, cl_child_l_h=0.0, vd_child_l=0.0,
            half_life_h=float("inf"), cl_fraction_of_adult=0.0, target_metric=target_metric,
            warnings=list(warnings), blocked=True,
            block_reason=(
                f"SAFETY STOP — fm fractions sum to {fm_total:.2f} (>1.05); refusing to "
                "double-count clearance pathways."
            ),
        )
        blocked.dose_basis = blocked.block_reason
        blocked.warnings.append(blocked.block_reason)
        return blocked
    if not (0.5 <= fm_total <= 1.001):
        warnings.append(
            f"fm split sums to {fm_total:.2f} (expected ~1.0) — pathway attribution is "
            "incomplete or inconsistent; treat clearance estimate as uncertain."
        )

    curves = MATURATION if maturation is None else maturation
    cl_scale = allometric_scale(weight_kg, CL_EXPONENT)
    pathways: list[PathwayResult] = []
    cl_child = 0.0

    for pathway, fraction in fm.items():
        if pathway not in curves:
            raise ValueError(
                f"No maturation curve for pathway '{pathway}'. Refusing to invent one — "
                f"known pathways: {sorted(curves)}. Flag as a data gap instead."
            )
        params = curves[pathway]
        mf = maturation_factor(pma, params["tm50_weeks"], params["hill"])
        of = renal_function_fraction if pathway.startswith("renal") else hepatic_function_fraction
        cl_pathway = cl_adult_l_h * fraction * cl_scale * mf * of
        cl_child += cl_pathway
        pathways.append(
            PathwayResult(
                pathway=pathway,
                label=params["label"],
                fraction=fraction,
                maturation_factor=mf,
                organ_function_modifier=of,
                cl_child_l_h=cl_pathway,
                source=params["source"],
            )
        )

    # Any un-attributed clearance (1 - fm_total) is carried at allometric scale only,
    # i.e. assumed mature — but flagged, never silently ignored.
    unattributed = max(0.0, 1.0 - fm_total)
    if unattributed > 0.01:
        cl_child += cl_adult_l_h * unattributed * cl_scale
        warnings.append(
            f"{unattributed*100:.0f}% of clearance is unattributed to a maturing pathway "
            "and was scaled by size only (assumed adult-like) — a source of error in the young."
        )

    vd_child = vd_adult_l * allometric_scale(weight_kg, VD_EXPONENT)
    half_life = math.log(2) * vd_child / cl_child if cl_child > 0 else float("inf")
    cl_fraction_adult = cl_child / cl_adult_l_h if cl_adult_l_h else float("nan")

    result = DoseResult(
        pma_weeks=pma,
        weight_kg=weight_kg,
        cl_child_l_h=cl_child,
        vd_child_l=vd_child,
        half_life_h=half_life,
        cl_fraction_of_adult=cl_fraction_adult,
        pathways=pathways,
        target_metric=target_metric,
        warnings=warnings,
    )

    # ---- route viability HARD STOP ----------------------------------------
    # A non-prescribable route yields NO dose (not a soft flag). Non-viable when an explicit
    # allow-list excludes the route, or oral with known F<=0 (not systemically absorbed).
    # Unknown F (None) is a data gap — block without claiming F=0.
    _route = (route or "iv").lower()
    if routes_allowed and _route not in {r.lower() for r in routes_allowed}:
        result.blocked = True
        result.block_reason = (
            f"SAFETY STOP — ROUTE NOT VIABLE: {_route} is not among allowed routes "
            f"{sorted({r.lower() for r in routes_allowed})} for {drug}."
        )
        result.dose_basis = result.block_reason
        result.warnings.append(result.block_reason)
        return result
    if _route == "oral" and oral_bioavailability is None:
        result.blocked = True
        result.block_reason = (
            f"SAFETY STOP — oral bioavailability unknown for {drug} (data gap); cannot "
            "convert a systemic-matched dose to an administered oral dose without inventing F."
        )
        result.dose_basis = result.block_reason
        result.warnings.append(result.block_reason)
        return result
    if _route == "oral" and oral_bioavailability <= 0:
        result.blocked = True
        result.block_reason = (
            f"SAFETY STOP — ROUTE NOT VIABLE: {drug} is not systemically absorbed via the "
            f"oral route (F={oral_bioavailability}); a systemic-exposure-matched dose cannot "
            "be delivered this way. IV/IM required."
        )
        result.dose_basis = result.block_reason
        result.warnings.append(result.block_reason)
        return result  # withhold the dose solve entirely

    # ---- dose solve -------------------------------------------------------
    # css / auc / time_mic all match the ADULT SYSTEMIC exposure by scaling the daily
    # dose-rate on the clearance ratio. time_mic (β-lactams) is solved the same way but
    # is only a PROXY — see the flag below.
    metric = target_metric.lower()
    if metric in ("css", "auc", "time_mic"):
        # exposure(AUC/Css) = dose_rate / CL  ->  match adult by scaling on clearance ratio
        if adult_dose_mg_per_day is not None:
            dose_rate_child = adult_dose_mg_per_day * (cl_child / cl_adult_l_h)
            result.recommended_dose_mg_per_day = dose_rate_child
            result.recommended_dose_mg_per_kg_per_day = dose_rate_child / weight_kg
            result.dose_basis = (
                f"Maintenance dose-rate matched on {metric.upper()}: "
                f"child clearance is {cl_fraction_adult:.0%} of the adult total, so the "
                f"daily dose is scaled by that same clearance ratio."
            )
        else:
            result.dose_basis = (
                f"{metric.upper()}-driven drug, but no adult daily dose supplied — "
                "cannot solve an absolute dose; clearance/volume returned for downstream use."
            )
        if metric == "time_mic":
            result.warnings.append(
                "TIME>MIC (fT>MIC) drug: the total-daily-dose match is a PROXY only — "
                "efficacy is governed by the FRACTION of the dosing interval above MIC, not "
                "by total exposure. Give frequently (e.g. q4–6h) or by extended/continuous "
                "infusion; treat concordance as DIRECTIONAL (grade ceiling B)."
            )
            # Force a half-life-anchored interval if the caller gave no adult interval to scale.
            if adult_interval_h is None and cl_child > 0 and math.isfinite(half_life):
                result.suggested_interval_h = half_life
                result.dose_basis += (
                    f" Interval anchored to one child half-life (~{half_life:.1f} h) as a "
                    "frequent-dosing placeholder; the fT>MIC target sets the real interval."
                )
    elif metric == "cmax":
        # peak concentration ~ dose / Vd  ->  match adult on volume ratio
        if adult_dose_mg_per_day is not None:
            dose_child = adult_dose_mg_per_day * (vd_child / vd_adult_l)
            result.recommended_dose_mg_per_day = dose_child
            result.recommended_dose_mg_per_kg_per_day = dose_child / weight_kg
            result.dose_basis = (
                "Peak-driven (Cmax) drug: dose matched on volume-of-distribution ratio "
                f"({vd_child/vd_adult_l:.2f}× adult Vd)."
            )
        else:
            result.dose_basis = "Cmax-driven drug, but no adult dose supplied to match against."
    else:
        result.dose_basis = f"Unknown target_metric '{target_metric}'."

    # ---- oral bioavailability -------------------------------------------------
    # The solve above yields the SYSTEMIC-matched dose (what must reach the circulation
    # to reproduce adult exposure). For an oral route only a fraction F is absorbed, so
    # the ADMINISTERED oral dose = systemic dose / F. Applied before the safety check so
    # the toxic/effective bounds are compared against the dose actually given.
    if route.lower() == "oral" and result.recommended_dose_mg_per_day is not None:
        if not (0.0 < oral_bioavailability <= 1.0):
            result.warnings.append(
                f"Oral route requested but F={oral_bioavailability} is out of range (0,1] — "
                "bioavailability correction skipped; dose is the systemic-equivalent amount."
            )
        else:
            result.recommended_dose_mg_per_day /= oral_bioavailability
            result.recommended_dose_mg_per_kg_per_day = (
                result.recommended_dose_mg_per_day / weight_kg
            )
            result.dose_basis += (
                f" Oral route: administered dose = systemic-matched dose / F "
                f"(F={oral_bioavailability:.2f})."
            )
            result.warnings.append(
                "Oral bioavailability F applied as the ADULT value — pediatric absorption "
                "(F) can differ (immature gut, first-pass, formulation); this is a data-gap "
                "assumption that shifts the oral dose if pediatric F is not adult-like."
            )

    # interval suggestion: scale adult interval by half-life prolongation
    if adult_interval_h is not None and cl_child > 0:
        adult_hl = math.log(2) * vd_adult_l / cl_adult_l_h
        ratio = half_life / adult_hl if adult_hl else 1.0
        result.suggested_interval_h = adult_interval_h * ratio
        if ratio > 1.3:
            result.warnings.append(
                f"Child half-life is {ratio:.1f}× the adult value — interval likely needs "
                "EXTENSION to avoid accumulation, not just a smaller dose."
            )

    # ---- safety bounds ----------------------------------------------------
    dpk = result.recommended_dose_mg_per_kg_per_day
    if dpk is not None:
        if toxic_dose_mg_per_kg_per_day is not None and dpk > toxic_dose_mg_per_kg_per_day:
            # HARD STOP: an above-toxic dose is never returned as a recommendation.
            result.blocked = True
            result.block_reason = (
                f"SAFETY STOP — DOSE EXCEEDS TOXIC THRESHOLD: computed {dpk:.2f} mg/kg/day "
                f"> toxic {toxic_dose_mg_per_kg_per_day} mg/kg/day; not prescribable."
            )
            result.warnings.append(result.block_reason)
            result.recommended_dose_mg_per_day = None
            result.recommended_dose_mg_per_kg_per_day = None
        if effective_dose_mg_per_kg_per_day is not None and dpk < effective_dose_mg_per_kg_per_day:
            # Below-effective stays a SOFT flag — a sub-therapeutic estimate is still informative.
            result.warnings.append(
                f"CALCULATED DOSE {dpk:.2f} mg/kg/day is BELOW the minimum effective dose "
                f"({effective_dose_mg_per_kg_per_day} mg/kg/day) — likely sub-therapeutic."
            )

    return result


def result_to_dict(r: DoseResult) -> dict:
    """Flatten a DoseResult for JSON / tool-return."""
    return {
        "pma_weeks": round(r.pma_weeks, 1),
        "weight_kg": r.weight_kg,
        "cl_child_l_h": round(r.cl_child_l_h, 3),
        "vd_child_l": round(r.vd_child_l, 2),
        "half_life_h": round(r.half_life_h, 2),
        "cl_fraction_of_adult": round(r.cl_fraction_of_adult, 3),
        "target_metric": r.target_metric,
        "recommended_dose_mg_per_day": (
            round(r.recommended_dose_mg_per_day, 2)
            if r.recommended_dose_mg_per_day is not None else None
        ),
        "recommended_dose_mg_per_kg_per_day": (
            round(r.recommended_dose_mg_per_kg_per_day, 3)
            if r.recommended_dose_mg_per_kg_per_day is not None else None
        ),
        "suggested_interval_h": (
            round(r.suggested_interval_h, 1) if r.suggested_interval_h is not None else None
        ),
        "dose_basis": r.dose_basis,
        "pathways": [
            {
                "pathway": p.pathway,
                "label": p.label,
                "fraction": p.fraction,
                "maturation_factor": round(p.maturation_factor, 3),
                "organ_function_modifier": p.organ_function_modifier,
                "cl_child_l_h": round(p.cl_child_l_h, 3),
                "source": p.source,
            }
            for p in r.pathways
        ],
        "warnings": r.warnings,
        "blocked": r.blocked,
        "block_reason": r.block_reason,
    }
