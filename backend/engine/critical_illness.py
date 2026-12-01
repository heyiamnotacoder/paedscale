"""
PaedScale — critical illness: ECMO, therapeutic hypothermia, augmented renal clearance (#17).

Deterministic; no I/O, no LLM. Three situations change pharmacokinetics enough to matter:

- Therapeutic hypothermia for neonatal HIE lowers clearance. Where a published population model
  of the drug in cooled neonates exists (POPULATION_MODELS) and the child is inside its studied
  range, the model's typical clearance and volume REPLACE allometry x maturation for that drug.
- ECMO adds circuit volume and sequesters lipophilic and protein-bound drugs (Shekar 2012,
  PMID 23068416; Shekar 2015, PMID 26667471). No pediatric ECMO model is seeded yet, so the dose
  is never changed for ECMO: the result says so, reports the drug's logP and protein binding
  when the dossier has them, caps the grade at C and asks for TDM. No generic multiplier.
- Augmented renal clearance (ARC) is computed in engine/renal.py from a MEASURED creatinine
  clearance only; this module words its alerts and grade cap.

Cite-or-abstain: no table entry, a child outside the studied range, a non-IV route, a
co-medication adjustment or ECMO and hypothermia together all leave the dose unchanged and
say why (grade ceiling C, TDM). See docs/critical_illness_2026-11.md.
"""

from __future__ import annotations

import math
from typing import Callable, Optional

from engine.ages import resolve_ages
from engine.interactions import assess_interactions
from engine.pathway_map import is_probe_drug
from engine.pediatric_hi import _GRADE_ORDER
from engine.renal import ARC_EGFR

HYPOTHERMIA = "therapeutic_hypothermia"
ECMO = "ecmo"

# A cooling course for neonatal HIE runs over the first 72 h of life (Frymoyer 2017, PMID
# 27225747: "during hypothermia (first 72 hours of life)"). A child older than one week cannot be
# in one. This is an input sanity bound, not a PK value.
MAX_COOLING_POSTNATAL_AGE_DAYS = 7.0

FRYMOYER_2013 = ("Frymoyer A, Meng L, Bonifacio SL, Verotta D, Guglielmo BJ. Gentamicin "
                 "pharmacokinetics and dosing in neonates with hypoxic ischemic encephalopathy "
                 "receiving hypothermia. Pharmacotherapy 2013;33(7):718-26. PMID 23553582; "
                 "doi:10.1002/phar.1263")
FRYMOYER_2013B = ("Frymoyer A, Lee S, Bonifacio SL, et al. Every 36-h gentamicin dosing in "
                  "neonates with hypoxic-ischemic encephalopathy receiving hypothermia. "
                  "J Perinatol 2013;33(10):778-82. PMID 23702622; doi:10.1038/jp.2013.59")
FRYMOYER_2017 = ("Frymoyer A, Bonifacio SL, Drover DR, Su F, Wustoff CJ, Van Meurs KP. Decreased "
                 "morphine clearance in neonates with hypoxic ischemic encephalopathy receiving "
                 "hypothermia. J Clin Pharmacol 2017;57(1):64-76. PMID 27225747; "
                 "doi:10.1002/jcph.775")


def _gentamicin_hie(weight_kg: float, scr_mg_dl: float) -> tuple[float, float]:
    """Frymoyer 2013 Table 2: CL = 0.111 x (BW/3.3)^0.75 x (1/SCr)^0.566; V = 1.56 x (BW/3.3)."""
    return (0.111 * (weight_kg / 3.3) ** 0.75 * (1.0 / scr_mg_dl) ** 0.566,
            1.56 * (weight_kg / 3.3))


def _morphine_hie(weight_kg: float, scr_mg_dl: Optional[float]) -> tuple[float, float]:
    """Frymoyer 2017 Table 2: CL = 0.765 x (BW/3.5)^1.23; V1 = V2 = 4.01 L (no weight effect)."""
    return 0.765 * (weight_kg / 3.5) ** 1.23, 4.01 + 4.01


def _rng(lo, hi, source, *, enforced=True, unit=""):
    return {"min": lo, "max": hi, "unit": unit, "enforced": enforced, "source": source}


