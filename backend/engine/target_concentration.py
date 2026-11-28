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
from typing import Optional

from engine.pk_engine import compute_pediatric_dose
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
        "assumptions": (
            _GENTA_ASSUMPTION_PEAK,
            "24-hour (extended-interval) dosing assumed for children, lengthened only when the "
            "trough limit requires it (interval not taken from the cited source).",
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
    "too LOW. Prefer a cited pediatric Vd (vd_l_per_kg), anchor to the guideline starting "
    "dose, and measure a peak after the first dose."
)

NEONATAL_PERIOD_DAYS = 28.0
# A preterm infant past 28 days of life keeps the neonatal window until term + 4 weeks:
# the pediatric window's higher peak was set in older children, not in immature infants.
NEONATAL_WINDOW_UNTIL_PMA_WEEKS = 44.0
YOUNG_INFANT_DAYS = 91.3            # "up to 3 months" (Rybak 2020 rec 25)
YOUNG_INFANT_UNTIL_PMA_WEEKS = 53.0  # term + 13 weeks, used only when postnatal age is unknown


# ---------------------------------------------------------------------------
# One-compartment intermittent infusion at steady state
# ---------------------------------------------------------------------------
def _exposure(dose_mg: float, tau: float, t_inf: float, cl: float, vd: float) -> dict:
    """Steady-state AUC24, end-of-infusion peak and pre-dose trough for one regimen."""
    k = cl / vd
    peak = (dose_mg / t_inf) / cl * (1 - math.exp(-k * t_inf)) / (1 - math.exp(-k * tau))
    return {
        "auc24_mg_h_l": dose_mg * 24.0 / tau / cl,
        "peak_mg_l": peak,
        "trough_mg_l": peak * math.exp(-k * (tau - t_inf)),
    }


_AIM_METRIC = {"auc24": "auc24_mg_h_l", "peak": "peak_mg_l"}


def _attained(target: dict, exposure: dict) -> bool:
    ok = target["low"] <= exposure[_AIM_METRIC[target["metric"]]] <= target["high"]
    if target.get("trough_max") is not None:
        ok = ok and exposure["trough_mg_l"] <= target["trough_max"]
    return ok


def _choose_interval(target: dict, k: float, t_inf: float, aim: float) -> tuple[float, list[str]]:
    """Pick the dosing interval from the target's allowed intervals.

    Peak + trough target: the shortest interval long enough for the aimed peak to fall to
    the trough limit, τ = T_inf + ln(peak/trough_max)/k (Sawchuk & Zaske 1976).
    AUC target: the longest interval whose peak-to-trough swing, 2^((τ − T_inf)/t½), stays
    within two-fold (τ ≤ T_inf + t½); the shortest allowed interval when none does.
    """
    allowed = sorted(target["intervals_h"])
    if target.get("trough_max") is None:
        fits = [tau for tau in allowed if tau <= t_inf + math.log(2) / k]
        return (fits[-1] if fits else allowed[0]), []
    needed = t_inf + math.log(aim / target["trough_max"]) / k
    for tau in allowed:
        if tau >= needed:
            return tau, []
    longest = allowed[-1]
    return longest, [
        f"The trough limit needs an interval of about {needed:.0f} h, longer than the longest "
        f"allowed interval ({longest:.0f} h): q{longest:.0f}h is used and the trough target is "
        "NOT met. Clearance this low needs TDM before the second dose."
    ]


