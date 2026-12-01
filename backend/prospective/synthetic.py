"""
A synthetic cohort for the AIIMS study's pipeline (issue #19). NOT patient data and NOT a
clinical claim: it exists so the whole analysis can run, end to end, in CI before any real
record exists.

Each synthetic child gets covariates across the study's age range, a plausible routine regimen
and routine TDM sampling. Its "true" clearance and volume are the index test's own prediction
times log-normal between-subject variability, so an unbiased pipeline recovers an average
fold error near 1 (a plumbing check, not evidence). Numbers that shape the synthetic children:

- Vancomycin and gentamicin: the cited between-child variability and residual error of the
  Bayesian TDM feature (engine/tdm.py prior_variability, sources in
  docs/bayesian_tdm_2026-12.md), and its simulate_levels for the measured levels.
- Amikacin, which has no cited entry there: between-subject variability CL 18.6% and V 19.4%
  (used as log-scale SDs) from Anderson BJ et al., Br J Clin Pharmacol 2007;63:75-84,
  PMID 16869817 (vancomycin, preterm neonates; renal clearance like amikacin's), and a 10%
  proportional residual error, which is a synthetic assumption.
- Regimens, sampling times, the share of estimated times, ECMO/cooling/dialysis rates and the
  assay limits are synthetic choices that only exercise the analysis rules.
"""

from __future__ import annotations

import math

import numpy as np

from engine.growth import median_weight_kg
from prospective.metrics import DEFAULT_SEED
from engine.tdm import predict_concentrations, prior_variability, simulate_levels
from prospective.model import a_priori, engine_child
from prospective.schema import DAYS_PER_YEAR

OMEGA_CL = 0.186          # PMID 16869817 (amikacin fallback only)
OMEGA_V = 0.194           # PMID 16869817 (amikacin fallback only)
RESIDUAL_CV = 0.10        # synthetic assumption (amikacin fallback only)
LLOQ_MG_L = {"vancomycin": 2.0, "gentamicin": 0.3, "amikacin": 0.8}
_DRUG_P = (("vancomycin", 0.5), ("gentamicin", 0.3), ("amikacin", 0.2))
_AGE_P = (("preterm neonate", 0.15), ("term neonate", 0.15), ("infant", 0.2), ("child", 0.35),
          ("adolescent", 0.15))
_PLACEHOLDER_CL_L_H_PER_KG = 0.05   # synthetic truth when the index test abstains
_PLACEHOLDER_V_L_PER_KG = 0.5


def _pick(rng, options):
    names, p = zip(*options)
    return names[rng.choice(len(names), p=p)]


def _ages(rng, group: str) -> dict:
    if group in ("preterm neonate", "term neonate"):
        ga = float(rng.integers(24, 37)) if group == "preterm neonate" else float(rng.integers(37, 42))
        days = int(rng.integers(1, 28))
    elif group == "infant":
        ga = float(rng.integers(30, 42)) if rng.random() < 0.8 else None
        days = int(rng.integers(28, 365))
    else:
        lo, hi = (1.0, 12.0) if group == "child" else (12.0, 18.0)
        days = int(rng.integers(int(lo * DAYS_PER_YEAR) + 1, int(hi * DAYS_PER_YEAR)))
        out = {"age_years": round(days / DAYS_PER_YEAR, 2)}
        return dict(out, postnatal_age_days=days) if days < 730 else out
    out = {"age_years": round(days / DAYS_PER_YEAR, 2), "postnatal_age_days": days}
    if ga is not None:
        out["gestational_age_weeks"] = ga
    return out


def _regimen(drug: str, weight: float, days: float) -> tuple[float, float, float]:
    """(dose mg, interval h, infusion h): a routine-looking synthetic regimen."""
    if drug == "vancomycin":
        return 15.0 * weight, (12.0 if days < 90 else 6.0), 1.0
    if drug == "gentamicin":
        return (4.0 if days < 28 else 7.0) * weight, (36.0 if days < 28 else 24.0), 0.5
    return 15.0 * weight, (36.0 if days < 28 else 24.0), 0.5


