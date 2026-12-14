"""
Child-Pugh class from lab/clinical components (deterministic).

Used only as a *note* for hepatic impairment — never invents a clearance
modifier (hepatic OF stays drug-specific). Standard adult cirrhosis scoring;
pediatric use is uncommon and should be flagged as such by the agent.
"""

from __future__ import annotations

from typing import Any, NamedTuple, Optional

from engine.ages import ASSUMED_TERM_GA_WEEKS, resolve_case_ages


def _bilirubin_points(bilirubin_mg_dl: float) -> int:
    if bilirubin_mg_dl < 2.0:
        return 1
    if bilirubin_mg_dl <= 3.0:
        return 2
    return 3


def _albumin_points(albumin_g_dl: float) -> int:
    if albumin_g_dl > 3.5:
        return 1
    if albumin_g_dl >= 2.8:
        return 2
    return 3


def _inr_points(inr: float) -> int:
    if inr < 1.7:
        return 1
    if inr <= 2.3:
        return 2
    return 3


def _ascites_points(ascites: str) -> int:
    if ascites is None:
        raise ValueError("ascites is required (use none|mild|moderate); no implicit none")
    a = str(ascites).strip().lower()
    if not a:
        raise ValueError("ascites is required (use none|mild|moderate); no implicit none")
    if a in ("none", "absent", "no"):
        return 1
    if a in ("mild", "slight", "1", "grade1"):
        return 2
    if a in ("moderate", "severe", "marked", "2", "3", "mod"):
        return 3
    raise ValueError(f"Unknown ascites value: {ascites!r} (use none|mild|moderate)")


def _encephalopathy_points(encephalopathy: str) -> int:
    if encephalopathy is None:
        raise ValueError("encephalopathy is required (use none|1-2|3-4); no implicit none")
    e = str(encephalopathy).strip().lower().replace(" ", "")
    if not e:
        raise ValueError("encephalopathy is required (use none|1-2|3-4); no implicit none")
    if e in ("none", "absent", "no", "0"):
        return 1
    if e in ("1-2", "1to2", "grade1-2", "grade1", "grade2", "1", "2", "mild"):
        return 2
    if e in ("3-4", "3to4", "grade3-4", "grade3", "grade4", "3", "4", "severe"):
        return 3
    raise ValueError(
        f"Unknown encephalopathy value: {encephalopathy!r} (use none|1-2|3-4)"
    )


def _is_explicit_ascites(value: Any) -> bool:
    """True when the user picked ascites, including explicit none. Empty is not a pick."""
    try:
        _ascites_points(value)
        return True
    except (TypeError, ValueError):
        return False


def _is_explicit_encephalopathy(value: Any) -> bool:
    """True when the user picked encephalopathy, including explicit none."""
    try:
        _encephalopathy_points(value)
        return True
    except (TypeError, ValueError):
        return False


def class_from_score(score: int) -> str:
    """Map total Child-Pugh points to class A/B/C."""
    if score < 5 or score > 15:
        raise ValueError(f"Child-Pugh score {score} out of range 5–15")
    if score <= 6:
        return "A"
    if score <= 9:
        return "B"
    return "C"


def compute_child_pugh(
    bilirubin_mg_dl: float,
    albumin_g_dl: float,
    inr: float,
    ascites: str = "none",
    encephalopathy: str = "none",
) -> dict[str, Any]:
    """
    Compute Child-Pugh score and class from components.

    Returns dict: score, class (A|B|C), component_points.
    Raises ValueError on missing/invalid inputs.
    """
    try:
        bili = float(bilirubin_mg_dl)
        alb = float(albumin_g_dl)
        inr_f = float(inr)
    except (TypeError, ValueError) as e:
        raise ValueError("bilirubin_mg_dl, albumin_g_dl, and inr must be numbers") from e
    if bili < 0 or alb < 0 or inr_f <= 0:
        raise ValueError("bilirubin/albumin must be ≥0 and INR must be >0")

    pts = {
        "bilirubin": _bilirubin_points(bili),
        "albumin": _albumin_points(alb),
        "inr": _inr_points(inr_f),
        "ascites": _ascites_points(ascites),
        "encephalopathy": _encephalopathy_points(encephalopathy),
    }
    score = sum(pts.values())
    return {
        "score": score,
        "class": class_from_score(score),
        "component_points": pts,
    }