def solve_regimen(*, cl_l_h: float, vd_l: float, weight_kg: float, target: dict,
                  interval_h: Optional[float] = None, aim: Optional[float] = None) -> dict:
    """Solve a one-compartment intermittent-infusion regimen that meets `target`.

    AUC24 target: daily dose = AUC24 × CL. Peak target: the dose that gives the aimed
    end-of-infusion peak at steady state (Sawchuk & Zaske 1976). `interval_h` None picks
    one (see _choose_interval); `aim` None uses the target's aim, and must lie in the window.
    """
    if not (cl_l_h > 0 and vd_l > 0):
        raise ValueError(f"Clearance and volume must be positive (CL={cl_l_h}, V={vd_l}).")
    aim = target["aim"] if aim is None else float(aim)
    if not (target["low"] <= aim <= target["high"]):
        raise ValueError(f"Aim {aim} lies outside the cited window {target['low']}–{target['high']}.")
    k = cl_l_h / vd_l
    t_inf = target["infusion_h"]
    warnings: list[str] = []
    tau = interval_h
    if tau is None:
        tau, warnings = _choose_interval(target, k, t_inf, aim)
    elif tau <= t_inf:
        raise ValueError(f"Interval {tau} h must be longer than the {t_inf} h infusion.")
    # Exposure is linear in dose: scale a unit dose to hit the aim.
    dose = aim / _exposure(1.0, tau, t_inf, cl_l_h, vd_l)[_AIM_METRIC[target["metric"]]]
    exposure = _exposure(dose, tau, t_inf, cl_l_h, vd_l)
    cited = target.get("cited_intervals_h")
    if cited and not (cited[0] <= tau <= cited[1]):
        warnings.append(
            f"Interval q{tau:g}h is outside the cited q{cited[0]:g}–{cited[1]:g}h range for "
            f"{target['population']} (normal renal function); it follows from the predicted "
            "clearance. Check it against the guideline and measured levels."
        )
    swing = exposure["peak_mg_l"] / exposure["trough_mg_l"]
    if target.get("trough_max") is None and swing > 2.0 + 1e-9:
        warnings.append(
            f"Peak-to-trough swing is {swing:.1f}-fold at q{tau:g}h (peak "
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
        "target_attained": _attained(target, exposure),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Engine-composed regimen
# ---------------------------------------------------------------------------
def _patient_groups(case: dict, pma_weeks: float) -> tuple[set[str], str]:
    """Age groups the patient belongs to, and a note when PMA, not age, decided one.

    Neonate vs child (gentamicin): within 28 days of life → neonate; past it, a preterm
    infant below 44 weeks PMA keeps the neonatal window. Young infant vs older (vancomycin
    intervals): up to 3 months of age.
    """
    if case.get("postnatal_age_weeks") is not None:
        days = float(case["postnatal_age_weeks"]) * 7.0
    elif case.get("age_years") is not None:
        days = float(case["age_years"]) * 365.25
    else:
        days = None
    note = ""
    if days is not None and days <= NEONATAL_PERIOD_DAYS:
        group = "neonate"
    elif pma_weeks < NEONATAL_WINDOW_UNTIL_PMA_WEEKS:
        group = "neonate"
        note = (
            f"Past 28 days of life but PMA {pma_weeks:.0f} weeks: the NEONATAL window is kept "
            if days is not None else
            f"Postnatal age not given: the NEONATAL window was chosen from PMA {pma_weeks:.0f} weeks, "
        ) + (f"until {NEONATAL_WINDOW_UNTIL_PMA_WEEKS:.0f} weeks PMA (a PaedScale choice; the "
             "source defines its groups by age).")
    else:
        group = "child"
        if days is None:
            note = (f"Postnatal age not given: the CHILD window was chosen from PMA "
                    f"{pma_weeks:.0f} weeks (≥{NEONATAL_WINDOW_UNTIL_PMA_WEEKS:.0f}).")
    young = (days <= YOUNG_INFANT_DAYS) if days is not None else (pma_weeks < YOUNG_INFANT_UNTIL_PMA_WEEKS)
    return {group, "infant_le_3mo" if young else "over_3mo"}, note


def _applies(target: dict, drug: str, groups: set[str]) -> bool:
    return target["drug"] == drug and target["age_group"] in groups


def _aim_assumption(target: dict, aim: Optional[float]) -> str:
    if aim is None or aim == target["aim"]:
        return (f"Aimed at the window centre ({_AIM_LABEL[target['metric']]} {target['aim']:g} "
                f"{target['units']}), a PaedScale choice that leaves room for uncertainty on "
                f"both sides. {target['aim_note']}").strip()
    return (f"Aim {aim:g} {target['units']} chosen by the caller inside the cited window "
            f"{target['low']:g}–{target['high']:g} {target['units']}.")


_AIM_LABEL = {"auc24": "AUC", "peak": "peak"}


def _result(*, available: bool, blocked: bool = False, reason: str = "", target_id=None,
            target=None, warnings=None, assumptions=None, **fields) -> dict:
    """One result shape for every outcome, so callers never branch on missing keys."""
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
    }
    out.update(fields)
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
    at = {p: _exposure(regimen["dose_mg"], regimen["interval_h"], regimen["infusion_h"], q[p], vd)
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
    if (case.get("route") or "iv").lower() != "iv":
        raise ValueError("Target-concentration regimens are solved for IV infusion only.")
    if vd_l_per_kg is not None and not (vd_l_per_kg > 0 and (vd_source or "").strip()):
        raise ValueError("vd_l_per_kg must be positive and come with vd_source: "
                         "an uncited volume cannot drive the dose.")
    drug = (case.get("drug") or "").strip().lower()
    pk = compute_pediatric_dose(**case)
    groups, age_note = _patient_groups(case, pk.pma_weeks)
    if target_id is not None:
        target = TARGETS.get(target_id)
        if target is None or not _applies(target, drug, groups):
            raise ValueError(
                f"Target '{target_id}' does not apply to {drug or 'this drug'} "
                f"({', '.join(sorted(groups))}); "
                f"known targets: {sorted(TARGETS)}."
            )
    else:
        target_id = next((k for k, t in TARGETS.items() if _applies(t, drug, groups)), None)
        if target_id is None:
            return _result(available=False, reason=(
                f"No cited target-concentration window for {drug or 'this drug'}; "
                "use the label-matched engine dose."))
        target = TARGETS[target_id]
    assumptions = [_aim_assumption(target, aim), *target["assumptions"]]
    ids = dict(target_id=target_id, target=target, assumptions=assumptions)
    if pk.blocked:
        return _result(available=False, blocked=True, reason=pk.block_reason, **ids)
    if not pk.cl_child_l_h > 0:
        return _result(available=False, blocked=True, **ids, reason=(
            "SAFETY STOP — predicted clearance is zero; no regimen can reach a steady state. "
            "Dose by measured levels only."))

    weight = case["weight_kg"]
    warnings = list(pk.warnings)
    if age_note and target["age_group"] in ("neonate", "child"):
        warnings.append(age_note)
    warnings += [f"Assumption: {a}" for a in assumptions]
    if vd_l_per_kg is not None:
        vd, vd_basis = vd_l_per_kg * weight, f"pediatric {vd_l_per_kg} L/kg ({vd_source.strip()})"
    else:
        vd, vd_basis = pk.vd_child_l, "adult Vd scaled linearly by weight (engine)"
        if target["metric"] == "peak":
            warnings.append(ADULT_SCALED_VOLUME_WARNING)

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
        return _result(available=False, blocked=True, reason=reason, **ids,
                       warnings=warnings + [reason])
    effective = case.get("effective_dose_mg_per_kg_per_day")
    if effective is not None and reg["daily_dose_mg_per_kg"] < effective:
        warnings.append(
            f"Target regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day is BELOW the minimum "
            f"effective dose ({effective} mg/kg/day) — check the clearance prediction."
        )
    adult = case.get("adult_dose_mg_per_day")
    if adult is not None and reg["daily_dose_mg"] > adult:
        warnings.append(
            f"Target regimen daily dose {reg['daily_dose_mg']:.0f} mg exceeds the adult "
            f"reference daily dose ({adult:.0f} mg) — check before ordering."
        )
    if not solved["target_attained"]:
        warnings.insert(0, "TARGET NOT MET — the predicted levels at this regimen fall outside "
                           "the cited window; dose by measured levels (TDM) from the first dose.")
    return _result(
        available=True, **ids, warnings=warnings,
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