_COOLING_PNA = _rng(0, MAX_COOLING_POSTNATAL_AGE_DAYS,
                    "Models built during cooling, the first 72 h of life (Frymoyer 2017); one week "
                    "is a sanity bound for a neonatal cooling course, not a PK value.", unit="days")

# (drug, condition) -> published population model. Seed only after reading the equation and the
# studied population in the paper (checked on PubMed/PMC 2026-11-30).
POPULATION_MODELS: dict[tuple[str, str], dict] = {
    ("gentamicin", HYPOTHERMIA): {
        "id": "frymoyer2013_gentamicin_hie_cooling",
        "drug": "gentamicin", "condition": HYPOTHERMIA,
        "population": "29 term neonates with HIE on whole-body hypothermia (33.5 °C), single NICU",
        "cl_equation": "CL (L/h) = 0.111 × (BW / 3.3 kg)^0.75 × (1 / SCr mg/dL)^0.566",
        "v_equation": "V (L) = 1.56 × (BW / 3.3 kg)",
        "studied_range": {
            "gestational_age_weeks": _rng(36.0, None, "Eligibility for hypothermia ≥ 36 wk "
                                          "(Frymoyer 2013 Methods); median 40.0, IQR 37.6–40.7",
                                          unit="wk"),
            "postnatal_age_days": _COOLING_PNA,
            "weight_kg": _rng(2.97, 3.50, "Birthweight IQR 2.97–3.50 kg, median 3.32 (Frymoyer "
                              "2013 Table 1); full range not reported, so not enforced",
                              enforced=False, unit="kg"),
            "temperature_c": _rng(33.5, 33.5, "Whole-body hypothermia at 33.5 °C (Frymoyer 2013 "
                                  "Methods)", enforced=False, unit="°C"),
            "serum_creatinine_mg_dl": _rng(0.5, 1.5, "SCr on postnatal day 1, median 0.9, IQR "
                                           "0.8–1.2 (Table 1); simulations truncated at "
                                           "0.5–1.5 mg/dL", enforced=False, unit="mg/dL"),
        },
        "routes": ["iv"],
        "covariate_defaults": {"serum_creatinine_mg_dl": 0.9},  # Table 1 median
        "dosing_interval_h": 36.0,
        # The paper's recommended dose, for the concordance check (check_against_paper).
        "cited_dose": {"low": 4.0, "high": 5.0, "per": "administration",
                       "text": "4–5 mg/kg every 36 h"},
        "dosing_note": ("4–5 mg/kg every 36 h is predicted to reach peak > 6 and trough < 2 mg/L in "
                        "> 90% of cooled neonates (Frymoyer 2013); after a change to 5 mg/kg every "
                        "36 h, troughs > 2 mg/L fell from 38% to 4% (Frymoyer 2013 J Perinatol, "
                        "PMID 23702622). TDM at the third dose, or a level 24 h after the first."),
        "variability": ("Between-subject variability of CL 16.1% CV; V not estimable; residual "
                        "16.2% CV (Frymoyer 2013 Table 2)."),
        "notes": ["The model's weight covariate is BIRTHWEIGHT and its creatinine is the value "
                  "on postnatal day 1; the case's weight and creatinine are used for them."],
        "pmid": "23553582", "doi": "10.1002/phar.1263", "citation": FRYMOYER_2013,
        "supporting": [FRYMOYER_2013B],
        "model": _gentamicin_hie,
    },
    ("morphine", HYPOTHERMIA): {
        "id": "frymoyer2017_morphine_hie_cooling",
        "drug": "morphine", "condition": HYPOTHERMIA,
        "population": "20 neonates with HIE on whole-body hypothermia (33.5 °C), two NICUs",
        "cl_equation": "CL (L/h) = 0.765 × (BW / 3.5 kg)^1.23",
        "v_equation": "Vss (L) = V1 + V2 = 4.01 + 4.01 (no weight effect found)",
        "studied_range": {
            "gestational_age_weeks": _rng(36.0, 41.3, "GA 36.0–41.3 wk (Frymoyer 2017 Table 1); "
                                          "extrapolation outside the GA and birthweight studied "
                                          "is not recommended (Discussion)", unit="wk"),
            "postnatal_age_days": _COOLING_PNA,
            "weight_kg": _rng(1.82, 5.3, "Birthweight 1.82–5.3 kg (Frymoyer 2017 Table 1); "
                              "extrapolation outside it is not recommended", unit="kg"),
            "temperature_c": _rng(33.1, 33.7, "Core temperature 33.1–33.7 °C at sampling "
                                  "(Frymoyer 2017 Table 1)", enforced=False, unit="°C"),
        },
        "routes": ["iv"],
        "covariate_defaults": {},
        "dosing_interval_h": None,
        "cited_dose": {"low": 0.12, "high": 0.12, "per": "day",   # 5 µg/kg/h x 24 h
                       "text": "5 µg/kg/h (0.12 mg/kg/day) after a 50 µg/kg load"},
        "dosing_note": ("Loading dose 50 µg/kg then 5 µg/kg/h continuous infusion, or 40–50 µg/kg "
                        "every 6 h, predicted to keep morphine at 10–40 ng/mL (Frymoyer 2017). "
                        "At 10 µg/kg/h, 46% of simulated neonates were above 40 ng/mL."),
        "variability": ("Between-subject variability of CL 48.2% CV and of V1 49.5% CV (Frymoyer "
                        "2017 Table 2): more than 4-fold spread in concentration at one dose."),
        "notes": ["The model's weight covariate is BIRTHWEIGHT; the case's weight is used for it.",
                  "M6G (active, renally cleared) clearance falls as serum creatinine rises "
                  "(Frymoyer 2017): M6G accumulates over the first 12–24 h of an infusion."],
        "pmid": "27225747", "doi": "10.1002/jcph.775", "citation": FRYMOYER_2017,
        "supporting": [],
        "model": _morphine_hie,
    },
}

