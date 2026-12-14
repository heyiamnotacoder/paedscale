"""
PaedScale — body-size descriptors for obese children (deterministic; no I/O beyond one
bundled public-domain table, no LLM).

The engine scales clearance by WT^0.75 and volume by WT. By default WT is the child's total
body weight (TBW) and nothing here changes that. A clinician may instead CHOOSE the weight the
dose is built on: ideal (IBW), lean (LBW) or adjusted (AdjBW) body weight. The choice is never
made automatically; every number below carries its source.

  TBW   identity.
  IBW   BMI method: IBW = BMI at the 50th centile for age and sex x height^2.
        Phillips S et al., Nutr Clin Pract 2007;22:240-5 (PMID 17374798,
        doi:10.1177/0115426507022002240); compared with other methods by Callaghan LC &
        Walker JD, Anaesthesia 2015;70:176-82 (PMID 25289986, doi:10.1111/anae.12860).
        50th-centile BMI: CDC 2000 BMI-for-age LMS table (column M), Kuczmarski RJ et al.,
        Vital Health Stat 11 2002;(246):1-190 (PMID 12043359).
  LBW   Peters AM et al., Br J Anaesth 2011;106:719-23 (PMID 21498495,
        doi:10.1093/bja/aer057): eLBM (kg) = 3.8 x eECV (L), where eECV is the height/weight
        equation of Bird NJ et al., J Nucl Med 2003;44:1037-43 (PMID 12843217):
        eECV = 0.02154 x WT^0.6469 x HT(cm)^0.7236.
  AdjBW IBW + 0.4 x (TBW - IBW). Factor 0.4 as used for aminoglycosides, and for tobramycin
        volume in obese children: Kendrick JG et al., J Pediatr Pharmacol Ther
        2010;15:94-109 (PMID 22477800, doi:10.5863/1551-6776-15.2.94).

Weight status: BMI-for-age percentile from the same CDC LMS table; obesity is BMI-for-age
>= 95th percentile (Barlow SE & Expert Committee, Pediatrics 2007;120 Suppl 4:S164-92,
PMID 18055651, doi:10.1542/peds.2007-2329C). The CDC table covers 2 to < 20 years, so no
descriptor other than TBW is offered outside that range.

Not implemented (future work, docs/obesity_dosing_weight.md): normal fat mass with a
drug-specific Ffat (Anderson BJ & Holford NHG, Paediatr Anaesth 2017;27:1176-84, PMID 29076211,
doi:10.1111/pan.13272) needs a published Ffat per drug.

Table provenance: engine/data/cdc_2000_bmi_for_age_lms.csv is
https://www.cdc.gov/growthcharts/data/zscore/bmiagerev.csv verbatim (public domain),
sha256 cbeea0e8d500ee15c652f3fdc45bcd02cb9c15d4d1e86f4d8048bbfea8d166e5, downloaded
2026-11-30. Sex 1 = male, 2 = female; Agemos is age in months, read (as CDC's own SAS
program does) at completed months + 0.5.
"""

from __future__ import annotations

import csv
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional

# Input sanity limits (not PK values), shared with engine/renal.py: outside these the height or
# weight entry is almost certainly an error.
MIN_BMI, MAX_BMI = 5.0, 80.0       # weight / height^2, kg/m^2

SIZE_DESCRIPTORS = ("tbw", "ibw", "lbw", "adjbw")

LABELS = {
    "tbw": "Total body weight",
    "ibw": "Ideal body weight",
    "lbw": "Lean body weight",
    "adjbw": "Adjusted body weight",
}

CITE_CDC = ("Kuczmarski RJ et al. 2000 CDC Growth Charts for the United States: methods and "
            "development. Vital Health Stat 11. 2002;(246):1-190. PMID 12043359 "
            "(BMI-for-age LMS table, https://www.cdc.gov/growthcharts/data/zscore/bmiagerev.csv)")
CITE_IBW_BMI = ("Phillips S, Edlbeck A, Kirby M, Goday P. Ideal body weight in children. "
                "Nutr Clin Pract 2007;22:240-5. PMID 17374798, doi:10.1177/0115426507022002240")
CITE_IBW_COMPARED = ("Callaghan LC, Walker JD. Anaesthesia 2015;70:176-82. PMID 25289986, "
                     "doi:10.1111/anae.12860")
