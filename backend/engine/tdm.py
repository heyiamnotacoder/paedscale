"""
PaedScale — Bayesian dose refinement from measured drug levels (issue #18).

Deterministic; no I/O, no LLM. PaedScale's own prediction for this child (typical CL and V)
is the PRIOR. Between-child variability (omega) and residual error (sigma) come from a cited
pediatric population PK model per drug and age band. The measured levels then give the
maximum a posteriori (MAP) individual CL and V (Sheiner & Beal 1982, PMID 7153881).

Structural model: one-compartment IV intermittent infusion, superposed over the whole dosing
history (Sawchuk & Zaske 1976, PMID 950590). Times are hours from the first dose; amounts mg;
concentrations mg/L.

DECISION SUPPORT ONLY. A refined regimen is a proposal for pharmacist review, never applied
automatically.
"""

from __future__ import annotations

import copy
import math
from typing import Iterable, Optional, Sequence

import numpy as np
from scipy.optimize import minimize

from engine.ages import resolve_case_ages
from engine.target_concentration import _patient_bands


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
    return [float(_conc_at(cl_l_h, vd_l, doses, t)) for t in times_h]


# ---------------------------------------------------------------------------
# Cited prior variability: between-child (omega, log-scale SD) and residual error (sigma)
# ---------------------------------------------------------------------------
# omega is the SD of log(CL) or log(V) between children. Where a paper reports omega^2 it is
# square-rooted; where it reports %CV it is used as omega (NONMEM's sqrt(omega^2) convention,
# the one each paper used). Residual error: observed = predicted x (1 + e_prop) + e_add.
# Each entry's ranges are the studied population; how every number was read is in
# docs/bayesian_tdm_2026-12.md. Two-compartment source models lend their CENTRAL-volume omega to
# the one-compartment V here, which is listed in `caveats` and surfaced on every result.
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

VARIABILITY = {
    ("vancomycin", "over_3mo"): {
        "omega_cl": math.sqrt(0.125), "omega_v": math.sqrt(0.031),
        "prop_cv": math.sqrt(0.0857), "add_sd_mg_l": 0.0,
        "population": "children 3 months to 21 years (702 patients, two US children's hospitals)",
        "source": _LE_2013,
        "caveats": (_COVARIATE_CAVEAT.format("serum creatinine"),),
    },
    ("vancomycin", "infant_le_3mo"): {
        "omega_cl": 0.216, "omega_v": 0.109, "prop_cv": 0.205, "add_sd_mg_l": 1.3,
        "population": "neonates in a level III NICU, PMA 24-53 weeks, weight 0.5-6.3 kg",
        "source": _FRYMOYER_2014,
        "caveats": (_COVARIATE_CAVEAT.format("serum creatinine"),),
    },
    ("gentamicin", "neonate"): {
        "omega_cl": 0.28, "omega_v": 0.18, "prop_cv": 0.18, "add_sd_mg_l": 0.10,
        "population": "preterm and term neonates, GA 24-42 weeks, postnatal age 0-94 days, "
                      "birth weight 0.44-5.51 kg",
        "source": _FUCHS_2014,
        "caveats": (_TWO_CMT_CAVEAT, _COVARIATE_CAVEAT.format("gestational age, dopamine")),
    },
    ("gentamicin", "child"): {
        "omega_cl": 0.165, "omega_v": 0.26, "prop_cv": 0.293, "add_sd_mg_l": 0.05,
        "population": "children beyond the neonatal period (538 patients, mean age about 6 "
                      "years; oncology and non-oncology), Brisbane",
        "source": _LLANOS_PAEZ_2020,
        "caveats": (_TWO_CMT_CAVEAT, _COVARIATE_CAVEAT.format("fat-free mass, serum creatinine"),
                    "Between-occasion variability in CL (20.7%) is not modelled: levels from "
                    "different courses are treated as one occasion."),
    },
}


def _band_for(drug: str, case: dict) -> Optional[str]:
    """The age band whose cited target and variability apply (same bands as the targets)."""
    ages = resolve_case_ages(case)
    if ages.pma_weeks is None:
        return None
    bands = _patient_bands(case, ages.pma_weeks)
    for band, _note in bands.values():
        if (drug, band) in VARIABILITY:
            return band
    return None


def prior_variability(drug: str, case: dict) -> Optional[dict]:
    """The cited omega/sigma entry for this drug and child, or None (refuse: cite-or-abstain).

    `case` carries the child's ages as compute_pediatric_dose takes them.
    """
    drug = (drug or "").strip().lower()
    band = _band_for(drug, case)
    if band is None:
        return None
    return {"drug": drug, "age_band": band, **copy.deepcopy(VARIABILITY[(drug, band)])}


# ---------------------------------------------------------------------------
# MAP estimation (Sheiner & Beal 1982); posterior intervals by grid integration
# ---------------------------------------------------------------------------
Z90 = 1.6448536269514722   # standard-normal 95th percentile: a two-sided 90% interval
_ETA_BOUND = 5.0           # search at most 5 omegas from the prior (no MAP lies further out)
_VAR_FLOOR = 1e-6          # mg²/L²: keeps a proportional-only error model finite near zero
_GRID_HALF_WIDTH = 6.0     # posterior grid spans the mode ± 6 Laplace SDs on each axis
_GRID_POINTS = 161