_MODEL_FIELDS = ("id", "drug", "condition", "population", "cl_equation", "v_equation",
                 "studied_range", "dosing_interval_h", "cited_dose", "dosing_note", "variability",
                 "notes", "pmid", "doi", "citation", "supporting")

# The project's concordance band (CLAUDE.md): within 0.67x-1.5x of the reference dose.
CONCORDANCE_LOW, CONCORDANCE_HIGH = 0.67, 1.5


def find_population_model(drug: str, condition: str) -> Optional[dict]:
    """The table entry for this drug under this condition, or None."""
    for (name, cond), entry in POPULATION_MODELS.items():
        if cond == condition and is_probe_drug(drug, name):
            return entry
    return None


def _out_of_range(entry: dict, ga: Optional[float], pna_days: Optional[float],
                  weight: float) -> tuple[list[str], list[str]]:
    """(refusal reasons, extrapolation warnings) against the studied range."""
    refuse, warn = [], []
    checks = (("gestational_age_weeks", ga, "gestational age", "wk"),
              ("postnatal_age_days", pna_days, "postnatal age", "days"),
              ("weight_kg", weight, "weight", "kg"))
    for key, value, name, unit in checks:
        r = entry["studied_range"][key]
        if value is None:
            refuse.append(f"{name} unknown, so the studied range ({r['source']}) cannot be checked")
            continue
        low = r["min"] is not None and value < r["min"]
        high = r["max"] is not None and value > r["max"]
        if not (low or high):
            continue
        bound = f"{r['min'] if r['min'] is not None else ''}–{r['max'] if r['max'] is not None else ''}"
        msg = f"{name} {value:.3g} {unit} is outside the studied {bound} {unit} ({r['source']})"
        (refuse if r["enforced"] else warn).append(msg)
    return refuse, warn


def _not_adjusted(report: dict, reason: str, alert: str) -> dict:
    report.update(status="not_adjusted", reason=reason, model=None, population_model=None)
    report["alerts"].append(alert)
    report["grade_caps"].append(("C", "critical illness: no applicable cited population model, "
                                      "dose not adjusted"))
    return report