CITE_LBW = ("Peters AM, Snelling HLR, Glass DM, Bird NJ. Estimation of lean body mass in "
            "children. Br J Anaesth 2011;106:719-23. PMID 21498495, doi:10.1093/bja/aer057")
CITE_ECV = ("Bird NJ, Henderson BL, Lui D, Ballinger JR, Peters AM. Indexing glomerular "
            "filtration rate to suit children. J Nucl Med 2003;44:1037-43. PMID 12843217")
CITE_ADJBW = ("Kendrick JG, Carr RR, Ensom MHH. Pharmacokinetics and drug dosing in obese "
              "children. J Pediatr Pharmacol Ther 2010;15:94-109. PMID 22477800, "
              "doi:10.5863/1551-6776-15.2.94")
CITE_OBESITY = ("Barlow SE, Expert Committee. Pediatrics 2007;120 Suppl 4:S164-92. "
                "PMID 18055651, doi:10.1542/peds.2007-2329C")
CITE_DESCRIPTOR_CHOICE = ("Matson KL, Horton ER, Capino AC; PPAG Advocacy Committee. Medication "
                          "dosage in overweight and obese children. J Pediatr Pharmacol Ther "
                          "2017;22:81-83. PMID 28337087, doi:10.5863/1551-6776-22.1.81")

# Peters 2011: eLBM (kg) = 3.8 x eECV (L).
LBW_PER_ECV = 3.8
# Bird 2003: eECV (L) = 0.02154 x WT(kg)^0.6469 x HT(cm)^0.7236.
ECV_COEF, ECV_WT_EXP, ECV_HT_EXP = 0.02154, 0.6469, 0.7236
# Kendrick 2010: AdjBW = IBW + 0.4 x (TBW - IBW).
ADJBW_FACTOR = 0.4
# Barlow 2007 / CDC: obesity at BMI-for-age >= 95th percentile.
OBESITY_PERCENTILE = 95.0
MIN_AGE_YEARS, MAX_AGE_YEARS = 2.0, 20.0   # CDC BMI-for-age covers 24 to < 240 months

# Prefix of the engine warning when the chosen dosing weight is above TBW (the agent matches it;
# the UI styles it as a stop flag by its wording).
ABOVE_TBW_WARNING = "ABOVE THE TOTAL-BODY-WEIGHT DOSE"

_TABLE = os.path.join(os.path.dirname(__file__), "data", "cdc_2000_bmi_for_age_lms.csv")
_SEX_CODE = {"male": "1", "female": "2"}


@dataclass(frozen=True)
class DosingWeight:
    """The weight a dose is built on, how it was obtained and where the method comes from."""
    descriptor: str
    label: str
    weight_kg: float
    total_body_weight_kg: float
    formula: str
    citations: tuple[str, ...]


def normalise_descriptor(descriptor: Optional[str]) -> str:
    d = str(descriptor or "tbw").strip().lower()
    if d not in SIZE_DESCRIPTORS:
        raise ValueError(f"Unknown size descriptor '{descriptor}'; choose one of "
                         f"{', '.join(SIZE_DESCRIPTORS)}.")
    return d


def size_age_years(age_years: Optional[float],
                   postnatal_age_weeks: Optional[float] = None) -> Optional[float]:
    """Postnatal age in years for the body-size step; None when it is unknown.

    An infant entered only by postnatal weeks still counts as under 2 years. Postmenstrual age
    alone does not give a postnatal age, so it leaves the age unknown (and the descriptor
    refused), never guessed.
    """
    if age_years is not None:
        return float(age_years)
    if postnatal_age_weeks is not None:
        return float(postnatal_age_weeks) * 7.0 / 365.25
    return None


@lru_cache(maxsize=1)
def _lms_rows() -> dict[tuple[str, float], tuple[float, float, float]]:
    with open(_TABLE, newline="") as f:
        # The CDC file repeats its header line before the girls' rows; skip it.
        return {(r["Sex"], float(r["Agemos"])): (float(r["L"]), float(r["M"]), float(r["S"]))
                for r in csv.DictReader(f) if r["Sex"] in _SEX_CODE.values()}


