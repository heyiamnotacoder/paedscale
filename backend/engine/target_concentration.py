"""
PaedScale — target-concentration dosing (deterministic; no I/O, no LLM).

Label matching asks "what dose gives the child the adult's exposure?". Target-concentration
dosing asks "what dose puts THIS child's predicted concentrations inside a cited therapeutic
window?". It takes the engine's predicted pediatric clearance and volume and solves a
one-compartment intermittent-infusion regimen against a published target.

DECISION SUPPORT ONLY. The clearance and volume are population predictions, not this
child's measured values. Every regimen is a starting point to be confirmed by therapeutic
drug monitoring (TDM).

TARGETS holds pharmacodynamic windows (not PK), each with the source it was quoted from.
The module accepts no uncited window (cite-or-abstain). Where a regimen setting is not in
the source (the aim inside the window, the infusion time) it is listed as an assumption
and surfaced as a flag on every result.
"""

from __future__ import annotations

import copy
import math
import re
from urllib.parse import unquote
from typing import Optional

from engine.pk_engine import TERM_GA_WEEKS, compute_pediatric_dose
from engine.uncertainty import dose_uncertainty_interval

_VANCO_SOURCE = (
    "Rybak MJ et al., Am J Health Syst Pharm 2020;77:835-864. PMID 32191793. "
    "Recommendations 17 and 25: an AUC target of 400 mg·h/L (but potentially up to "
    "600 mg·h/L assuming an MIC of ≤1 mg/L); doses every 6–8 h from 3 months of age "
    "and every 8–48 h in neonates and infants up to 3 months."
)
_VANCO_COMMON = {
    "drug": "vancomycin",
    "metric": "auc24",
    "units": "mg·h/L",
    "low": 400.0,
    "high": 600.0,
    "aim": 500.0,
    "aim_note": "The guideline names 400 as the target and 600 as the upper limit.",
    "infusion_h": 1.0,
    "source": _VANCO_SOURCE,
    "assumptions": (
        "MIC assumed 1 mg/L (broth microdilution), so AUC24/MIC equals AUC24 (Rybak 2020).",
        "1-hour infusion assumed (not taken from the cited source).",
    ),
    "interval_assumption": (
        "Interval: the longest allowed one that keeps the peak-to-trough swing within two-fold "
        "(a PaedScale choice); an interval outside the cited range for the age band is flagged."
    ),
}
_GENTA_ASSUMPTION_PEAK = (
    "Peak modelled at the END of a 30-minute infusion (infusion time not taken from the "
    "cited source); a peak drawn later will measure lower."
)

TARGETS = {
    "vancomycin_auc24": {
        **_VANCO_COMMON,
        "age_group": "over_3mo",
        "population": "children from 3 months of age",
        "intervals_h": (6.0, 8.0, 12.0, 24.0),
        "cited_intervals_h": (6.0, 8.0),
    },
    "vancomycin_auc24_infant": {
        **_VANCO_COMMON,
        "age_group": "infant_le_3mo",
        "population": "neonates and infants up to 3 months",
        "intervals_h": (8.0, 12.0, 24.0, 36.0, 48.0),
        "cited_intervals_h": (8.0, 48.0),
    },
    "gentamicin_neonate": {
        "drug": "gentamicin",
        "metric": "peak",
        "units": "mg/L",
        "low": 8.0,
        "high": 12.0,
        "aim": 10.0,
        "aim_note": "",
        "trough_max": 1.0,
        "age_group": "neonate",
        "population": "neonates",
        "infusion_h": 0.5,
        "intervals_h": (24.0, 36.0, 48.0),
        "cited_intervals_h": (24.0, 48.0),
        "source": (
            "Hollander EM et al., Antibiotics (Basel) 2023;12:810. PMID 37237713. "
            "Target trough ≤1 mg/L and peak 8–12 mg/L for neonates (single-centre targets). "
            "Intervals 24–48 h: Touw DJ et al., Clin Pharmacokinet 2009;48:71-88. PMID 19271781."
        ),
        "assumptions": (_GENTA_ASSUMPTION_PEAK,),
        "interval_assumption": (
            "Interval: the shortest of 24/36/48 h that lets the aimed peak fall to the trough "
            "limit (Sawchuk & Zaske 1976)."
        ),
    },
    "gentamicin_child": {
        "drug": "gentamicin",
        "metric": "peak",
        "units": "mg/L",
        "low": 15.0,
        "high": 20.0,
        "aim": 17.5,
        "aim_note": "",
        "trough_max": 0.5,
        "age_group": "child",
        "population": "children beyond the neonatal period",
        "infusion_h": 0.5,
        "intervals_h": (24.0, 36.0, 48.0),
        "cited_intervals_h": None,
        "source": (
            "Hollander EM et al., Antibiotics (Basel) 2023;12:810. PMID 37237713. "
            "Target trough ≤0.5 mg/L and peak 15–20 mg/L for children (single-centre targets)."
        ),
        "assumptions": (_GENTA_ASSUMPTION_PEAK,),
        "interval_assumption": (
            "24-hour (extended-interval) dosing assumed for children, lengthened only when the "
            "trough limit requires it (interval not taken from the cited source)."
        ),
    },
}