# Young infants: total bilirubin is physiologically raised after birth (Kemper AR et al., AAP
# hyperbilirubinemia guideline, Pediatrics 2022;150:e2022058859, PMID 35927462) and prothrombin
# time / INR stay longer than adult values, reaching near-adult values by about 6 months in
# term infants (Andrew M et al., Blood 1987;70:165-172, PMID 3593964). Adult Child-Pugh points
# would therefore inflate a healthy infant's class, so the calculator abstains under 26 weeks of
# age, CORRECTED for prematurity (PMA < 66 wk), because neither source covers preterm infants.
INFANT_LAB_SCORING_MIN_WEEKS = 26.0
INFANT_LAB_SCORING_MIN_PMA_WEEKS = ASSUMED_TERM_GA_WEEKS + INFANT_LAB_SCORING_MIN_WEEKS
INFANT_CHILD_PUGH_FLAG = (
    "Child-Pugh labs NOT scored: under 6 months (corrected for prematurity), physiological "
    "jaundice and coagulation values that are still maturing make adult Child-Pugh points "
    "unreliable."
)
INFANT_HI_GATE = (
    "Hepatic-impairment cases under 6 months (corrected for prematurity) need a "
    "clinician-entered Child-Pugh class (A/B/C): newborn bilirubin and INR are not scored "
    "with adult Child-Pugh points."
)


class LabScoringBlock(NamedTuple):
    flag: str           # shown on the result (child_pugh_calc_skipped)
    gate_message: str   # 400 when a hepatic-impairment case has no entered class


def _lab_scoring_block(case: dict) -> Optional[LabScoringBlock]:
    """Why Child-Pugh must not be scored from labs, else None.

    Blocks under 26 weeks postnatal or under 66 weeks PMA (26 weeks corrected age), and
    whenever the ages are missing, unusable or inconsistent: refuse rather than fail open.
    """
    ages = resolve_case_ages(case)
    if ages.problem:
        return LabScoringBlock(
            flag=(f"Child-Pugh labs NOT scored: the child's ages cannot be used "
                  f"({ages.problem}). Check the ages, or enter a Child-Pugh class."),
            gate_message=(f"Hepatic-impairment case with unusable ages ({ages.problem}): "
                          "correct the ages or enter a Child-Pugh class (A/B/C)."),
        )
    pna = ages.postnatal_age_weeks
    if (pna is not None and pna < INFANT_LAB_SCORING_MIN_WEEKS) or (
            ages.pma_weeks < INFANT_LAB_SCORING_MIN_PMA_WEEKS):
        return LabScoringBlock(INFANT_CHILD_PUGH_FLAG, INFANT_HI_GATE)
    return None


def resolve_child_pugh(case: dict) -> dict[str, Any]:
    """
    From a case dict, resolve Child-Pugh class.

    Priority:
      0. Infant under 6 months (corrected), or unusable ages: labs are NOT scored
         (child_pugh_calc_skipped says why)
      1. If all calc labs present → compute (source=calculated), may override blank class
      2. Else if child_pugh A/B/C entered → source=entered
      3. Else no class

    Mutates a *copy* is caller's job; this returns patch fields only.
    """
    out: dict[str, Any] = {}
    bili = case.get("bilirubin_mg_dl")
    alb = case.get("albumin_g_dl")
    inr = case.get("inr")
    has_labs = all(v is not None and v != "" for v in (bili, alb, inr))
    has_signs = _is_explicit_ascites(case.get("ascites")) and _is_explicit_encephalopathy(
        case.get("encephalopathy")
    )

    block = _lab_scoring_block(case) if has_labs else None
    if block:
        out["child_pugh_calc_skipped"] = block.flag
    elif has_labs and has_signs:
        try:
            r = compute_child_pugh(
                bili,
                alb,
                inr,
                ascites=case.get("ascites"),
                encephalopathy=case.get("encephalopathy"),
            )
            out["child_pugh"] = r["class"]
            out["child_pugh_score"] = r["score"]
            out["child_pugh_source"] = "calculated"
            out["child_pugh_components"] = r["component_points"]
            return out
        except (TypeError, ValueError):
            pass  # fall through to entered class

    cp = case.get("child_pugh")
    if cp:
        cp_u = str(cp).strip().upper()
        if cp_u in ("A", "B", "C"):
            out["child_pugh"] = cp_u
            out["child_pugh_source"] = "entered"
    return out