def _hypothermia(report: dict, case: dict, scr: Optional[float]) -> dict:
    drug = case.get("drug") or ""
    entry = find_population_model(drug, HYPOTHERMIA)
    tdm = "Monitor closely and use TDM where available."
    if entry is None:
        return _not_adjusted(
            report, f"No cited population model for {drug} in cooled neonates.",
            f"THERAPEUTIC HYPOTHERMIA: PaedScale has no cited population model for {drug} during "
            "cooling, so the dose was NOT adjusted. Clearance of other drugs falls markedly during "
            "cooling (gentamicin, Frymoyer 2013; morphine, Frymoyer 2017), so this dose may "
            f"accumulate. {tdm}")
    ages = resolve_ages(case.get("age_years"), case.get("pma_weeks"),
                        case.get("gestational_age_weeks"), case.get("postnatal_age_weeks"))
    ga = ages.gestational_age_weeks
    pna_days = None if ages.postnatal_age_weeks is None else ages.postnatal_age_weeks * 7.0
    weight = float(case["weight_kg"])
    refuse, warn = _out_of_range(entry, ga, pna_days, weight)
    route = str(case.get("route") or "iv").lower()
    if route not in entry["routes"]:
        refuse.append(f"route {route}: the model was built on {', '.join(entry['routes'])} dosing")
    if case.get("pathway_modifiers"):
        refuse.append("a co-medication interaction adjusts this dose and no cited rule combines "
                      "it with the population model")
    if refuse:
        why = "; ".join(refuse)
        return _not_adjusted(
            report, f"Population model (PMID {entry['pmid']}) refused: {why}.",
            f"THERAPEUTIC HYPOTHERMIA: the cited {drug} model for cooled neonates (PMID "
            f"{entry['pmid']}) was NOT used: {why}. The dose was NOT adjusted for cooling; "
            f"clearance is likely lower than this estimate. {tdm}")

    flags = report["flags"]
    covariates = {"birthweight_kg": weight}
    if "serum_creatinine_mg_dl" in entry["studied_range"]:
        if scr is None:
            scr = entry["covariate_defaults"]["serum_creatinine_mg_dl"]
            flags.append(f"SERUM CREATININE ASSUMED {scr:g} mg/dL (study median, PMID "
                         f"{entry['pmid']}): none was given. A higher creatinine means lower "
                         "clearance; enter it to use the child's own value.")
        r = entry["studied_range"]["serum_creatinine_mg_dl"]
        if not (r["min"] <= scr <= r["max"]):
            warn.append(f"serum creatinine {scr:g} mg/dL is outside {r['min']}–{r['max']} mg/dL "
                        f"({r['source']})")
        covariates["serum_creatinine_mg_dl"] = scr
    if ages.assumed_term:
        flags.append("Gestational age not given: ASSUMED TERM for the cooling model's studied range.")
    cl, v = entry["model"](weight, scr)
    if not (math.isfinite(cl) and math.isfinite(v) and cl > 0 and v > 0):
        return _not_adjusted(report, "The population model gave no usable clearance or volume.",
                             "THERAPEUTIC HYPOTHERMIA: the population model could not be "
                             f"evaluated for this child, so the dose was NOT adjusted. {tdm}")
    for w in warn:
        flags.append(f"EXTRAPOLATED: {w}.")
    for n in entry["notes"]:
        flags.append(n)
    if str(case.get("size_descriptor") or "tbw").lower() != "tbw":
        flags.append("The cooling model uses actual (birth) weight; the chosen dosing weight was "
                     "not used for it.")
    model = {k: entry[k] for k in _MODEL_FIELDS}
    model.update(cl_l_h=cl, vd_l=v, covariates=covariates)
    interval = entry["dosing_interval_h"]
    report.update(status="population_model", reason=None, model=model,
                  population_model={"cl_l_h": cl, "vd_l": v, "interval_h": interval,
                                    "label": f"{entry['drug']} in cooled neonates with HIE",
                                    "pmid": entry["pmid"], "doi": entry["doi"]})
    report["alerts"].append(
        f"POPULATION-SPECIFIC MODEL USED for {drug} under therapeutic hypothermia (PMID "
        f"{entry['pmid']}): CL {cl:.3g} L/h and V {v:.3g} L replace allometry × maturation. "
        f"The paper's dose: {entry['cited_dose']['text']}. Confirm by TDM.")
    report["variability"] = entry["variability"]
    report["grade_caps"].append(("B", "population-specific model for a cooled neonate; healthy-"
                                      "child guidelines do not apply"))
    return report