def _objective(eta_cl, eta_v, prior_cl, prior_vd, var, doses, levels):
    """-2 × log posterior (up to a constant) at eta = log(CL/CL_prior), log(V/V_prior).

    Works on floats or on numpy grids of eta (broadcast).
    """
    cl = prior_cl * np.exp(eta_cl)
    vd = prior_vd * np.exp(eta_v)
    ofv = (eta_cl / var["omega_cl"]) ** 2 + (eta_v / var["omega_v"]) ** 2
    for lv in levels:
        pred = _conc_at(cl, vd, doses, lv["time_h"])
        s2 = (var["prop_cv"] * pred) ** 2 + var["add_sd_mg_l"] ** 2 + _VAR_FLOOR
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


def _marginal_quantiles(grid: np.ndarray, mass: np.ndarray, qs) -> list[float]:
    """Quantiles of a 1-D marginal held as mass at evenly spaced grid points (each mass spread
    uniformly over its cell, so the CDF is piecewise linear)."""
    h = grid[1] - grid[0]
    edges = np.concatenate([[grid[0] - h / 2], grid + h / 2])
    cdf = np.concatenate([[0.0], np.cumsum(mass) / mass.sum()])
    return [float(np.interp(q, cdf, edges)) for q in qs]


def _posterior(prior_cl, prior_vd, var, doses, levels):
    """MAP eta, and the posterior on a grid around it: (eta_hat, g_cl, g_v, weights)."""
    def f(eta):
        return float(_objective(eta[0], eta[1], prior_cl, prior_vd, var, doses, levels))

    if levels:
        bounds = [(-_ETA_BOUND * var["omega_cl"], _ETA_BOUND * var["omega_cl"]),
                  (-_ETA_BOUND * var["omega_v"], _ETA_BOUND * var["omega_v"])]
        eta = minimize(f, x0=np.zeros(2), method="L-BFGS-B", bounds=bounds,
                       options={"ftol": 1e-12, "gtol": 1e-9, "maxiter": 500}).x
    else:
        eta = np.zeros(2)
    # Laplace (normal) approximation at the mode sets the grid's scale; the grid then gives
    # the exact posterior shape, which a single trough can make clearly skewed.
    lap_sd = np.sqrt(np.clip(np.diag(2.0 * np.linalg.inv(_hessian(f, eta))), 1e-8, None))
    lap_sd = np.minimum(lap_sd, [var["omega_cl"], var["omega_v"]])
    g_cl = eta[0] + np.linspace(-_GRID_HALF_WIDTH, _GRID_HALF_WIDTH, _GRID_POINTS) * lap_sd[0]
    g_v = eta[1] + np.linspace(-_GRID_HALF_WIDTH, _GRID_HALF_WIDTH, _GRID_POINTS) * lap_sd[1]
    E_cl, E_v = np.meshgrid(g_cl, g_v, indexing="ij")
    ofv = _objective(E_cl, E_v, prior_cl, prior_vd, var, doses, levels)
    w = np.exp(-0.5 * (ofv - ofv.min()))
    return eta, g_cl, g_v, w / w.sum()


def map_fit(prior_cl_l_h: float, prior_vd_l: float, variability: dict,
            doses: Sequence[dict], levels: Sequence[dict]) -> dict:
    """MAP individual CL and V given the prior, the dosing history and the measured levels.

    The prior is log-normal around (prior_cl_l_h, prior_vd_l) with the cited omegas, CL and V
    independent. The 90% credible intervals are the 5th-95th percentiles of the marginal
    posterior, integrated on a grid around the mode (scaled by a Laplace approximation).
    Shrinkage is posterior/prior variance of log CL (or log V): 1 means the levels told us
    nothing. Deterministic: fixed start (the prior), fixed grid, no random draws.
    """
    eta, g_cl, g_v, w = _posterior(prior_cl_l_h, prior_vd_l, variability, doses, levels)
    cl = prior_cl_l_h * math.exp(eta[0])
    vd = prior_vd_l * math.exp(eta[1])
    m_cl, m_v = w.sum(axis=1), w.sum(axis=0)
    q_cl = _marginal_quantiles(g_cl, m_cl, (0.05, 0.95))
    q_v = _marginal_quantiles(g_v, m_v, (0.05, 0.95))
    var_cl = float(np.sum(m_cl * g_cl ** 2) - np.sum(m_cl * g_cl) ** 2)
    var_v = float(np.sum(m_v * g_v ** 2) - np.sum(m_v * g_v) ** 2)
    times = [lv["time_h"] for lv in levels]
    return {
        "cl_l_h": cl,
        "vd_l": vd,
        "half_life_h": math.log(2) * vd / cl,
        "cl_ci90": tuple(prior_cl_l_h * math.exp(q) for q in q_cl),
        "vd_ci90": tuple(prior_vd_l * math.exp(q) for q in q_v),
        "shrinkage_cl": var_cl / variability["omega_cl"] ** 2,
        "shrinkage_v": var_v / variability["omega_v"] ** 2,
        "predicted_levels": predict_concentrations(cl, vd, doses, times),
        "prior_predicted_levels": predict_concentrations(prior_cl_l_h, prior_vd_l, doses, times),
    }


def simulate_levels(cl_l_h: float, vd_l: float, variability: dict, doses: Sequence[dict],
                    times_h: Sequence[float], seed: int) -> list[float]:
    """Levels a child with this CL and V would show, with the cited residual error (seeded).

    For synthetic patients (tests, the prospective-validation harness). A simulated level is
    floored at 0.01 mg/L, as an assay reports no negative concentrations.
    """
    rng = np.random.default_rng(seed)
    out = []
    for p in predict_concentrations(cl_l_h, vd_l, doses, times_h):
        c = p * (1 + rng.normal(0, variability["prop_cv"])) + rng.normal(0, variability["add_sd_mg_l"]) \
            if variability["add_sd_mg_l"] > 0 else p * (1 + rng.normal(0, variability["prop_cv"]))
        out.append(max(c, 0.01))
    return out
