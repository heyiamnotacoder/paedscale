"""
PaedScale — Bayesian dose refinement from measured drug levels (issue #18).

Deterministic; no I/O, no LLM. PaedScale's own prediction for this child (typical CL and V)
is the PRIOR. Between-child variability (omega) and residual error (sigma) come from a cited
pediatric population PK model per drug and age band. The measured levels then give the
maximum a posteriori (MAP) individual CL and V (Sheiner & Beal 1982, PMID 7153881), a 90%
credible interval, the individual exposure of the current regimen, and a refined regimen from
the target-concentration solver with its probability of target attainment.

Structural model: one-compartment IV intermittent infusion, superposed over the whole dosing
history (Sawchuk & Zaske 1976, PMID 950590). Times are hours from the first dose; amounts mg;
concentrations mg/L. How every cited number was read: docs/bayesian_tdm_2026-12.md.

DECISION SUPPORT ONLY. A refined regimen is a proposal for pharmacist review, never applied
automatically.
"""

from __future__ import annotations

import copy
import math
from typing import Iterable, NamedTuple, Optional, Sequence

import numpy as np
from scipy.optimize import minimize

from engine.ages import age_refusal, resolve_case_ages
from engine.target_concentration import (TARGETS, add_alert, check_regimen_inputs, failed_levels,
                                         patient_bands, solve_regimen, target_applies,
                                         target_attained)

LABEL = (
    "DECISION SUPPORT ONLY — PHARMACIST REVIEW REQUIRED. Individual estimates from measured "
    "levels and a population prior; the refined regimen is a proposal and is never applied "
    "automatically. Check sample and dose times before acting."
)
METHOD = (
    "Maximum a posteriori (MAP) Bayesian estimation of individual CL and V (Sheiner LB, Beal SL. "
    "J Pharm Sci 1982;71:1344-8, PMID 7153881) on a one-compartment IV infusion model superposed "
    "over the dosing history (Sawchuk RJ, Zaske DE. J Pharmacokinet Biopharm 1976;4:183-95, "
    "PMID 950590). Prior: PaedScale's prediction for this child with the cited between-child "
    "variability; 90% credible intervals by integrating the posterior on a grid around the mode."
)