def _lms(sex: str, age_years: float) -> tuple[float, float, float]:
    """CDC L, M, S for a child of this sex and age (row = completed months + 0.5)."""
    months = math.floor(age_years * 12.0 + 1e-9)
    return _lms_rows()[(_SEX_CODE[sex], months + 0.5)]


def _plausible_bmi(weight_kg: float, height_cm: float) -> Optional[float]:
    """BMI in kg/m², or None outside the input sanity limits (a likely entry error)."""
    bmi = weight_kg / (height_cm / 100.0) ** 2
    return bmi if MIN_BMI <= bmi <= MAX_BMI else None


def _check_inputs(descriptor: str, weight_kg: float, height_cm: Optional[float],
                  sex: Optional[str], age: Optional[float]) -> tuple[float, Optional[str]]:
    """Validate what `descriptor` needs; returns (height in m, normalised sex or None)."""
    name = LABELS[descriptor]
    if age is None:
        raise ValueError(f"{name} needs the child's postnatal age; it is not guessed.")
    if age < MIN_AGE_YEARS:
        raise ValueError(
            f"{name} is not offered under 2 years: the obesity scalars and the CDC BMI-for-age "
            "table are for children aged 2 years and over. Dose on total body weight.")
    if age >= MAX_AGE_YEARS:
        raise ValueError(f"{name} is not offered from 20 years: the CDC BMI-for-age table "
                         "ends there. Dose on total body weight.")
    if height_cm is None or height_cm <= 0:
        raise ValueError(f"{name} needs the child's height; it is never guessed.")
    height_m = height_cm / 100.0
    if _plausible_bmi(weight_kg, height_cm) is None:
        bmi = weight_kg / height_m ** 2
        raise ValueError(f"Height {height_cm:g} cm is implausible for weight {weight_kg:g} kg "
                         f"(BMI {bmi:.0f}); check the entry.")
    sex_norm = (sex or "").strip().lower() or None
    if _DESCRIPTORS[descriptor].needs_sex and sex_norm not in _SEX_CODE:
        raise ValueError(f"{name} needs the child's sex (female or male): the CDC median BMI "
                         "differs by sex.")
    return height_m, sex_norm


def _ideal(weight_kg: float, height_m: float, sex: str, age: float) -> DosingWeight:
    _, m50, _ = _lms(sex, age)
    return DosingWeight(
        "ibw", LABELS["ibw"], m50 * height_m ** 2, weight_kg,
        f"BMI method: CDC median BMI for age and sex ({m50:.2f} kg/m²) × height² "
        f"({height_m:.2f} m)²",
        (CITE_IBW_BMI, CITE_IBW_COMPARED, CITE_CDC))


def _lean(weight_kg: float, height_m: float, sex: Optional[str], age: float) -> DosingWeight:
    ecv = ECV_COEF * weight_kg ** ECV_WT_EXP * (height_m * 100.0) ** ECV_HT_EXP
    return DosingWeight(
        "lbw", LABELS["lbw"], LBW_PER_ECV * ecv, weight_kg,
        f"Peters: {LBW_PER_ECV} × eECV; eECV = {ECV_COEF} × WT^{ECV_WT_EXP} × HT(cm)^{ECV_HT_EXP} "
        f"= {ecv:.2f} L",
        (CITE_LBW, CITE_ECV))


def _adjusted(weight_kg: float, height_m: float, sex: str, age: float) -> DosingWeight:
    ideal = _ideal(weight_kg, height_m, sex, age)
    return DosingWeight(
        "adjbw", LABELS["adjbw"], ideal.weight_kg + ADJBW_FACTOR * (weight_kg - ideal.weight_kg),
        weight_kg,
        f"IBW + {ADJBW_FACTOR} × (TBW − IBW), IBW {ideal.weight_kg:.1f} kg ({ideal.formula})",
        (CITE_ADJBW,) + ideal.citations)


@dataclass(frozen=True)
class _Descriptor:
    needs_sex: bool
    resolve: Callable[[float, float, Optional[str], float], DosingWeight]


# One row per descriptor other than TBW.
_DESCRIPTORS = {
    "ibw": _Descriptor(needs_sex=True, resolve=_ideal),
    "lbw": _Descriptor(needs_sex=False, resolve=_lean),      # Peters: height and weight only
    "adjbw": _Descriptor(needs_sex=True, resolve=_adjusted),
}


