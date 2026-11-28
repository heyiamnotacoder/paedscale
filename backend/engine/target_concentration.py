"""
PaedScale — target-concentration dosing (deterministic; no I/O, no LLM).

Label matching asks "what dose gives the child the adult's exposure?". Target-concentration
dosing asks "what dose puts THIS child's predicted concentrations inside a cited therapeutic
window?". It takes the engine's predicted pediatric clearance and volume and solves a
one-compartment intermittent-infusion regimen against a published target.

DECISION SUPPORT ONLY. The clearance and volume are population predictions, not this
child's measured values. Every regimen is a starting point to be confirmed by therapeutic
drug monitoring (TDM).

Targets live in TARGETS and each carries the source it was quoted from. The module does not
accept an uncited target (cite-or-abstain).
"""

from __future__ import annotations

import math

from engine.pk_engine import compute_pediatric_dose
from engine.uncertainty import dose_uncertainty_interval

TARGETS = {
    "vancomycin_auc24": {
        "drug": "vancomycin",
        "metric": "auc24",
        "units": "mg·h/L",
        "low": 400.0,
        "high": 600.0,
        # Aim at the centre of the window: it leaves the most room for the parameter
        # uncertainty on both sides. The guideline names 400 as the target and 600 as the
        # upper limit; both bounds are kept and reported.
        "aim": 500.0,
        "population": "neonates, infants and children",
        "age_group": "any",
        "assumption": "MIC assumed 1 mg/L (broth microdilution), so AUC24/MIC equals AUC24.",
        "infusion_h": 1.0,
        "intervals_h": (6.0, 8.0, 12.0, 24.0, 36.0, 48.0),
        "source": (
            "Rybak MJ et al., Am J Health Syst Pharm 2020;77:835-864. PMID 32191793. "
            "Recommendations 17 and 25: an AUC target of 400 mg·h/L (but potentially up to "
            "600 mg·h/L assuming an MIC of ≤1 mg/L) for children and neonates."
        ),
    },
    "gentamicin_neonate": {
        "drug": "gentamicin",
        "metric": "peak",
        "units": "mg/L",
        "low": 8.0,
        "high": 12.0,
        "aim": 10.0,
        "trough_max": 1.0,
        "population": "neonates",
        "age_group": "neonate",
        "assumption": "Peak modelled at the end of the infusion.",
        "infusion_h": 0.5,
        "intervals_h": (24.0, 36.0, 48.0),
        "source": (
            "Hollander EM et al., Antibiotics (Basel) 2023;12:810. PMID 37237713. "
            "Target trough ≤1 mg/L and peak 8–12 mg/L for neonates (single-centre targets)."
        ),
    },
    "gentamicin_child": {
        "drug": "gentamicin",
        "metric": "peak",
        "units": "mg/L",
        "low": 15.0,
        "high": 20.0,
        "aim": 17.5,
        "trough_max": 0.5,
        "population": "children beyond the neonatal period",
        "age_group": "child",
        "assumption": "Peak modelled at the end of the infusion.",
        "infusion_h": 0.5,
        "intervals_h": (24.0, 36.0, 48.0),
        "source": (
            "Hollander EM et al., Antibiotics (Basel) 2023;12:810. PMID 37237713. "
            "Target trough ≤0.5 mg/L and peak 15–20 mg/L for children (single-centre targets)."
        ),
    },
}


def _steady_state(dose_mg: float, cl: float, k: float, t_inf: float, tau: float) -> tuple[float, float]:
    """Steady-state end-of-infusion peak and pre-dose trough (one compartment)."""
    peak = (dose_mg / t_inf) / cl * (1 - math.exp(-k * t_inf)) / (1 - math.exp(-k * tau))
    return peak, peak * math.exp(-k * (tau - t_inf))