LABEL = (
    "DECISION SUPPORT ONLY — a model-predicted STARTING regimen, not a prescription. "
    "Clearance and volume are population predictions (allometry × maturation), not this "
    "child's measured values: confirm with TDM (levels after the first dose or at steady "
    "state) and adjust."
)
METHOD = (
    "One-compartment intermittent IV infusion at steady state, solved for the cited target "
    "from the engine's predicted pediatric CL and V (Sawchuk RJ, Zaske DE. J Pharmacokinet "
    "Biopharm 1976;4:183-195. PMID 950590)."
)
ADULT_SCALED_VOLUME_WARNING = (
    "Peak target solved on a volume scaled linearly from the ADULT Vd. Aminoglycoside volume "
    "per kg is larger in neonates, more so in preterm or septic infants (Touw DJ et al., "
    "Clin Pharmacokinet 2009;48:71-88, PMID 19271781), so this peak-targeted dose is likely "
    "too LOW. Anchor to the guideline starting dose and measure a peak after the first dose."
)

NEONATAL_PERIOD_DAYS = 28.0
# A preterm infant past 28 days of life keeps the neonatal window until term + 4 weeks:
# the pediatric window's higher peak was set in older children, not in immature infants.
NEONATAL_WINDOW_UNTIL_PMA_WEEKS = 44.0   # term + 28 days
YOUNG_INFANT_DAYS = 91.0                 # "up to 3 months" (Rybak 2020 rec 25): 13 weeks
YOUNG_INFANT_UNTIL_PMA_WEEKS = 53.0      # term + 13 weeks, used only when postnatal age is unknown
_AGE_INPUTS = ("age_years", "pma_weeks", "gestational_age_weeks", "postnatal_age_weeks")
# Sanity guards on caller inputs (not clinical limits): the longest cited interval is 48 h, and
# pediatric vancomycin / aminoglycoside volumes sit well inside 0.1–1.5 L/kg.
MAX_INTERVAL_H = 72.0
VD_L_PER_KG_RANGE = (0.1, 1.5)
# Two ages agree within 2 weeks (the same slack _postnatal_days allows; a PaedScale choice).
_AGE_AGREEMENT_WEEKS = 2.0
# A PMID label may head a list ("PMIDs: 1, 2, and 3"); a list item must end at punctuation, a
# conjunction or the end, so "PMID 1 and 20000 doses" reads one PMID. A DOI runs to whitespace,
# a comma or a semicolon, except the ";2-" inside a Wiley SICI DOI.
_PMID_ITEM_END = r"(?=\s*(?:[,;.)\]]|&|and\b|$))"
_PMID_LIST = (r"\b(?:PMIDs?|PubMed)\s*[:#-]?\s*(\d{5,9}\b(?:\s*(?:,\s*(?:and|&)?|;|&|and)\s*"
              r"\d{5,9}\b" + _PMID_ITEM_END + r")*)")