def sequestration_note(drug: str, dossier: Optional[dict]) -> str:
    """ECMO circuit-loss note from the dossier's logP and protein binding (text, never a dose)."""
    d = dossier or {}
    known = []
    for key, fmt in (("logp", "logP {:g}"), ("protein_binding_percent", "protein binding {:g}%")):
        v = d.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            known.append(fmt.format(v))
    if not known:
        return (f"ECMO circuit loss not assessed: logP and protein binding of {drug} are not "
                "in the PK data.")
    return (f"ECMO circuit loss (logP, protein binding): {drug} has {' and '.join(known)}. In ECMO "
            "circuits, lipophilic drugs (higher logP) are sequestered and their volume rises, and "
            "highly protein-bound drugs lose clearance and volume (Shekar 2012, PMID 23068416; "
            "Shekar 2015, PMID 26667471). No cited cut-off turns these into a dose change.")


def _ecmo(report: dict, case: dict, dossier: Optional[dict]) -> dict:
    drug = case.get("drug") or ""
    report["sequestration_note"] = sequestration_note(drug, dossier)
    report["flags"].append(report["sequestration_note"])
    return _not_adjusted(
        report, f"No cited pediatric ECMO population model for {drug} in PaedScale.",
        f"ECMO: no cited pediatric ECMO population model for {drug}, so the dose was NOT "
        "adjusted. The circuit adds volume and can sequester drug, so exposure may be lower "
        "(Shekar 2012). Monitor closely and use TDM where available.")


def _arc(report: dict, case: dict, renal: dict) -> None:
    measured = renal.get("measured_crcl_ml_min_1_73m2")
    frac = case.get("renal_function_fraction", renal["renal_function_fraction"])
    renal_share = (case.get("fm") or {}).get("renal_gfr", 0.0)
    head = (f"AUGMENTED RENAL CLEARANCE: measured creatinine clearance {measured:.0f} "
            f"mL/min/1.73m² (≥ {ARC_EGFR:.0f}, the adult definition; pediatric ARC: Van der Heggen "
            "2019, PMID 30778827; Avedissian 2017, PMID 28640009) is "
            f"{renal['renal_function_fraction']:.2f}× the GFR expected for this weight and age "
            "(Rhodin 2009).")
    if frac <= 1.0:
        report["flags"].append(head + f" It was NOT applied: a lower renal fraction ({frac:.2f}) "
                               "supplied with the case was used. Use TDM.")
        return
    if renal_share <= 0:
        report["flags"].append(head + " This drug has no renal (GFR) pathway attributed, so the "
                               "dose is unchanged by it.")
        return
    report["alerts"].append(
        head + f" Renal clearance was raised {frac:.2f}× (no upper cap is cited), so the dose is "
        "HIGHER. TDM REQUIRED. Check the dose against the maximum dose before giving it.")
    report["grade_caps"].append(("B", "augmented renal clearance raised the dose; TDM required"))


def assess_critical_illness(*, ecmo: bool = False, therapeutic_hypothermia: bool = False,
                            serum_creatinine_mg_dl: Optional[float] = None,
                            renal: Optional[dict] = None, dossier: Optional[dict] = None,
                            **case) -> Optional[dict]:
    """Critical-illness report for one case; None when no critical-illness input is set.

    `case` takes compute_pediatric_dose's keyword arguments. `renal` is the renal assessment as
    a dict (engine/renal.py); `dossier` supplies logP and protein binding for the ECMO note.
    The report's `population_model` (or None) is what the caller passes to
    compute_pediatric_dose. Every path that does not use a model recommends TDM and caps the
    grade at C.
    """
    if "population_model" in case:
        raise TypeError("assess_critical_illness chooses the population model itself")
    arc = bool(renal) and renal.get("status") == "augmented"
    conditions = [c for c, on in ((ECMO, ecmo), (HYPOTHERMIA, therapeutic_hypothermia)) if on]
    if not conditions and not arc:
        return None
    report: dict = {"conditions": conditions, "status": "no_condition", "reason": None,
                    "model": None, "population_model": None, "alerts": [], "flags": [],
                    "grade_caps": [], "tdm_required": True, "variability": None,
                    "sequestration_note": None}
    if len(conditions) == 2:
        _not_adjusted(report, "ECMO and hypothermia together: no cited model was built in this "
                              "combination, and two models are never stacked.",
                      "ECMO WITH THERAPEUTIC HYPOTHERMIA: no cited population model covers both, "
                      "so the dose was NOT adjusted for either. Clearance may be lower (cooling) "
                      "and volume higher (circuit). Monitor closely and use TDM.")
        report["sequestration_note"] = sequestration_note(case.get("drug") or "", dossier)
        report["flags"].append(report["sequestration_note"])
    elif conditions == [HYPOTHERMIA]:
        _hypothermia(report, case, serum_creatinine_mg_dl)
    elif conditions == [ECMO]:
        _ecmo(report, case, dossier)
    if arc:
        if report["population_model"]:
            report["flags"].append("Measured creatinine clearance was not applied: the "
                                   "population model's own covariates replace kidney function.")
        else:
            _arc(report, case, renal)
    caps = report.pop("grade_caps")
    if caps:
        cap, why = max(caps, key=lambda c: _GRADE_ORDER[c[0]])  # the lowest grade wins
        report["grade_cap"], report["grade_cap_reason"] = cap, why
    else:
        report["grade_cap"], report["grade_cap_reason"] = None, None
    return report