def _child(rng, i: int) -> dict:
    drug, group = _pick(rng, _DRUG_P), _pick(rng, _AGE_P)
    ages = _ages(rng, group)
    days = ages.get("postnatal_age_days", ages["age_years"] * DAYS_PER_YEAR)
    weight = median_weight_kg(days, ages.get("gestational_age_weeks", 40.0)) * \
        math.exp(rng.normal(0, 0.1))
    rec = {"study_id": f"PS-{i:04d}", "drug": drug, "sex": str(rng.choice(["M", "F"])),
           "unit": "NICU" if days < 28 else str(rng.choice(["PICU", "ward"])),
           **ages, "weight_kg": round(weight, 2), "comedications": [],
           "ecmo": bool(rng.random() < 0.03),
           "therapeutic_hypothermia": bool(group == "term neonate" and days <= 3
                                           and rng.random() < 0.3),
           "dialysis_or_crrt": bool(rng.random() < 0.03)}
    if ages["age_years"] >= 2:
        rec["height_cm"] = round(min(190.0, 100 * math.sqrt(weight / rng.uniform(15, 27))), 1)
        egfr = rng.uniform(30, 60) if rng.random() < 0.1 else rng.uniform(90, 140)
        rec["serum_creatinine_mg_dl"] = round(max(0.1, 0.413 * rec["height_cm"] / egfr), 2)
        rec["creatinine_method"] = "enzymatic"
    if ages["age_years"] >= 2 and rng.random() < 0.02:
        rec["serum_creatinine_mg_dl"] = 11.0     # the engine's creatinine safety stop: abstains
    if rng.random() < 0.05:
        rec["critical_illness_change_h"] = round(float(rng.uniform(4, 48)), 1)
    if rng.random() < 0.3:
        rec["comedications"] = sorted({str(rng.choice(["furosemide", "meropenem",
                                                       "piperacillin-tazobactam"]))})
    return rec


def _doses(rng, drug: str, weight: float, days: float) -> list[dict]:
    dose, tau, t_inf = _regimen(drug, weight, days)
    n = max(3, int(72 // tau))
    return [{"time_h": k * tau, "dose_mg": round(dose, 1), "infusion_h": t_inf,
             "time_exact": bool(k == 0 or rng.random() > 0.03)} for k in range(n)]


def _sample_times(rng, drug: str, doses: list[dict]) -> list[float]:
    """Trough then peak around a routine dose: vancomycin the 4th, aminoglycosides the 2nd."""
    k = min(3 if drug == "vancomycin" else 1, len(doses) - 1)
    d = doses[k]
    trough = d["time_h"] - 0.25
    peak = d["time_h"] + d["infusion_h"] + (1.0 if drug == "vancomycin" else 0.5)
    if rng.random() < 0.05:                                  # drawn during the infusion
        peak = d["time_h"] + d["infusion_h"] / 2
    return [trough, peak]


def synthetic_cohort(n: int = 200, seed: int = DEFAULT_SEED) -> list[dict]:
    """`n` valid, de-identified synthetic study records (same seed, same cohort)."""
    rng = np.random.default_rng(seed)
    cohort = []
    for i in range(1, n + 1):
        rec = _child(rng, i)
        days = rec.get("postnatal_age_days", rec["age_years"] * DAYS_PER_YEAR)
        rec["doses"] = _doses(rng, rec["drug"], rec["weight_kg"], days)
        prior = a_priori(dict(rec, levels=[]))
        if prior["status"] == "predicted":
            cl, vd = prior["cl_l_h"], prior["vd_l"]
        else:
            cl = _PLACEHOLDER_CL_L_H_PER_KG * rec["weight_kg"]
            vd = _PLACEHOLDER_V_L_PER_KG * rec["weight_kg"]
        variability = prior_variability(rec["drug"], engine_child(rec))
        omega_cl, omega_v = ((variability["omega_cl"], variability["omega_v"]) if variability
                             else (OMEGA_CL, OMEGA_V))
        cl *= math.exp(rng.normal(0, omega_cl))
        vd *= math.exp(rng.normal(0, omega_v))
        times = _sample_times(rng, rec["drug"], rec["doses"])
        if variability:
            measured = simulate_levels(cl, vd, variability, rec["doses"], times,
                                       seed=int(rng.integers(2 ** 31)))
        else:
            measured = [c * math.exp(rng.normal(0, RESIDUAL_CV))
                        for c in predict_concentrations(cl, vd, rec["doses"], times)]
        lloq = LLOQ_MG_L[rec["drug"]]
        levels = []
        for t, c in zip(times, measured):
            obs = round(c, 2)
            levels.append({"time_h": round(t, 2), "conc_mg_l": obs if obs >= lloq else None,
                           "blq": obs < lloq, "time_exact": bool(rng.random() > 0.1)})
        rec["levels"] = levels
        rec["assay"] = {"method": "CMIA", "lloq_mg_l": lloq}
        cohort.append(rec)
    return cohort