_PUBMED_URL = r"(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/(\d{5,9})\b"
DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/(?:[^\s,;\"'?#]|;(?=\d-))+)")
_PMCID = r"\b(PMC\d{6,8})\b"
_CITATION = re.compile("|".join((_PMID_LIST, _PUBMED_URL, DOI_PATTERN.pattern, _PMCID)),
                       re.IGNORECASE)
# Floating-point slack when checking a level against a window edge.
_EDGE = 1e-9


def _trim_doi(doi: str) -> str:
    """Drop sentence punctuation after a DOI, keeping its own balanced brackets (SICI DOIs)."""
    pairs = {")": "(", "]": "[", ">": "<"}
    while doi and doi[-1] in ".;:)]>/":
        if doi[-1] in pairs and doi.count(pairs[doi[-1]]) >= doi.count(doi[-1]):
            break
        doi = doi[:-1]
    return doi


def citation_ids(text: Optional[str]) -> set[str]:
    """The PMIDs, PMCIDs and DOIs a citation names, normalised ("pmid:950590", "doi:10.x/y").

    Only the form is checked here; whether the source exists is for the caller to verify.
    """
    ids: set[str] = set()
    for pmids, url_pmid, doi, pmcid in _CITATION.findall(unquote(text or "")):
        if pmcid:
            ids.add(f"pmcid:{pmcid.lower()}")
        elif pmids or url_pmid:
            ids.update(f"pmid:{p}" for p in re.findall(r"\d+", pmids or url_pmid))
        elif _trim_doi(doi):
            ids.add(f"doi:{_trim_doi(doi).lower()}")
    return ids


def add_alert(result: dict, text: str, *, first: bool = False) -> None:
    """Add a safety flag to a result: it goes in `warnings` and in `alerts`, the subset the
    UI shows prominently. A flag already in a list is not added twice."""
    for key in ("warnings", "alerts"):
        if text in result[key]:
            continue
        if first:
            result[key].insert(0, text)
        else:
            result[key].append(text)


# ---------------------------------------------------------------------------
# One-compartment intermittent infusion at steady state
# ---------------------------------------------------------------------------
def steady_state_exposure(dose_mg: float, tau: float, t_inf: float, cl: float, vd: float) -> dict:
    """Steady-state AUC24, end-of-infusion peak and pre-dose trough for one regimen."""
    k = cl / vd
    peak = (dose_mg / t_inf) / cl * (1 - math.exp(-k * t_inf)) / (1 - math.exp(-k * tau))
    return {
        "auc24_mg_h_l": dose_mg * 24.0 / tau / cl,
        "peak_mg_l": peak,
        "trough_mg_l": peak * math.exp(-k * (tau - t_inf)),
    }


_AIM_METRIC = {"auc24": "auc24_mg_h_l", "peak": "peak_mg_l"}
_AIM_LABEL = {"auc24": "AUC", "peak": "peak"}


def _in_window(x: float, low: float, high: float) -> bool:
    return low * (1 - _EDGE) <= x <= high * (1 + _EDGE)


def _trough_ok(target: dict, exposure: dict) -> bool:
    cap = target.get("trough_max")
    return cap is None or exposure["trough_mg_l"] <= cap * (1 + _EDGE)


def failed_levels(target: dict, exposure: dict) -> list[str]:
    """The predicted levels that miss the target, as readable text (empty when met)."""
    failed = []
    aimed = exposure[_AIM_METRIC[target["metric"]]]
    if not _in_window(aimed, target["low"], target["high"]):
        failed.append(f"{_AIM_LABEL[target['metric']]} {aimed:.1f} {target['units']} "
                      f"(window {target['low']:g}–{target['high']:g})")
    if not _trough_ok(target, exposure):
        failed.append(f"trough {exposure['trough_mg_l']:.2f} mg/L (limit {target['trough_max']:g})")
    return failed


def target_attained(target: dict, exposure: dict) -> bool:
    return not failed_levels(target, exposure)


def _choose_interval(target: dict, k: float, t_inf: float, aim: float) -> float:
    """Pick the dosing interval from the target's allowed intervals.

    Peak + trough target: the shortest interval long enough for the aimed peak to fall to
    the trough limit, τ = T_inf + ln(peak/trough_max)/k (Sawchuk & Zaske 1976).
    AUC target: the longest interval whose peak-to-trough swing, 2^((τ − T_inf)/t½), stays
    within two-fold (τ ≤ T_inf + t½); the shortest allowed interval when none does.
    """
    allowed = sorted(target["intervals_h"])
    if target.get("trough_max") is None:
        fits = [tau for tau in allowed if tau <= t_inf + math.log(2) / k]
        return fits[-1] if fits else allowed[0]
    needed = _interval_for_trough(target, k, t_inf, aim)
    return next((tau for tau in allowed if tau >= needed), allowed[-1])


def _interval_for_trough(target: dict, k: float, t_inf: float, aim: float) -> float:
    return t_inf + math.log(aim / target["trough_max"]) / k


def check_regimen_inputs(target: dict, *, interval_h: Optional[float], aim: Optional[float]) -> float:
    """Validate a caller's interval and aim against the target; return the aim to use."""
    aim = target["aim"] if aim is None else float(aim)
    if not (target["low"] <= aim <= target["high"]):
        raise ValueError(f"Aim {aim} lies outside the cited window {target['low']}–{target['high']}.")
    if interval_h is not None and not (
            math.isfinite(interval_h) and target["infusion_h"] < interval_h <= MAX_INTERVAL_H):
        raise ValueError(f"Interval {interval_h} h must be longer than the {target['infusion_h']} h "
                         f"infusion and at most {MAX_INTERVAL_H:g} h.")
    return aim


def solve_regimen(*, cl_l_h: float, vd_l: float, weight_kg: float, target: dict,
                  interval_h: Optional[float] = None, aim: Optional[float] = None) -> dict:
    """Solve a one-compartment intermittent-infusion regimen that meets `target`.

    AUC24 target: daily dose = AUC24 × CL. Peak target: the dose that gives the aimed
    end-of-infusion peak at steady state (Sawchuk & Zaske 1976). `interval_h` None picks
    one (see _choose_interval); `aim` None uses the target's aim, and must lie in the window.
    """
    if not all(math.isfinite(x) and x > 0 for x in (cl_l_h, vd_l, weight_kg)):
        raise ValueError(f"Clearance, volume and weight must be positive "
                         f"(CL={cl_l_h}, V={vd_l}, WT={weight_kg}).")
    aim = check_regimen_inputs(target, interval_h=interval_h, aim=aim)
    k = cl_l_h / vd_l
    t_inf = target["infusion_h"]
    warnings: list[str] = []
    tau = _choose_interval(target, k, t_inf, aim) if interval_h is None else float(interval_h)
    # Exposure is linear in dose: scale a unit dose to hit the aim.
    dose = aim / steady_state_exposure(1.0, tau, t_inf, cl_l_h, vd_l)[_AIM_METRIC[target["metric"]]]
    exposure = steady_state_exposure(dose, tau, t_inf, cl_l_h, vd_l)
    cited = target.get("cited_intervals_h")
    if cited and not (cited[0] <= tau <= cited[1]):
        warnings.append(
            f"Interval q{tau:g}h is outside the cited q{cited[0]:g}–{cited[1]:g}h range for "
            f"{target['population']} (normal renal function); it follows from the predicted "
            "clearance. Check it against the guideline and measured levels."
        )
    if not _trough_ok(target, exposure):
        warnings.append(
            f"Predicted trough {exposure['trough_mg_l']:.2f} mg/L at q{tau:g}h exceeds the "
            f"{target['trough_max']:g} mg/L limit; the trough rule needs about "
            f"{_interval_for_trough(target, k, t_inf, aim):.0f} h. Clearance this low needs TDM "
            "before the second dose."
        )
    swing = (exposure["peak_mg_l"] / exposure["trough_mg_l"] if exposure["trough_mg_l"] > 0
             else math.inf)
    if target.get("trough_max") is None and swing > 2.0 * (1 + _EDGE):
        warnings.append(
            f"Peak-to-trough swing is {swing:.2f}-fold at q{tau:g}h (peak "
            f"{exposure['peak_mg_l']:.1f}, trough {exposure['trough_mg_l']:.1f} mg/L), more than "
            "two-fold: the AUC is met but levels swing widely; consider continuous infusion and "
            "check levels."
        )
    daily = dose * 24.0 / tau
    return {
        "aim": aim,
        "regimen": {
            "dose_mg": dose,
            "dose_mg_per_kg": dose / weight_kg,
            "interval_h": tau,
            "infusion_h": t_inf,
            "daily_dose_mg": daily,
            "daily_dose_mg_per_kg": daily / weight_kg,
        },
        "predicted_exposure": exposure,
        "target_attained": target_attained(target, exposure),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Engine-composed regimen
# ---------------------------------------------------------------------------
def _postnatal_days(case: dict) -> Optional[float]:
    ga, pma = case.get("gestational_age_weeks"), case.get("pma_weeks")
    if ga is not None and pma is not None and pma < ga:
        raise ValueError(f"Conflicting ages: pma_weeks={pma} is below gestational_age_weeks={ga}.")
    weeks = case.get("postnatal_age_weeks")
    years = case.get("age_years")
    if weeks is not None and years is not None:
        # age_years is often whole years (the API sends 0 for the first year of life): the
        # two agree when the weeks fall in that year of life, or within 2 weeks / 10%.
        w, y = float(weeks), float(years)
        same_year = math.floor(y) <= w / 52.0 < math.floor(y) + 1
        if not same_year and abs(w - y * 52.0) > max(_AGE_AGREEMENT_WEEKS, 0.1 * w):
            raise ValueError(f"Conflicting ages: postnatal_age_weeks={weeks} but age_years={years}.")
    if weeks is not None:
        return float(weeks) * 7.0
    if years:
        return float(years) * 365.25
    # age_years=0 may be an age rounded down to whole years, so it gives no days here (the
    # engine reads it as a term newborn when no PMA is given); PMA minus GA still does.
    if ga is not None and pma is not None:
        return (float(pma) - float(ga)) * 7.0
    return None


def _age_band(days: Optional[float], pma_weeks: float, *, max_days: float, max_pma: float,
              names: tuple[str, str], keep_young_by_pma: bool) -> tuple[str, str]:
    """(band, note). Within `max_days` of life → young band. With no postnatal age, PMA ≤
    `max_pma` decides. Past `max_days`, PMA keeps the young band only if `keep_young_by_pma`;
    the note says whenever PMA decided it."""
    young, old = names
    if days is not None and days <= max_days:
        return young, ""
    if days is not None and not keep_young_by_pma:
        return old, ""
    band = young if pma_weeks <= max_pma else old
    if days is None:
        return band, (f"Postnatal age not given: the {band.replace('_', ' ')} band was chosen from "
                      f"PMA {pma_weeks:.0f} weeks (cut-off {max_pma:.0f} weeks, a PaedScale choice).")
    if band == young:
        return band, (f"Past {max_days:.0f} days of life but PMA {pma_weeks:.0f} weeks: the "
                      f"{young.replace('_', ' ')} band is kept until {max_pma:.0f} weeks PMA "
                      "(a PaedScale choice; the source defines its groups by age).")
    return band, ""


def patient_bands(case: dict, pma_weeks: float) -> dict[str, tuple[str, str]]:
    """Each age axis a target can use → (band, note). Gentamicin windows use neonate/child;
    vancomycin interval ranges use infant (≤3 months) / older."""
    days = _postnatal_days(case)
    return {
        "neonatal": _age_band(days, pma_weeks, max_days=NEONATAL_PERIOD_DAYS,
                              max_pma=NEONATAL_WINDOW_UNTIL_PMA_WEEKS, names=("neonate", "child"),
                              keep_young_by_pma=True),
        "infancy": _age_band(days, pma_weeks, max_days=YOUNG_INFANT_DAYS,
                             max_pma=YOUNG_INFANT_UNTIL_PMA_WEEKS,
                             names=("infant_le_3mo", "over_3mo"), keep_young_by_pma=False),
    }


def target_applies(target: dict, drug: str, bands: dict) -> bool:
    return target["drug"] == drug and target["age_group"] in {b for b, _ in bands.values()}


def _age_note(target: dict, bands: dict) -> str:
    return next((note for band, note in bands.values() if band == target["age_group"]), "")


def _aim_assumption(target: dict, aim: Optional[float]) -> str:
    if aim is None or aim == target["aim"]:
        return (f"Aimed at the window centre ({_AIM_LABEL[target['metric']]} {target['aim']:g} "
                f"{target['units']}), a PaedScale choice that leaves room for uncertainty on "
                f"both sides. {target['aim_note']}").strip()
    return (f"Aim {aim:g} {target['units']} chosen by the caller inside the cited window "
            f"{target['low']:g}–{target['high']:g} {target['units']}.")


def _result(*, available: bool, blocked: bool = False, reason: str = "", target_id=None,
            target=None, warnings=None, alerts=None, assumptions=None, **fields) -> dict:
    """One result shape for every outcome, so callers never branch on missing keys.

    `alerts` is the subset of `warnings` that must be shown prominently (safety flags).
    """
    out = {
        "available": available,
        "blocked": blocked,
        "block_reason": reason if blocked else "",
        "reason": "" if blocked else reason,
        "label": LABEL,
        "method": METHOD,
        "target_id": target_id,
        "target": copy.deepcopy(target),
        "assumptions": list(assumptions if assumptions is not None else
                            (target["assumptions"] if target else [])),
        "predicted_pk": None,
        "aim": None,
        "regimen": None,
        "predicted_exposure": None,
        "target_attained": None,
        "exposure_band": None,
        "warnings": list(warnings or []),
        "alerts": list(alerts or []),
    }
    out.update(fields)
    if blocked:
        add_alert(out, reason)
    return out


def _exposure_band(case: dict, regimen: dict, vd: float, n_draws: int) -> Optional[dict]:
    """90% band of exposure AT the chosen regimen over the maturation-parameter uncertainty.

    AUC24, peak and trough all fall as clearance rises (volume held fixed), so the 5th
    percentile of exposure sits at the 95th percentile of clearance and vice versa.
    """
    pu = dose_uncertainty_interval(n_draws=n_draws, **case)
    if pu is None or not pu.get("cl_child_l_h"):
        return None
    q = pu["cl_child_l_h"]
    at = {p: steady_state_exposure(regimen["dose_mg"], regimen["interval_h"],
                                   regimen["infusion_h"], q[p], vd)
          for p in ("p05", "p50", "p95")}
    band = {m: {"p05": at["p95"][m], "p50": at["p50"][m], "p95": at["p05"][m]} for m in at["p50"]}
    return {
        "kind": "parameter-uncertainty band of exposure at this regimen (maturation TM50/Hill only)",
        "level": 0.90,
        "method": pu["method"],
        **band,
    }


def target_concentration_regimen(case: dict, target_id: Optional[str] = None, *,
                                 vd_l_per_kg: Optional[float] = None,
                                 vd_source: Optional[str] = None,
                                 interval_h: Optional[float] = None,
                                 aim: Optional[float] = None,
                                 n_draws: int = 1000) -> dict:
    """Target-concentration starting regimen for a compute_pediatric_dose `case`.

    `target_id` None selects the cited target for the drug and age group; a drug without
    one abstains. An explicit target for another drug or age group raises ValueError, as
    do an oral route and a pediatric volume (`vd_l_per_kg`) without its `vd_source`.
    """
    weight = case.get("weight_kg")
    if not (isinstance(weight, (int, float)) and math.isfinite(weight) and weight > 0):
        raise ValueError(f"weight_kg must be a positive number (got {weight}).")
    for key in _AGE_INPUTS:
        v = case.get(key)
        if v is not None and not (isinstance(v, (int, float)) and math.isfinite(v) and v >= 0):
            raise ValueError(f"{key} must be a non-negative number (got {v}).")
    if (case.get("route") or "iv").lower() != "iv":
        raise ValueError("Target-concentration regimens are solved for IV infusion only.")
    if vd_l_per_kg is not None:
        lo, hi = VD_L_PER_KG_RANGE
        if (isinstance(vd_l_per_kg, bool) or not isinstance(vd_l_per_kg, (int, float))
                or not lo <= vd_l_per_kg <= hi):
            raise ValueError(f"vd_l_per_kg {vd_l_per_kg} is outside the plausible {lo}–{hi} L/kg.")
        if not citation_ids(vd_source):
            raise ValueError("vd_l_per_kg needs a vd_source with a PMID, PMCID or DOI: an uncited "
                             "volume cannot drive the dose.")
    drug = (case.get("drug") or "").strip().lower()
    pk = compute_pediatric_dose(**case)
    bands = patient_bands(case, pk.pma_weeks)
    if target_id is not None:
        target = TARGETS.get(target_id)
        if target is None or not target_applies(target, drug, bands):
            raise ValueError(
                f"Target '{target_id}' does not apply to {drug or 'this drug'} "
                f"({', '.join(sorted(b for b, _ in bands.values()))}); "
                f"known targets: {sorted(TARGETS)}."
            )
    else:
        target_id = next((k for k, t in TARGETS.items() if target_applies(t, drug, bands)), None)
        if target_id is None:
            return _result(available=False, reason=(
                f"No cited target-concentration window for {drug or 'this drug'}; "
                "use the label-matched engine dose."))
        target = TARGETS[target_id]
    check_regimen_inputs(target, interval_h=interval_h, aim=aim)
    interval_note = (f"Interval q{interval_h:g}h set by the caller." if interval_h is not None
                     else target["interval_assumption"])
    assumptions = [_aim_assumption(target, aim), *target["assumptions"], interval_note]
    ids = dict(target_id=target_id, target=target, assumptions=assumptions)
    if pk.blocked:
        return _result(available=False, blocked=True, reason=pk.block_reason, **ids,
                       warnings=pk.warnings)
    if not pk.cl_child_l_h > 0:
        return _result(available=False, blocked=True, **ids, warnings=pk.warnings, reason=(
            "SAFETY STOP — predicted clearance is zero or negative; no regimen can reach a steady state. "
            "Dose by measured levels only."))

    flags = {"warnings": [], "alerts": []}
    warnings = flags["warnings"]
    effective = case.get("effective_dose_mg_per_kg_per_day")
    engine_dose = pk.recommended_dose_mg_per_kg_per_day
    engine_below = effective is not None and engine_dose is not None and engine_dose < effective
    # The engine words its own below-effective flag about its label-matched dose; on this card
    # it is restated so it cannot be read as being about the regimen.
    warnings += [w for w in pk.warnings
                 if not (engine_below and w.startswith("CALCULATED DOSE"))]
    if engine_below:
        add_alert(flags, f"The engine's label-matched dose (not this regimen) is "
                         f"{engine_dose:.2f} mg/kg/day, BELOW the minimum effective dose "
                         f"({effective} mg/kg/day): check the adult reference and clearance.")
    weeks = case.get("postnatal_age_weeks")
    if weeks is not None and abs(pk.pma_weeks - (TERM_GA_WEEKS + weeks)) > _AGE_AGREEMENT_WEEKS and \
            case.get("pma_weeks") is None and case.get("gestational_age_weeks") is None:
        add_alert(flags, f"Clearance was computed at PMA {pk.pma_weeks:g} weeks: the engine "
                         "uses postnatal_age_weeks only together with gestational_age_weeks, so "
                         f"the {case['postnatal_age_weeks']:g} weeks given were not used. Give "
                         "gestational_age_weeks (or pma_weeks) and recompute.")

    age_note = _age_note(target, bands)
    if age_note:
        warnings.append(age_note)
    warnings += [f"Assumption: {a}" for a in assumptions]
    if vd_l_per_kg is not None:
        vd, vd_basis = vd_l_per_kg * weight, f"pediatric {vd_l_per_kg} L/kg ({vd_source.strip()})"
        add_alert(flags, f"Pediatric Vd {vd_l_per_kg} L/kg was supplied by the caller from "
                         f"'{vd_source.strip()}': verify the citation before relying on the dose.")
    else:
        vd, vd_basis = pk.vd_child_l, "adult Vd scaled linearly by weight (engine)"
        if target["metric"] == "peak":
            add_alert(flags, ADULT_SCALED_VOLUME_WARNING)

    solved = solve_regimen(cl_l_h=pk.cl_child_l_h, vd_l=vd, weight_kg=weight, target=target,
                           interval_h=interval_h, aim=aim)
    warnings += solved.pop("warnings")
    reg = solved["regimen"]
    toxic = case.get("toxic_dose_mg_per_kg_per_day")
    if toxic is not None and reg["daily_dose_mg_per_kg"] > toxic:
        reason = (
            f"SAFETY STOP — target regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day EXCEEDS "
            f"the TOXIC threshold {toxic} mg/kg/day; not prescribable."
        )
        return _result(available=False, blocked=True, reason=reason, **ids, **flags)
    if effective is not None and reg["daily_dose_mg_per_kg"] < effective:
        add_alert(flags, (
            f"Target regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day is BELOW the minimum "
            f"effective dose ({effective} mg/kg/day) — check the clearance prediction."))
    adult = case.get("adult_dose_mg_per_day")
    if adult is not None and reg["daily_dose_mg"] > adult:
        add_alert(flags, (
            f"Target regimen daily dose {reg['daily_dose_mg']:.0f} mg exceeds the adult "
            f"reference daily dose ({adult:.0f} mg) — check before ordering."))
    if not solved["target_attained"]:
        failed = failed_levels(target, solved["predicted_exposure"])
        add_alert(flags, f"TARGET NOT MET — predicted {'; '.join(failed)} at this regimen; "
                         "dose by measured levels (TDM) from the first dose.", first=True)
    return _result(
        available=True, **ids, **flags,
        predicted_pk={
            "cl_l_h": pk.cl_child_l_h,
            "vd_l": vd,
            "half_life_h": math.log(2) * vd / pk.cl_child_l_h,
            "pma_weeks": pk.pma_weeks,
            "cl_basis": "engine: allometry × maturation × organ function",
            "vd_basis": vd_basis,
        },
        exposure_band=_exposure_band(case, reg, vd, n_draws),
        **solved,
    )