def check_against_paper(report: Optional[dict], result: dict) -> None:
    """Compare the dose with the population model paper's own dose; alert outside 0.67-1.5x.

    `result` is result_to_dict output. Adds `paper_dose_ratio` (dose / nearest end of the cited
    range, 1.0 inside it) and, when discordant, an alert. No-op without a population model.
    """
    model = (report or {}).get("model")
    cited = (model or {}).get("cited_dose")
    if not cited or result.get("blocked"):
        return
    if cited["per"] == "administration":
        per_dose = (result.get("population_model") or {}).get("dose_mg_per_kg_per_administration")
        dose, unit = per_dose, "mg/kg per dose"
    else:
        dose, unit = result.get("recommended_dose_mg_per_kg_per_day"), "mg/kg/day"
    if dose is None:
        return
    lo, hi = cited["low"], cited["high"]
    ratio = dose / lo if dose < lo else dose / hi if dose > hi else 1.0
    report["paper_dose_ratio"] = ratio
    if CONCORDANCE_LOW <= ratio <= CONCORDANCE_HIGH:
        return
    report["alerts"].insert(0, (
        f"DISCORDANT with the population model paper's dose ({cited['text']}, PMID "
        f"{model['pmid']}): the engine gives {dose:.3g} {unit}, {ratio:.2f}× outside "
        f"{CONCORDANCE_LOW}–{CONCORDANCE_HIGH}×. The engine matches the ADULT exposure; the paper "
        "set its own target for this population. Prefer the paper's dose as the starting point "
        "and confirm by TDM."))


def with_critical_illness(kwargs: dict, interactions: Optional[dict], comedications, *,
                          ecmo: bool, therapeutic_hypothermia: bool,
                          serum_creatinine_mg_dl: Optional[float], renal: Optional[dict],
                          dossier: Optional[dict], **case_overrides
                          ) -> tuple[dict, Optional[dict], Optional[dict]]:
    """The one wiring /pk, the agent and the calculator share: assess, then use the model.

    `kwargs` are compute_pediatric_dose's arguments (interaction modifiers already in).
    `case_overrides` replace keys for the assessment only (the agent's case-only drug and route).
    Returns (kwargs with the population model when one applies, interactions recomputed so its
    doses describe the model's dose, the report or None).
    """
    critical = assess_critical_illness(
        ecmo=ecmo, therapeutic_hypothermia=therapeutic_hypothermia,
        serum_creatinine_mg_dl=serum_creatinine_mg_dl, renal=renal, dossier=dossier,
        **dict(kwargs, **case_overrides))
    if critical and critical["population_model"]:
        kwargs = dict(kwargs, population_model=critical["population_model"])
        if interactions is not None:
            interactions = assess_interactions(comedications, **kwargs)
    return kwargs, interactions, critical


def attach_critical_illness_report(out: dict, critical: Optional[dict]) -> None:
    """Check the engine dose against the paper's and put the report on the engine output."""
    if critical is not None:
        check_against_paper(critical, out)
        out["critical_illness"] = critical