class TDMInputError(ValueError):
    """Impossible dosing or level entries; `reasons` lists every problem found."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


# ---------------------------------------------------------------------------
# One-compartment intermittent infusion, superposed over the dosing history
# ---------------------------------------------------------------------------
def _conc_at(cl, vd, doses: Sequence[dict], t: float):
    """Concentration at time t, summed over every infusion started before it.

    `cl` and `vd` may be numpy arrays (a grid of candidate children); the result broadcasts.
    """
    k = cl / vd
    total = 0.0
    for dose in doses:
        dt = t - dose["time_h"]
        if dt <= 0:
            continue
        t_inf = dose["infusion_h"]
        rate_over_cl = dose["dose_mg"] / t_inf / cl
        if dt <= t_inf:
            total = total + rate_over_cl * (1.0 - np.exp(-k * dt))
        else:
            total = total + rate_over_cl * (1.0 - np.exp(-k * t_inf)) * np.exp(-k * (dt - t_inf))
    return total


def predict_concentrations(cl_l_h: float, vd_l: float, doses: Sequence[dict],
                           times_h: Iterable[float]) -> list[float]:
    """Predicted concentration (mg/L) at each time, summing every dose given before it."""
    if not (cl_l_h > 0 and vd_l > 0):
        raise ValueError(f"CL and V must be positive (CL={cl_l_h}, V={vd_l}).")
    return [float(_conc_at(cl_l_h, vd_l, doses, t)) for t in times_h]


def _exposure_grid(dose_mg: float, tau: float, t_inf: float, cl, vd) -> dict:
    """Steady-state AUC24, end-of-infusion peak and trough (engine.target_concentration's
    steady_state_exposure, on numpy grids of CL and V)."""
    k = cl / vd
    peak = (dose_mg / t_inf) / cl * (1 - np.exp(-k * t_inf)) / (1 - np.exp(-k * tau))
    return {"auc24_mg_h_l": dose_mg * 24.0 / tau / cl, "peak_mg_l": peak,
            "trough_mg_l": peak * np.exp(-k * (tau - t_inf))}


# ---------------------------------------------------------------------------
# Cited prior variability: between-child (omega, log-scale SD) and residual error (sigma)
# ---------------------------------------------------------------------------
# omega is the SD of log(CL) or log(V) between children. Where a paper reports omega^2 it is
# square-rooted; where it reports %CV it is used as omega (NONMEM's sqrt(omega^2) convention,
# the one each paper used). Residual error: observed = predicted x (1 + e_prop) + e_add.
# Two-compartment source models lend their CENTRAL-volume omega to the one-compartment V here;
# that and every other caveat is listed in `caveats` and surfaced on every result.
_LE_2013 = (
    "Le J et al., Pediatr Infect Dis J 2013;32:e155-63. PMID 23340565. "
    "Table 4: omega^2 CL 0.125, omega^2 V 0.031, proportional sigma^2 0.0857 (one-compartment)."
)
_FRYMOYER_2014 = (
    "Frymoyer A et al., Antimicrob Agents Chemother 2014;58:6454-61 (PMID 25136027), as restated "
    "in Stockmann C et al., Infect Dis Ther 2015;4:187-98 (PMID 25998107): CL 21.6% CV, V 10.9% "
    "CV, proportional 20.5% + additive 1.3 mg/L residual error (one-compartment)."
)
_FUCHS_2014 = (
    "Fuchs A et al., Br J Clin Pharmacol 2014;78:1090-101. PMID 24938850. Table 2 final model: "
    "BSV CL 28%, BSV Vc 18%, proportional 18% + additive 0.10 mg/L residual error."
)
_LLANOS_PAEZ_2020 = (
    "Llanos-Paez CC et al., Antimicrob Agents Chemother 2020;64:e01730-19. PMID 31712209. "
    "Final model: BSV CL 16.5%, BSV V1 26.0% (non-oncology), proportional 29.3% + additive "
    "0.05 mg/L residual error."
)
_TWO_CMT_CAVEAT = ("The source model has two compartments; its central-volume variability is "
                   "used for the one-compartment volume here.")
_COVARIATE_CAVEAT = ("The source model explains part of the between-child variability with "
                     "covariates PaedScale's prior does not use ({}), so the cited omega may "
                     "understate how uncertain the prior is (see the sensitivity check).")
_INDEPENDENCE_CAVEAT = "CL and V are independent in the prior."
_PROPORTIONAL_CAVEAT = ("Proportional-only residual error is fitted on the log scale "
                        "(log-transform both sides), so a level far below the prediction "
                        "still counts.")

class _Range(NamedTuple):
    """One edge of the source population the cited variability was estimated in."""
    field: str                      # key of _studied_values()
    name: str
    unit: str
    low: Optional[float]
    high: Optional[float]
    basis: str = "the source's studied range"


VARIABILITY = {
    ("vancomycin", "over_3mo"): {
        "omega_cl": math.sqrt(0.125), "omega_v": math.sqrt(0.031),
        "prop_cv": math.sqrt(0.0857), "add_sd_mg_l": 0.0,
        "population": "children 3 months to 21 years (702 patients, two US children's hospitals)",
        "studied": (_Range("age_years", "age", "years", None, 21.0),),
        "source": _LE_2013,
        "caveats": (_COVARIATE_CAVEAT.format("serum creatinine"), _PROPORTIONAL_CAVEAT,
                    "The source reports a 13% CL-V covariance, not used here."),
    },
    ("vancomycin", "infant_le_3mo"): {
        "omega_cl": 0.216, "omega_v": 0.109, "prop_cv": 0.205, "add_sd_mg_l": 1.3,
        "population": "neonates in a level III NICU, PMA 24-53 weeks, weight 0.5-6.3 kg",
        "studied": (_Range("pma_weeks", "PMA", "weeks", 24.0, 53.0),
                    _Range("weight_kg", "weight", "kg", 0.5, 6.3)),
        "source": _FRYMOYER_2014,
        "caveats": (_COVARIATE_CAVEAT.format("serum creatinine"),),
    },
    ("gentamicin", "neonate"): {
        "omega_cl": 0.28, "omega_v": 0.18, "prop_cv": 0.18, "add_sd_mg_l": 0.10,
        "population": "preterm and term neonates, GA 24-42 weeks, postnatal age 0-94 days, "
                      "birth weight 0.44-5.51 kg",
        "studied": (_Range("gestational_age_weeks", "gestational age", "weeks", 24.0, 42.0),
                    _Range("postnatal_age_days", "postnatal age", "days", 0.0, 94.0)),
        "source": _FUCHS_2014,
        "caveats": (_TWO_CMT_CAVEAT, _COVARIATE_CAVEAT.format("gestational age, dopamine")),
    },
    ("gentamicin", "child"): {
        "omega_cl": 0.165, "omega_v": 0.26, "prop_cv": 0.293, "add_sd_mg_l": 0.05,
        "population": "children beyond the neonatal period (538 patients, mean age about 6 "
                      "years; oncology and non-oncology), Brisbane",
        "studied": (_Range("age_years", "age", "years", None, 18.0,
                           basis="PaedScale's limit: a children's-hospital cohort, and the paper "
                                 "states no upper age"),),
        "source": _LLANOS_PAEZ_2020,
        "caveats": (_TWO_CMT_CAVEAT,
                    _COVARIATE_CAVEAT.format("normal fat mass, serum creatinine"),
                    "Between-occasion variability in CL (20.7%) is not modelled: levels from "
                    "different courses are treated as one occasion."),
    },
}


def _bands(case: dict) -> dict:
    ages = resolve_case_ages(case)
    return {} if ages.pma_weeks is None else patient_bands(case, ages.pma_weeks)


def prior_variability(drug: str, case: dict) -> Optional[dict]:
    """The cited omega/sigma entry for this drug and child, or None (refuse: cite-or-abstain).

    `case` carries the child's ages as compute_pediatric_dose takes them; the age bands are
    the ones the cited target windows use (engine.target_concentration.patient_bands).
    """
    drug = (drug or "").strip().lower()
    for band, _note in _bands(case).values():
        if (drug, band) in VARIABILITY:
            entry = copy.deepcopy(VARIABILITY[(drug, band)])
            entry["caveats"] = [*entry["caveats"], _INDEPENDENCE_CAVEAT]
            return {"drug": drug, "age_band": band, **entry}
    return None


def _studied_values(case: dict) -> dict:
    ages = resolve_case_ages(case)
    pna = ages.postnatal_age_weeks
    return {"age_years": _num(case.get("age_years")), "weight_kg": _num(case.get("weight_kg")),
            "pma_weeks": ages.pma_weeks, "gestational_age_weeks": ages.gestational_age_weeks,
            "postnatal_age_days": None if pna is None else 7.0 * pna}


def outside_studied_ages(variability: dict, case: dict) -> Optional[str]:
    """Why this child lies outside the source population (age, weight), or None.

    A value the case does not give (an unknown gestation) is not checked.
    """
    values = _studied_values(case)
    for r in variability.get("studied", ()):
        v = values[r.field]
        if v is None or ((r.low is None or v >= r.low) and (r.high is None or v <= r.high)):
            continue
        span = (f"up to {r.high:g}" if r.low is None else
                f"from {r.low:g}" if r.high is None else f"{r.low:g}-{r.high:g}")
        return (f"{r.name[0].upper() + r.name[1:]} {v:.3g} {r.unit} is outside the studied "
                f"population of the cited variability model ({variability['population']}; "
                f"{r.name} {span} {r.unit}, {r.basis}), so PaedScale does not fit levels "
                "(cite-or-abstain).")
    return None


def refusal_reason(drug: str) -> str:
    known = sorted({f"{d} ({b.replace('_', ' ')})" for d, b in VARIABILITY})
    return (f"No cited between-child variability and residual error for {drug or 'this drug'} at "
            f"this age, so PaedScale does not fit levels (cite-or-abstain). Covered: "
            f"{', '.join(known)}.")


# ---------------------------------------------------------------------------
# MAP estimation (Sheiner & Beal 1982); posterior intervals by grid integration
# ---------------------------------------------------------------------------
_ETA_BOUND = 5.0           # search at most 5 omegas from the prior
_VAR_FLOOR = 1e-6          # mg²/L²: keeps the combined error model finite near zero
_CONC_FLOOR = 1e-9         # mg/L: log of a prediction during the first instant of a dose
_GRID_HALF_WIDTH = 6.0     # posterior grid spans the mode ± 6 Laplace SDs on each axis
_GRID_POINTS = 161


def _objective(eta_cl, eta_v, prior_cl, prior_vd, variability, doses, levels):
    """-2 × log posterior (up to a constant) at eta = log(CL/CL_prior), log(V/V_prior).

    Works on floats or on numpy grids of eta (broadcast). A proportional-only error model is
    fitted on the log scale; a combined one on the natural scale.
    """
    cl = prior_cl * np.exp(eta_cl)
    vd = prior_vd * np.exp(eta_v)
    ofv = (eta_cl / variability["omega_cl"]) ** 2 + (eta_v / variability["omega_v"]) ** 2
    prop, add = variability["prop_cv"], variability["add_sd_mg_l"]
    for lv in levels:
        pred = _conc_at(cl, vd, doses, lv["time_h"])
        if add == 0:
            ofv = ofv + (math.log(lv["conc_mg_l"]) - np.log(np.maximum(pred, _CONC_FLOOR))) ** 2 \
                / prop ** 2
        else:
            s2 = (prop * pred) ** 2 + add ** 2 + _VAR_FLOOR
            ofv = ofv + (lv["conc_mg_l"] - pred) ** 2 / s2 + np.log(s2)
    return ofv


def _hessian(f, x, h=1e-4):
    """Central-difference Hessian of f at x (2 parameters)."""
    H = np.zeros((2, 2))
    for i in range(2):
        for j in range(2):
            def at(di, dj):
                y = np.array(x, dtype=float)
                y[i] += di
                y[j] += dj
                return f(y)
            H[i, j] = (at(h, h) - at(h, -h) - at(-h, h) + at(-h, -h)) / (4 * h * h)
    return H


def _laplace_sd(f, eta, omegas) -> tuple[np.ndarray, bool]:
    """Posterior SD of each eta from the curvature at the mode, capped at the prior omega.
    A curvature that is not positive definite falls back to the prior omega (flagged)."""
    try:
        cov = 2.0 * np.linalg.inv(_hessian(f, eta))
        ok = bool(np.all(np.linalg.eigvalsh(cov) > 0))
    except np.linalg.LinAlgError:
        ok = False
    if not ok:
        return np.asarray(omegas, dtype=float), False
    return np.minimum(np.sqrt(np.diag(cov)), omegas), True


def _weighted_quantiles(values: np.ndarray, weights: np.ndarray, qs) -> list[float]:
    order = np.argsort(values, axis=None)
    v, w = values.ravel()[order], weights.ravel()[order]
    cdf = np.cumsum(w) / w.sum()
    return [float(np.interp(q, cdf, v)) for q in qs]


def _marginal_quantiles(grid: np.ndarray, mass: np.ndarray, qs) -> list[float]:
    """Quantiles of a 1-D marginal held as mass at evenly spaced grid points (each mass spread
    uniformly over its cell, so the CDF is piecewise linear)."""
    h = grid[1] - grid[0]
    edges = np.concatenate([[grid[0] - h / 2], grid + h / 2])
    cdf = np.concatenate([[0.0], np.cumsum(mass) / mass.sum()])
    return [float(np.interp(q, cdf, edges)) for q in qs]


def _posterior(prior_cl, prior_vd, variability, doses, levels) -> dict:
    """The MAP and the posterior on a grid around it (CL and V values with their weights)."""
    def f(eta):
        return float(_objective(eta[0], eta[1], prior_cl, prior_vd, variability, doses, levels))

    omegas = (variability["omega_cl"], variability["omega_v"])
    eta = np.zeros(2)
    if levels:
        bounds = [(-_ETA_BOUND * o, _ETA_BOUND * o) for o in omegas]
        eta = minimize(f, x0=eta, method="L-BFGS-B", bounds=bounds,
                       options={"ftol": 1e-12, "gtol": 1e-9, "maxiter": 500}).x
    at_bound = any(abs(e) >= 0.999 * _ETA_BOUND * o for e, o in zip(eta, omegas))
    # The Laplace (normal) approximation at the mode sets the grid's scale; the grid then gives
    # the posterior's real shape, which a single trough can make clearly skewed.
    sd, curvature_ok = _laplace_sd(f, eta, omegas)
    steps = np.linspace(-_GRID_HALF_WIDTH, _GRID_HALF_WIDTH, _GRID_POINTS)
    g_cl, g_v = eta[0] + steps * sd[0], eta[1] + steps * sd[1]
    E_cl, E_v = np.meshgrid(g_cl, g_v, indexing="ij")
    ofv = _objective(E_cl, E_v, prior_cl, prior_vd, variability, doses, levels)
    w = np.exp(-0.5 * (ofv - ofv.min()))
    return {"eta": eta, "g_cl": g_cl, "g_v": g_v, "w": w / w.sum(),
            "cl": prior_cl * np.exp(E_cl), "vd": prior_vd * np.exp(E_v),
            "at_bound": at_bound, "curvature_ok": curvature_ok}


def _summarise(post: dict, prior_cl, prior_vd, variability, doses, levels) -> dict:
    w, g_cl, g_v = post["w"], post["g_cl"], post["g_v"]
    m_cl, m_v = w.sum(axis=1), w.sum(axis=0)
    var_cl = float(np.sum(m_cl * g_cl ** 2) - np.sum(m_cl * g_cl) ** 2)
    var_v = float(np.sum(m_v * g_v ** 2) - np.sum(m_v * g_v) ** 2)
    cl = prior_cl * math.exp(post["eta"][0])
    vd = prior_vd * math.exp(post["eta"][1])
    times = [lv["time_h"] for lv in levels]
    q_cl = _marginal_quantiles(g_cl, m_cl, (0.05, 0.95))
    q_v = _marginal_quantiles(g_v, m_v, (0.05, 0.95))
    t_half = math.log(2) * post["vd"] / post["cl"]
    return {
        "cl_l_h": cl,
        "vd_l": vd,
        "half_life_h": math.log(2) * vd / cl,
        "cl_ci90": tuple(prior_cl * math.exp(q) for q in q_cl),
        "vd_ci90": tuple(prior_vd * math.exp(q) for q in q_v),
        "half_life_ci90": tuple(_weighted_quantiles(t_half, w, (0.05, 0.95))),
        "shrinkage_cl": var_cl / variability["omega_cl"] ** 2,
        "shrinkage_v": var_v / variability["omega_v"] ** 2,
        "predicted_levels": predict_concentrations(cl, vd, doses, times),
        "prior_predicted_levels": predict_concentrations(prior_cl, prior_vd, doses, times),
        "at_search_bound": post["at_bound"],
        "curvature_ok": post["curvature_ok"],
    }


def map_fit(prior_cl_l_h: float, prior_vd_l: float, variability: dict,
            doses: Sequence[dict], levels: Sequence[dict]) -> dict:
    """MAP individual CL and V given the prior, the dosing history and the measured levels.

    The prior is log-normal around (prior_cl_l_h, prior_vd_l) with the cited omegas, CL and V
    independent. The 90% credible intervals are the 5th-95th percentiles of the marginal
    posterior, integrated on a grid around the mode (scaled by a Laplace approximation).
    Shrinkage is posterior/prior variance of log CL (or log V): 1 means the levels told us
    nothing; above 1 means the levels conflict with the prior. Deterministic: fixed start (the
    prior), fixed grid, no random draws.
    """
    if not (prior_cl_l_h > 0 and prior_vd_l > 0):
        raise ValueError(f"Prior CL and V must be positive (CL={prior_cl_l_h}, V={prior_vd_l}).")
    post = _posterior(prior_cl_l_h, prior_vd_l, variability, doses, levels)
    return _summarise(post, prior_cl_l_h, prior_vd_l, variability, doses, levels)


def simulate_levels(cl_l_h: float, vd_l: float, variability: dict, doses: Sequence[dict],
                    times_h: Sequence[float], seed: int) -> list[float]:
    """Levels a child with this CL and V would show, with the cited residual error (seeded).

    For synthetic patients. A simulated level is floored at 0.01 mg/L, as an assay reports no
    negative concentrations. A proportional-only model draws its error on the log scale, as
    it is fitted.
    """
    rng = np.random.default_rng(seed)
    out = []
    for p in predict_concentrations(cl_l_h, vd_l, doses, times_h):
        if variability["add_sd_mg_l"] == 0:
            c = p * math.exp(rng.normal(0, variability["prop_cv"]))
        else:
            c = p * (1 + rng.normal(0, variability["prop_cv"])) \
                + rng.normal(0, variability["add_sd_mg_l"])
        out.append(max(c, 0.01))
    return out


# ---------------------------------------------------------------------------
# Two-level Sawchuk–Zaske cross-check (independent of the prior)
# ---------------------------------------------------------------------------
def _dose_before(doses: Sequence[dict], t: float) -> Optional[int]:
    """Index of the last dose started before t."""
    idx = [i for i, d in enumerate(doses) if d["time_h"] < t]
    return idx[-1] if idx else None


def sawchuk_zaske(doses: Sequence[dict], levels: Sequence[dict]) -> Optional[dict]:
    """Individual k, V and CL from the last two post-infusion levels that fall in one dosing
    interval (Sawchuk & Zaske 1976). None when no interval holds two such levels.

    k = ln(C1/C2)/(t2 − t1); back-extrapolation gives the end-of-infusion peak. The pre-dose
    level is zero for the first dose and otherwise the steady-state trough the same k gives over
    the interval (to the next dose, or for the last dose the gap since the dose before it). Then
    V = (dose/T)(1 − e^(−kT)) / (k (Cmax − C0 e^(−kT))) and CL = k V.
    """
    for j in range(len(levels) - 1, 0, -1):
        a, b = levels[j - 1], levels[j]
        i = _dose_before(doses, b["time_h"])
        if i is None or _dose_before(doses, a["time_h"]) != i:
            continue
        dose = doses[i]
        t_inf = dose["infusion_h"]
        end = dose["time_h"] + t_inf
        if a["time_h"] < end or b["time_h"] <= a["time_h"] or a["conc_mg_l"] <= b["conc_mg_l"]:
            continue
        k = math.log(a["conc_mg_l"] / b["conc_mg_l"]) / (b["time_h"] - a["time_h"])
        peak = a["conc_mg_l"] * math.exp(k * (a["time_h"] - end))
        if i + 1 < len(doses):
            tau = doses[i + 1]["time_h"] - dose["time_h"]
        elif i > 0:
            tau = dose["time_h"] - doses[i - 1]["time_h"]
        else:
            tau = None
        # Before the first dose there is no drug; before a later one, the steady-state trough.
        trough = peak * math.exp(-k * (tau - t_inf)) if tau else None
        pre = trough if i > 0 and trough is not None else 0.0
        vd = (dose["dose_mg"] / t_inf) * (1 - math.exp(-k * t_inf)) / (
            k * (peak - pre * math.exp(-k * t_inf)))
        if not (math.isfinite(vd) and vd > 0):
            continue
        return {
            "k_per_h": k,
            "half_life_h": math.log(2) / k,
            "peak_mg_l": peak,
            "trough_mg_l": trough,
            "interval_h": tau,
            "vd_l": vd,
            "cl_l_h": k * vd,
            "levels_used_h": [a["time_h"], b["time_h"]],
            "method": ("Sawchuk & Zaske 1976 (PMID 950590): two post-infusion levels in one "
                       "interval, assumed post-distribution; no drug before the first dose, "
                       "steady state before a later one."),
        }
    return None


# ---------------------------------------------------------------------------
# Input checks
# ---------------------------------------------------------------------------
MAX_DOSES, MAX_LEVELS = 500, 50
MAX_INFUSION_H = 24.0


def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and not isinstance(x, bool) else None


def check_inputs(doses: Sequence[dict], levels: Sequence[dict]) -> list[str]:
    """Every reason the dosing history or levels cannot be fitted (empty when fine)."""
    reasons: list[str] = []
    if not doses:
        return ["Enter at least one dose (time, amount, infusion length)."]
    if len(doses) > MAX_DOSES or len(levels) > MAX_LEVELS:
        reasons.append(f"At most {MAX_DOSES} doses and {MAX_LEVELS} levels.")
    if not all(isinstance(d, dict) for d in doses) or not all(isinstance(lv, dict) for lv in levels):
        return reasons + ["Each dose and level must be a record with its time and amount."]
    for n, d in enumerate(doses, 1):
        t, mg, inf = (_num(d.get(k)) for k in ("time_h", "dose_mg", "infusion_h"))
        if t is None or t < 0:
            reasons.append(f"Dose {n}: time must be a number of hours from the first dose (≥ 0).")
        if mg is None or mg <= 0:
            reasons.append(f"Dose {n}: dose must be above zero mg.")
        if inf is None or not 0 < inf <= MAX_INFUSION_H:
            reasons.append(f"Dose {n}: infusion length must be above 0 and at most "
                           f"{MAX_INFUSION_H:g} h (IV intermittent infusion only).")
    for n, lv in enumerate(levels, 1):
        t, c = _num(lv.get("time_h")), _num(lv.get("conc_mg_l"))
        if t is None:
            reasons.append(f"Level {n}: time must be a number of hours from the first dose.")
        if c is None or c <= 0:
            reasons.append(f"Level {n}: concentration must be above zero mg/L (below-limit "
                           "results cannot be fitted yet).")
    # Order checks use every time that is a number, so one bad entry hides no other problem.
    dose_t = [t for t in (_num(d.get("time_h")) for d in doses) if t is not None]
    if any(b <= a for a, b in zip(dose_t, dose_t[1:])):
        reasons.append("Doses must be listed in time order, each after the one before.")
    level_t = [_num(lv.get("time_h")) for lv in levels]
    known = [t for t in level_t if t is not None]
    if any(b < a for a, b in zip(known, known[1:])):
        reasons.append("Levels must be listed in time order.")
    for n, t in enumerate(level_t, 1):
        if t is not None and dose_t and t <= min(dose_t):
            reasons.append(f"Level {n} at {t:g} h is at or before the first dose: a level "
                           "before the first dose cannot be fitted.")
    return reasons


def _during_infusion(doses: Sequence[dict], t: float) -> bool:
    return any(d["time_h"] < t < d["time_h"] + d["infusion_h"] for d in doses)


# ---------------------------------------------------------------------------
# The whole refinement for one child
# ---------------------------------------------------------------------------
SENSITIVITY_FACTORS = (0.5, 2.0)
PRIOR_SENSITIVE_CHANGE = 0.20     # refined daily dose moves > 20% when omega is halved/doubled
SHIFT_FLAG_FOLD = 2.0             # fitted CL or V more than 2-fold from the prediction
# PaedScale's choice, not a source's: flag when the two-level CL and the Bayesian CL differ by
# more than 1.5-fold (the same width PaedScale uses for guideline concordance).
SZ_DISAGREEMENT_FOLD = 1.5
_CURVE_POINTS = 241


def _target_for(drug: str, case: dict, target_id: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    bands = _bands(case)
    if target_id is not None:
        t = TARGETS.get(target_id)
        if t is None or not target_applies(t, drug, bands):
            raise TDMInputError([f"Target '{target_id}' does not apply to {drug} at this age; "
                                 f"known targets: {sorted(TARGETS)}."])
        return target_id, t
    tid = next((k for k, t in TARGETS.items() if target_applies(t, drug, bands)), None)
    return tid, (TARGETS[tid] if tid else None)


def _current_regimen(doses: Sequence[dict]) -> Optional[dict]:
    """The regimen the last dose belongs to: its amount, infusion and the gap since the dose
    before it (None for a single dose, which has no interval)."""
    if len(doses) < 2:
        return None
    last, prev = doses[-1], doses[-2]
    tau = last["time_h"] - prev["time_h"]
    if tau <= last["infusion_h"]:
        return None
    return {"dose_mg": last["dose_mg"], "interval_h": tau, "infusion_h": last["infusion_h"],
            "daily_dose_mg": last["dose_mg"] * 24.0 / tau}


def _pta(post: dict, target: dict, regimen: dict) -> float:
    """Posterior probability that this regimen meets the target at steady state."""
    ex = _exposure_grid(regimen["dose_mg"], regimen["interval_h"], regimen["infusion_h"],
                        post["cl"], post["vd"])
    metric = {"auc24": "auc24_mg_h_l", "peak": "peak_mg_l"}[target["metric"]]
    edge = 1e-9   # the same floating-point slack target_attained allows at a window edge
    ok = (ex[metric] >= target["low"] * (1 - edge)) & (ex[metric] <= target["high"] * (1 + edge))
    if target.get("trough_max") is not None:
        ok &= ex["trough_mg_l"] <= target["trough_max"] * (1 + edge)
    return float(np.sum(post["w"] * ok))


def _point_exposure(regimen: dict, cl: float, vd: float) -> dict:
    return {k: float(v) for k, v in _exposure_grid(regimen["dose_mg"], regimen["interval_h"],
                                                   regimen["infusion_h"], cl, vd).items()}


def _curve(doses, levels, cl, vd, prior_cl, prior_vd, regimen) -> dict:
    end = max([lv["time_h"] for lv in levels] + [doses[-1]["time_h"] + doses[-1]["infusion_h"]])
    end += regimen["interval_h"] if regimen else 12.0
    times = list(np.linspace(0.0, end, _CURVE_POINTS))
    return {"times_h": [float(t) for t in times],
            "individual_mg_l": predict_concentrations(cl, vd, doses, times),
            "prior_mg_l": predict_concentrations(prior_cl, prior_vd, doses, times)}


def _empty(reason: str, **fields) -> dict:
    out = {"available": False, "reason": reason, "label": LABEL, "method": METHOD,
           "drug": None, "age_band": None, "prior": None, "variability": None,
           "individual": None, "levels": [], "curve": None, "current": None, "target_id": None,
           "target": None, "refined": None, "sawchuk_zaske": None, "sensitivity": None,
           "warnings": [], "alerts": [], "assumptions": []}
    out.update(fields)
    return out


def refine_dose(*, case: dict, prior_cl_l_h: float, prior_vd_l: float, prior_basis: str,
                doses: Sequence[dict], levels: Sequence[dict], target_id: Optional[str] = None,
                interval_h: Optional[float] = None, aim: Optional[float] = None) -> dict:
    """Bayesian refinement for one child: individual CL/V from the levels, the current
    regimen's exposure, a refined regimen and its probability of target attainment.

    `case` carries drug, weight_kg and the ages (as compute_pediatric_dose takes them) and may
    carry toxic/effective dose bounds (mg/kg/day) and adult_dose_mg_per_day. The prior is
    PaedScale's prediction for this child (`prior_basis` says where it came from). Raises
    TDMInputError for impossible entries; a drug or age without cited variability returns
    available=False with the reason.
    """
    drug = (case.get("drug") or "").strip().lower()
    weight = _num(case.get("weight_kg"))
    reasons = check_inputs(doses, levels)
    if weight is None or weight <= 0:
        reasons.insert(0, "weight_kg must be a positive number.")
    if not ((_num(prior_cl_l_h) or 0) > 0 and (_num(prior_vd_l) or 0) > 0):
        reasons.insert(0, "The prior CL and V (PaedScale's prediction) must be positive numbers.")
    ages_problem = age_refusal(resolve_case_ages(case))
    if ages_problem:
        reasons.insert(0, ages_problem)
    if reasons:
        raise TDMInputError(reasons)
    prior_basis = str(prior_basis or "").strip()
    doses = [{k: float(d[k]) for k in ("time_h", "dose_mg", "infusion_h")} for d in doses]
    levels = [{k: float(lv[k]) for k in ("time_h", "conc_mg_l")} for lv in levels]

    variability = prior_variability(drug, case)
    if variability is None:
        return _empty(refusal_reason(drug), drug=drug)
    outside = outside_studied_ages(variability, case)
    if outside:
        return _empty(outside, drug=drug)
    target_id, target = _target_for(drug, case, target_id)
    if target is not None:
        try:
            check_regimen_inputs(target, interval_h=interval_h, aim=aim)
        except ValueError as e:
            raise TDMInputError([str(e)]) from None

    flags = {"warnings": [], "alerts": []}
    assumptions = [f"Prior: {prior_basis or 'PaedScale prediction'} "
                   f"(CL {prior_cl_l_h:.3g} L/h, V {prior_vd_l:.3g} L).",
                   f"Variability: {variability['source']}",
                   *variability["caveats"],
                   "One-compartment model; levels taken as post-distribution."]
    flags["warnings"] += [f"Assumption: {a}" for a in variability["caveats"]]

    post = _posterior(prior_cl_l_h, prior_vd_l, variability, doses, levels)
    ind = _summarise(post, prior_cl_l_h, prior_vd_l, variability, doses, levels)
    prior_fit = map_fit(prior_cl_l_h, prior_vd_l, variability, doses, [])

    for name, fitted, prior in (("clearance", ind["cl_l_h"], prior_cl_l_h),
                                ("volume", ind["vd_l"], prior_vd_l)):
        fold = max(fitted / prior, prior / fitted)
        if fold > SHIFT_FLAG_FOLD:
            add_alert(flags, f"Fitted {name} {fitted:.3g} is {fold:.1f}-fold from PaedScale's "
                          f"prediction {prior:.3g} (more than 2-fold): check sample times, dose "
                          "times, units and data entry before acting.")
    if ind["at_search_bound"]:
        add_alert(flags, "The fit reached the search limit (5 between-child SDs from the "
                      "prediction): the levels are implausible for this prior; check the entries.")
    if not ind["curvature_ok"] or max(ind["shrinkage_cl"], ind["shrinkage_v"]) > 1.0:
        add_alert(flags, "The levels conflict with the prior (the posterior is wider than the prior "
                      "or not single-peaked): the credible interval is unreliable; check entries "
                      "and consider another level.")

    level_rows = []
    for lv, ip, pp in zip(levels, ind["predicted_levels"], ind["prior_predicted_levels"]):
        during = _during_infusion(doses, lv["time_h"])
        level_rows.append({"time_h": lv["time_h"], "observed_mg_l": lv["conc_mg_l"],
                           "individual_predicted_mg_l": ip, "prior_predicted_mg_l": pp,
                           "during_infusion": during})
        if during:
            add_alert(flags, f"Level at {lv['time_h']:g} h was drawn DURING an infusion: it is "
                          "fitted as entered, but timing errors here move the estimate a lot; "
                          "confirm the sample and infusion times.")

    current = None
    regimen_now = _current_regimen(doses)
    if regimen_now:
        exposure = _point_exposure(regimen_now, ind["cl_l_h"], ind["vd_l"])
        current = {"regimen": regimen_now, "exposure": exposure,
                   "target_attained": target_attained(target, exposure) if target else None,
                   "failed": failed_levels(target, exposure) if target else [],
                   "pta": _pta(post, target, regimen_now) if target else None}

    refined = sensitivity = None
    if target is None:
        flags["warnings"].append(f"No cited target window for {drug} at this age: individual "
                                 "estimates only, no refined regimen.")
    else:
        solved = solve_regimen(cl_l_h=ind["cl_l_h"], vd_l=ind["vd_l"], weight_kg=weight,
                               target=target, interval_h=interval_h, aim=aim)
        refined = {"regimen": solved["regimen"], "exposure": solved["predicted_exposure"],
                   "target_attained": solved["target_attained"], "aim": solved["aim"],
                   "pta": _pta(post, target, solved["regimen"]), "warnings": solved["warnings"]}
        _safety(flags, refined, case, target)
        if not refined["blocked"]:   # the solver's notes describe a withheld dose otherwise
            flags["warnings"] += solved["warnings"]
    if refined and refined["blocked"]:
        # A withheld regimen shows no dose, exposure or probability: only the reason.
        refined.update(regimen=None, exposure=None, target_attained=None, pta=None, warnings=[])
    elif refined:
        sensitivity = _sensitivity(prior_cl_l_h, prior_vd_l, variability, doses, levels, weight,
                                   target, solved, aim)
        if sensitivity["prior_sensitive"]:
            flags["warnings"].append(
                f"Result is prior-sensitive: halving or doubling the cited between-child "
                f"variability moves the refined daily dose by up to "
                f"{100 * sensitivity['max_change']:.0f}% (more than 20%). Another level would "
                "make it more robust.")

    sz = sawchuk_zaske(doses, levels)
    if sz:
        assumptions.append(sz["method"])
        fold = max(sz["cl_l_h"] / ind["cl_l_h"], ind["cl_l_h"] / sz["cl_l_h"])
        if fold > SZ_DISAGREEMENT_FOLD:
            flags["warnings"].append(
                f"The two-level Sawchuk–Zaske clearance ({sz['cl_l_h']:.3g} L/h) differs from the "
                f"Bayesian estimate ({ind['cl_l_h']:.3g} L/h) by {fold:.1f}-fold: check whether "
                "the levels were post-distribution and at steady state.")
    if target and target["metric"] == "peak" and len(levels) == 1 \
            and not _during_infusion(doses, levels[0]["time_h"]):
        flags["warnings"].append("A single level informs mainly clearance; a peak target also "
                                 "depends on volume, which stays close to the prediction.")

    return {
        "available": True, "reason": "", "label": LABEL, "method": METHOD,
        "drug": drug, "age_band": variability["age_band"],
        "prior": {"cl_l_h": prior_cl_l_h, "vd_l": prior_vd_l,
                  "half_life_h": math.log(2) * prior_vd_l / prior_cl_l_h,
                  "cl_ci90": prior_fit["cl_ci90"], "vd_ci90": prior_fit["vd_ci90"],
                  "basis": prior_basis},
        "variability": {k: variability[k] for k in ("omega_cl", "omega_v", "prop_cv",
                                                    "add_sd_mg_l", "population", "source",
                                                    "caveats")},
        "individual": {k: ind[k] for k in ("cl_l_h", "vd_l", "half_life_h", "cl_ci90", "vd_ci90",
                                           "half_life_ci90", "shrinkage_cl", "shrinkage_v")},
        "levels": level_rows,
        "curve": _curve(doses, levels, ind["cl_l_h"], ind["vd_l"], prior_cl_l_h, prior_vd_l,
                        regimen_now),
        "current": current,
        "target_id": target_id,
        "target": copy.deepcopy(target),
        "refined": refined,
        "sawchuk_zaske": sz,
        "sensitivity": sensitivity,
        "assumptions": assumptions,
        **flags,
    }


def _safety(flags: dict, refined: dict, case: dict, target: dict) -> None:
    """The same safety bounds the starting regimen checks, applied to the refined one."""
    reg = refined["regimen"]
    toxic = _num(case.get("toxic_dose_mg_per_kg_per_day"))
    effective = _num(case.get("effective_dose_mg_per_kg_per_day"))
    adult = _num(case.get("adult_dose_mg_per_day"))
    refined["blocked"] = False
    if toxic is not None and reg["daily_dose_mg_per_kg"] > toxic:
        refined["blocked"] = True
        refined["block_reason"] = (
            f"SAFETY STOP — refined regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day EXCEEDS "
            f"the TOXIC threshold {toxic:g} mg/kg/day; not prescribable. Review with the "
            "pharmacist.")
        add_alert(flags, refined["block_reason"], first=True)
        return
    if effective is not None and reg["daily_dose_mg_per_kg"] < effective:
        add_alert(flags, f"Refined regimen {reg['daily_dose_mg_per_kg']:.1f} mg/kg/day is BELOW the "
                      f"minimum effective dose ({effective:g} mg/kg/day).")
    if adult is not None and reg["daily_dose_mg"] > adult:
        add_alert(flags, f"Refined daily dose {reg['daily_dose_mg']:.0f} mg exceeds the adult "
                      f"reference daily dose ({adult:.0f} mg); check before ordering.")
    if not refined["target_attained"]:
        add_alert(flags, "TARGET NOT MET at the refined regimen — predicted "
                      + "; ".join(failed_levels(target, refined["exposure"]))
                      + "; see the regimen warnings and measure again.")


def _sensitivity(prior_cl, prior_vd, variability, doses, levels, weight, target, solved,
                 aim) -> dict:
    """Refit with every omega halved and doubled; the refined daily dose at the same interval."""
    base = solved["regimen"]["daily_dose_mg"]
    doses_by = {"x1": base}
    for f in SENSITIVITY_FACTORS:
        v = {**variability, "omega_cl": variability["omega_cl"] * f,
             "omega_v": variability["omega_v"] * f}
        fit = map_fit(prior_cl, prior_vd, v, doses, levels)
        alt = solve_regimen(cl_l_h=fit["cl_l_h"], vd_l=fit["vd_l"], weight_kg=weight,
                            target=target, interval_h=solved["regimen"]["interval_h"], aim=aim)
        doses_by[f"x{f:g}"] = alt["regimen"]["daily_dose_mg"]
    change = max(abs(d / base - 1) for d in doses_by.values())
    return {"daily_dose_mg": doses_by, "max_change": change,
            "prior_sensitive": change > PRIOR_SENSITIVE_CHANGE}