def _choose_interval(target: dict, k: float, half_life_h: float) -> tuple[float, list[str]]:
    """Pick the dosing interval from the target's allowed intervals.

    Peak + trough target: the shortest interval long enough for the aimed peak to fall to
    the trough limit, τ = T_inf + ln(peak/trough_max)/k (Sawchuk & Zaske 1976).
    AUC target: the shortest interval not shorter than one half-life, so the
    peak-to-trough swing stays within about two-fold.
    """
    allowed = sorted(target["intervals_h"])
    if target.get("trough_max") is not None:
        needed = target["infusion_h"] + math.log(target["aim"] / target["trough_max"]) / k
        label = "trough"
    else:
        needed, label = half_life_h, "half-life"
    for tau in allowed:
        if tau >= needed:
            return tau, []
    longest = allowed[-1]
    return longest, [
        f"The {label} rule needs an interval of about {needed:.0f} h, longer than the "
        f"longest allowed interval ({longest:.0f} h): q{longest:.0f}h is used, and the "
        + ("trough target is NOT met at this interval. " if label == "trough" else "")
        + "Clearance this low needs TDM before the second dose."
    ]


def solve_regimen(*, cl_l_h: float, vd_l: float, weight_kg: float, target: dict,
                  interval_h: float | None = None) -> dict:
    """Solve a one-compartment intermittent-infusion regimen that meets `target`.

    AUC24 target: daily dose = AUC24 × CL. Peak target: the dose that gives the aimed
    end-of-infusion peak at steady state (Sawchuk & Zaske 1976).
    """
    k = cl_l_h / vd_l
    t_inf = target["infusion_h"]
    warnings: list[str] = []
    tau = interval_h
    if tau is None:
        tau, warnings = _choose_interval(target, k, math.log(2) / k)
    if target["metric"] == "auc24":
        dose = target["aim"] * cl_l_h * tau / 24.0
    else:
        dose = target["aim"] * cl_l_h * t_inf * (1 - math.exp(-k * tau)) / (1 - math.exp(-k * t_inf))
    peak, trough = _steady_state(dose, cl_l_h, k, t_inf, tau)
    daily = dose * 24.0 / tau
    auc24 = daily / cl_l_h
    achieved = auc24 if target["metric"] == "auc24" else peak
    attained = target["low"] <= achieved <= target["high"]
    if target.get("trough_max") is not None:
        attained = attained and trough <= target["trough_max"]
    return {
        "regimen": {
            "dose_mg": dose,
            "dose_mg_per_kg": dose / weight_kg,
            "interval_h": tau,
            "infusion_h": t_inf,
            "daily_dose_mg": daily,
            "daily_dose_mg_per_kg": daily / weight_kg,
        },
        "predicted_exposure": {"auc24_mg_h_l": auc24, "peak_mg_l": peak, "trough_mg_l": trough},
        "target_attained": attained,
        "warnings": warnings,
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


NEONATAL_PERIOD_DAYS = 28.0


def _postnatal_age_days(case: dict) -> float | None:
    if case.get("postnatal_age_weeks") is not None:
        return float(case["postnatal_age_weeks"]) * 7.0
    if case.get("age_years") is not None:
        return float(case["age_years"]) * 365.25
    return None


def _age_group(case: dict) -> str | None:
    days = _postnatal_age_days(case)
    if days is None:
        return None
    return "neonate" if days <= NEONATAL_PERIOD_DAYS else "child"


def _applies(target: dict, drug: str, group: str | None) -> bool:
    return target["drug"] == drug and target["age_group"] in ("any", group)


def _abstain(reason: str) -> dict:
    return {"available": False, "blocked": False, "label": LABEL, "reason": reason,
            "target_id": None, "target": None, "regimen": None,
            "predicted_exposure": None, "warnings": []}


ADULT_SCALED_VOLUME_WARNING = (
    "Peak target solved on a volume scaled linearly from the ADULT Vd. Aminoglycoside volume "
    "per kg is larger in neonates, more so in preterm or septic infants (Touw DJ et al., "
    "Clin Pharmacokinet 2009;48:71-88, PMID 19271781), so this peak-targeted dose is likely "
    "too LOW. Prefer a cited pediatric Vd (vd_l_per_kg), anchor to the guideline starting "
    "dose, and measure a peak after the first dose."
)


def _exposure(dose_mg: float, tau: float, t_inf: float, cl: float, vd: float) -> dict:
    peak, trough = _steady_state(dose_mg, cl, cl / vd, t_inf, tau)
    return {"auc24_mg_h_l": dose_mg * 24.0 / tau / cl, "peak_mg_l": peak, "trough_mg_l": trough}


def _exposure_band(case: dict, regimen: dict, vd: float, n_draws: int) -> dict | None:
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


def target_concentration_regimen(case: dict, target_id: str | None = None, *,
                                 vd_l_per_kg: float | None = None,
                                 vd_source: str | None = None,
                                 n_draws: int = 1000) -> dict:
    """Target-concentration starting regimen for a compute_pediatric_dose `case`.

    `target_id` None selects the cited target for the drug and age group; a drug without
    one abstains. An explicit target for another drug or age group raises ValueError.
    `vd_l_per_kg` replaces the adult-scaled volume with a pediatric one, and must come with
    the `vd_source` it was quoted from.
    """
    if vd_l_per_kg is not None and not (vd_source or "").strip():
        raise ValueError("vd_l_per_kg needs vd_source: an uncited volume cannot drive the dose.")
    drug = (case.get("drug") or "").strip().lower()
    group = _age_group(case)
    if target_id is not None:
        target = TARGETS.get(target_id)
        if target is None or not _applies(target, drug, group):
            raise ValueError(
                f"Target '{target_id}' does not apply to {drug or 'this drug'} "
                f"({group or 'age unknown'}); known targets: {sorted(TARGETS)}."
            )
    else:
        matches = [k for k, t in TARGETS.items() if _applies(t, drug, group)]
        if not matches:
            if any(t["drug"] == drug for t in TARGETS.values()) and group is None:
                return _abstain(
                    f"The cited {drug} targets differ for neonates and older children: "
                    "give the postnatal age (or age in years) to choose one."
                )
            return _abstain(f"No cited target-concentration window for {drug or 'this drug'}; "
                            "use the label-matched engine dose.")
        target_id = matches[0]
        target = TARGETS[target_id]
    pk = compute_pediatric_dose(**case)
    if pk.blocked:
        out = _abstain(pk.block_reason)
        out.update(blocked=True, block_reason=pk.block_reason, target_id=target_id, target=target)
        return out
    weight = case["weight_kg"]
    warnings = list(pk.warnings)
    if vd_l_per_kg is not None:
        vd, vd_basis = vd_l_per_kg * weight, f"pediatric {vd_l_per_kg} L/kg ({vd_source.strip()})"
    else:
        vd, vd_basis = pk.vd_child_l, "adult Vd scaled linearly by weight (engine)"
        if target["metric"] == "peak":
            warnings.append(ADULT_SCALED_VOLUME_WARNING)
    solved = solve_regimen(cl_l_h=pk.cl_child_l_h, vd_l=vd, weight_kg=weight, target=target)
    warnings += solved.pop("warnings")
    reg = solved["regimen"]
    toxic = case.get("toxic_dose_mg_per_kg_per_day")
    if toxic is not None and reg["daily_dose_mg_per_kg"] > toxic:
        reason = (
            f"SAFETY STOP — target regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day EXCEEDS "
            f"the TOXIC threshold {toxic} mg/kg/day; not prescribable."
        )
        out = _abstain(reason)
        out.update(blocked=True, block_reason=reason, target_id=target_id, target=target,
                   warnings=warnings + [reason])
        return out
    effective = case.get("effective_dose_mg_per_kg_per_day")
    if effective is not None and reg["daily_dose_mg_per_kg"] < effective:
        warnings.append(
            f"Target regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day is BELOW the minimum "
            f"effective dose ({effective} mg/kg/day) — check the clearance prediction."
        )
    adult = case.get("adult_dose_mg_per_day")
    if adult and reg["daily_dose_mg"] > adult:
        warnings.append(
            f"Target regimen daily dose {reg['daily_dose_mg']:.0f} mg exceeds the adult "
            f"reference daily dose ({adult:.0f} mg) — check before ordering."
        )
    return {
        "available": True,
        "blocked": False,
        "label": LABEL,
        "method": METHOD,
        "target_id": target_id,
        "target": target,
        "predicted_pk": {
            "cl_l_h": pk.cl_child_l_h,
            "vd_l": vd,
            "half_life_h": math.log(2) * vd / pk.cl_child_l_h,
            "pma_weeks": pk.pma_weeks,
            "cl_basis": "engine: allometry × maturation × organ function",
            "vd_basis": vd_basis,
        },
        **solved,
        "exposure_band": _exposure_band(case, solved["regimen"], vd, n_draws),
        "warnings": warnings,
    }