def dosing_weight(descriptor: Optional[str] = "tbw", *, weight_kg: float,
                  height_cm: Optional[float] = None, sex: Optional[str] = None,
                  age_years: Optional[float] = None,
                  postnatal_age_weeks: Optional[float] = None) -> DosingWeight:
    """Resolve the chosen size descriptor to a weight in kg.

    Raises ValueError with a plain-language reason when the descriptor cannot be computed for
    this child (missing height, sex or age; age outside 2 to < 20 years; implausible BMI). It
    never guesses a missing input.
    """
    descriptor = normalise_descriptor(descriptor)
    if descriptor == "tbw":
        return DosingWeight("tbw", LABELS["tbw"], weight_kg, weight_kg,
                            "measured total body weight", ())
    age = size_age_years(age_years, postnatal_age_weeks)
    height_m, sex_norm = _check_inputs(descriptor, weight_kg, height_cm, sex, age)
    return _DESCRIPTORS[descriptor].resolve(weight_kg, height_m, sex_norm, age)


def weight_status(*, weight_kg: float, height_cm: Optional[float], sex: Optional[str],
                  age_years: Optional[float]) -> Optional[dict]:
    """BMI-for-age percentile and obesity (>= 95th, CDC/Barlow) for a child aged 2 to < 20 y.

    None when it cannot be classified (age outside the CDC table, height or sex missing, or
    an implausible BMI): the caller then keeps its fallback.
    """
    sex_norm = str(sex or "").strip().lower()
    if (age_years is None or not (MIN_AGE_YEARS <= age_years < MAX_AGE_YEARS)
            or not height_cm or height_cm <= 0 or sex_norm not in _SEX_CODE):
        return None
    bmi = _plausible_bmi(weight_kg, height_cm)
    if bmi is None:
        return None
    lam, mu, sigma = _lms(sex_norm, age_years)
    # CDC LMS z-score: z = ((BMI/M)^L - 1) / (L S), or ln(BMI/M) / S when L = 0.
    z = (math.log(bmi / mu) / sigma if abs(lam) < 1e-12
         else ((bmi / mu) ** lam - 1.0) / (lam * sigma))
    percentile = 50.0 * (1.0 + math.erf(z / math.sqrt(2.0)))
    return {"bmi": bmi, "z": z, "percentile": percentile,
            # tolerance: a BMI equal to the CDC P95 value round-trips to 94.9999999
            "obese": percentile >= OBESITY_PERCENTILE - 1e-6,
            "citations": [CITE_CDC, CITE_OBESITY]}


def size_refusal_for_case(case: dict) -> Optional[str]:
    """Why the case's chosen descriptor cannot be computed, or None (also None for TBW)."""
    try:
        dosing_weight(case.get("size_descriptor"), weight_kg=float(case["weight_kg"]),
                      height_cm=case.get("height_cm"), sex=case.get("sex"),
                      age_years=case.get("age_years"),
                      postnatal_age_weeks=case.get("postnatal_age_weeks"))
    except ValueError as e:
        return str(e)
    return None


def body_size_payload(size: DosingWeight, compute_comparison: Callable[[], list]) -> dict:
    """body_size_to_dict plus the four-weight comparison, computed lazily by `compute_comparison()`.

    The comparison is optional context: if it fails, the payload says so (None) and the
    caller keeps its dose.
    """
    out = body_size_to_dict(size)
    try:
        out["comparison"] = compute_comparison()
    except Exception:
        out["comparison"] = None
    return out


def size_kwargs(case: dict) -> dict:
    """compute_pediatric_dose keyword arguments for the case's chosen descriptor ({} if none).

    The one place the API and the agent read the descriptor from: the case, never the model.
    """
    if case.get("size_descriptor") is None:
        return {}
    return {"size_descriptor": case["size_descriptor"], "height_cm": case.get("height_cm"),
            "sex": case.get("sex")}


def body_size_to_dict(size: DosingWeight) -> dict:
    """The weight a dose was built on, for JSON (result page, rationale, export)."""
    return {
        "descriptor": size.descriptor,
        "label": size.label,
        "dosing_weight_kg": round(size.weight_kg, 2),
        "total_body_weight_kg": size.total_body_weight_kg,
        "formula": size.formula,
        "citations": list(size.citations),
    }