CALCULATOR_MODES = ("pediatric", "adult_hi")

CHILD_PUGH_ON_CHILD_FLAG = (
    "Child-Pugh is adult cirrhosis scoring; applying it at age < 18 is not a pediatric "
    "liver-function scale."
)

HI_GATE_INCOMPLETE = (
    "Hepatic-impairment cases require a Child-Pugh class (A/B/C) or complete "
    "calculate-from-labs values: bilirubin, albumin, INR, and explicit ascites and "
    "encephalopathy picks (including explicit none). There is no implicit none."
)


def resolve_calculator_mode(case: dict) -> str:
    """Facade from the case. Age does not switch pediatric vs adult_hi."""
    raw = case.get("calculator_mode")
    if raw is None or str(raw).strip() == "":
        return "pediatric"
    mode = str(raw).strip().lower()
    if mode not in CALCULATOR_MODES:
        raise ValueError(
            f"calculator_mode must be 'pediatric' or 'adult_hi', not {raw!r}. "
            "Age does not switch facades."
        )
    return mode


def hi_resolution_required(case: dict) -> bool:
    """Adult HI always; pediatric only when the hepatic box is on."""
    try:
        mode = resolve_calculator_mode(case)
    except ValueError:
        return True
    if mode == "adult_hi":
        return True
    return bool(case.get("hepatic_impairment"))


def _has_entered_class(case: dict) -> bool:
    return str(case.get("child_pugh") or "").strip().upper() in ("A", "B", "C")


def _has_complete_labs(case: dict) -> bool:
    bili = case.get("bilirubin_mg_dl")
    alb = case.get("albumin_g_dl")
    inr = case.get("inr")
    if any(v is None or v == "" for v in (bili, alb, inr)):
        return False
    try:
        if float(bili) < 0 or float(alb) < 0 or float(inr) <= 0:
            return False
    except (TypeError, ValueError):
        return False
    return _is_explicit_ascites(case.get("ascites")) and _is_explicit_encephalopathy(
        case.get("encephalopathy")
    )


def hi_gate_error(case: dict) -> Optional[str]:
    """Return a 400 message if this case cannot proceed, else None.

    Pediatric + hepatic off is the healthy-liver path (no class required).
    Adult HI and pediatric + hepatic on need class or complete labs.
    """
    try:
        resolve_calculator_mode(case)
    except ValueError as e:
        return str(e)
    if not hi_resolution_required(case):
        return None
    if _has_entered_class(case):
        return None
    block = _lab_scoring_block(case)
    if block:
        return block.gate_message
    if _has_complete_labs(case):
        return None
    return HI_GATE_INCOMPLETE


def allergy_tokens_overlap(allergies: Optional[list], drug: str) -> list[str]:
    """
    Lightweight token overlap between allergy strings and drug name.
    Not a clinical decision — surfaces candidates for the agent hard-stop path.
    """
    if not allergies or not drug:
        return []
    drug_l = drug.strip().lower()
    hits: list[str] = []
    for a in allergies:
        if not a:
            continue
        t = str(a).strip().lower()
        if not t:
            continue
        if t in drug_l or drug_l in t:
            hits.append(str(a).strip())
    return hits
