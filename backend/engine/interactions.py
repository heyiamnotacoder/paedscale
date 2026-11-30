"""
PaedScale — drug-interaction clearance adjustment (deterministic; no I/O, no LLM).

Static mechanistic model of Ohno et al.: a perpetrator changes the clearance of each pathway
its enzyme carries,

  inhibitor:  CL_pathway × (1 − IR)    IR = in vivo inhibition ratio  (Ohno 2007, PMID 17655375)
  inducer:    CL_pathway × (1 + IC)    IC = in vivo increase in CL    (Ohno 2008, PMID 18783297)

and the predicted AUC ratio is CL_without / CL_with for the whole drug. The multipliers are
applied to the child's MATURED pathway clearances (after allometry × maturation × organ
function), so a pathway that is still immature carries its true, smaller share and the size
of the interaction changes with age (Salem 2013, PMID 23720017).

Cite-or-abstain: only values in PERPETRATORS are used; each carries its source and the
population it was measured in. An unknown co-medication, or an enzyme without a maturation
curve, is reported as "not assessed", never as safe.
"""

from __future__ import annotations

import re
from functools import partial
from typing import Optional

from engine.pathway_map import curves_for_enzyme, fm_keys_for_enzyme, is_probe_drug
from engine.pk_engine import compute_pediatric_dose

INHIBITOR = "inhibitor"
INDUCER = "inducer"

LOUE_2014 = ("Loue C, Tod M. Reliability and extension of quantitative prediction of "
             "CYP3A4-mediated drug interactions based on clinical data. AAPS J "
             "2014;16(6):1309. Table V (final IR estimates). PMID 25274605; "
             "doi:10.1208/s12248-014-9663-y")
GOUTELLE_2013 = ("Goutelle S, et al. In vivo quantitative prediction of the effect of gene "
                 "polymorphisms and drug interactions on drug exposure for CYP2C19 substrates. "
                 "AAPS J 2013;15(2):415-26. Table VII (final IR estimates). PMID 23319287; "
                 "doi:10.1208/s12248-012-9431-9")
OHNO_2008 = ("Ohno Y, et al. General framework for the prediction of oral drug interactions "
             "caused by CYP3A4 induction from in vivo information. Clin Pharmacokinet "
             "2008;47(10):669-80 (IC values stated in the abstract). PMID 18783297; "
             "doi:10.2165/00003088-200847100-00004")

_ADULT_REPEATED = "adult (repeated dosing; oral victim-drug AUC, gut and liver lumped)"


def _effect(effect: str, enzyme: str, value: float, dose: str, source: str, citation: str) -> dict:
    return {"enzyme": enzyme, "effect": effect, "value": value,
            "kind": "IR" if effect == INHIBITOR else "IC",
            "perpetrator_dose": dose, "population": "adult", "population_note": _ADULT_REPEATED,
            "source": source, "citation": citation}


_ir = partial(_effect, INHIBITOR)  # (enzyme, IR, perpetrator dose, source, short citation)
_ic = partial(_effect, INDUCER)    # (enzyme, IC, perpetrator dose, source, short citation)


# Perpetrator -> its cited effects. Seeded only with values read in the source tables or
# abstract named in `source` (checked on PubMed/PMC, 2026-11-30). CYP3A4 IRs: Loue & Tod 2014
# Table V; CYP2C19 IRs: Goutelle 2013 Table VII; CYP3A4 ICs: Ohno 2008 abstract.
# No entry, no adjustment. See docs/interactions_2026-11.md.
LOUE_SHORT, GOUTELLE_SHORT, OHNO_SHORT = "Loue & Tod 2014", "Goutelle 2013", "Ohno 2008"
PERPETRATORS: dict[str, list[dict]] = {
    # --- CYP3A4 inhibitors (Loue & Tod 2014, Table V; daily dose as tabulated) ---
    "ritonavir": [_ir("CYP3A4", 0.99, "800 mg/day", LOUE_2014, LOUE_SHORT)],
    "ketoconazole": [_ir("CYP3A4", 0.98, "200–400 mg/day", LOUE_2014, LOUE_SHORT)],
    "voriconazole": [_ir("CYP3A4", 0.98, "400 mg/day", LOUE_2014, LOUE_SHORT),
                     _ir("CYP2C19", 0.64, "400–800 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "itraconazole": [_ir("CYP3A4", 0.95, "100–200 mg/day", LOUE_2014, LOUE_SHORT)],
    "clarithromycin": [_ir("CYP3A4", 0.94, "500–1,000 mg/day", LOUE_2014, LOUE_SHORT)],
    "telithromycin": [_ir("CYP3A4", 0.91, "800 mg/day", LOUE_2014, LOUE_SHORT)],
    "saquinavir": [_ir("CYP3A4", 0.88, "3,600 mg/day", LOUE_2014, LOUE_SHORT)],
    "posaconazole": [_ir("CYP3A4", 0.86, "100–800 mg/day", LOUE_2014, LOUE_SHORT)],
    "nefazodone": [_ir("CYP3A4", 0.85, "400 mg/day", LOUE_2014, LOUE_SHORT)],
    "erythromycin": [_ir("CYP3A4", 0.81, "1,000–2,000 mg/day", LOUE_2014, LOUE_SHORT)],
    "diltiazem": [_ir("CYP3A4", 0.80, "90–270 mg/day", LOUE_2014, LOUE_SHORT)],
    "cyclosporin": [_ir("CYP3A4", 0.78, "100 mg/day", LOUE_2014, LOUE_SHORT)],
    "fluconazole": [_ir("CYP3A4", 0.75, "200 mg/day", LOUE_2014, LOUE_SHORT),
                    _ir("CYP2C19", 0.78, "100–400 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "verapamil": [_ir("CYP3A4", 0.71, "240–480 mg/day", LOUE_2014, LOUE_SHORT)],
    "cimetidine": [_ir("CYP3A4", 0.44, "800–1,200 mg/day", LOUE_2014, LOUE_SHORT)],
    "ranitidine": [_ir("CYP3A4", 0.37, "300–600 mg/day", LOUE_2014, LOUE_SHORT)],
    "fluvoxamine": [_ir("CYP3A4", 0.30, "100–200 mg/day", LOUE_2014, LOUE_SHORT),
                    _ir("CYP2C19", 0.98, "50–150 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "azithromycin": [_ir("CYP3A4", 0.11, "250–500 mg/day", LOUE_2014, LOUE_SHORT)],
    # --- CYP2C19-only inhibitors (Goutelle 2013, Table VII) ---
    "moclobemide": [_ir("CYP2C19", 0.61, "300 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "ticlopidine": [_ir("CYP2C19", 0.51, "300 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "fluoxetine": [_ir("CYP2C19", 0.44, "60 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "omeprazole": [_ir("CYP2C19", 0.43, "40–80 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "clopidogrel": [_ir("CYP2C19", 0.28, "75 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    "pantoprazole": [_ir("CYP2C19", 0.26, "80 mg/day", GOUTELLE_2013, GOUTELLE_SHORT)],
    # --- CYP3A4 inducers (Ohno 2008 abstract; dose not stated there) ---
    "rifampicin": [_ic("CYP3A4", 7.7, "not stated in the abstract (adult DDI studies)",
                       OHNO_2008, OHNO_SHORT)],
    "phenytoin": [_ic("CYP3A4", 4.7, "not stated in the abstract (adult DDI studies)",
                      OHNO_2008, OHNO_SHORT)],
    "carbamazepine": [_ic("CYP3A4", 3.0, "not stated in the abstract (adult DDI studies)",
                          OHNO_2008, OHNO_SHORT)],
}

# Name variants -> the table key: USAN rifampin and cyclosporine, INN ciclosporin (WHO INN
# and USAN lists; the table uses rifampicin and the Loue & Tod spelling "cyclosporin").
SYNONYMS = {"rifampin": "rifampicin", "cyclosporine": "cyclosporin", "ciclosporin": "cyclosporin"}


def match_perpetrator(name: str) -> Optional[str]:
    """Table key for a co-medication name: any word of it, after synonyms; None if unknown.

    Salts, doses and punctuation are ignored ("Clarithromycin 250 mg", "rifampin/isoniazid"
    matches the first known word). Brand names are not recognised.
    """
    for w in re.split(r"[^a-z0-9]+", str(name).lower()):
        key = SYNONYMS.get(w, w)
        if key in PERPETRATORS:
            return key
    return None


def _multiplier(effect: dict) -> float:
    """Ohno: an inhibitor leaves (1 − IR) of the pathway's clearance; an inducer adds IC."""
    return 1.0 - effect["value"] if effect["effect"] == INHIBITOR else 1.0 + effect["value"]


# FDA potency categories (no PMID/DOI exists; read 2026-11-30 on "For Healthcare Professionals |
# FDA's Examples of Drugs that Interact with CYP Enzymes and Transporter Systems",
# https://www.fda.gov/drugs/drug-interactions-labeling/healthcare-professionals-fdas-examples-drugs-interact-cyp-enzymes-and-transporter-systems):
# strong inhibitor increases a sensitive substrate's AUC ≥ 5-fold; strong inducer decreases it
# by ≥ 80% (ratio ≤ 0.2). Loue & Tod 2014 (PMID 25274605) also call AUC ratios > 5 a risk.
STRONG_INHIBITION_AUC_RATIO = 5.0
STRONG_INDUCTION_AUC_RATIO = 0.2


def _what_to_do(adjusted) -> str:
    """The action an alert can honestly advise, given what the engine did with the dose."""
    if adjusted.recommended_dose_mg_per_day is None:
        return ("No dose was computed for this case, so whatever dose is used must allow for "
                "the interaction; monitor (TDM where available).")
    if adjusted.target_metric.lower() == "cmax":
        return ("This drug's dose is matched on the peak (volume), so the dose does not change; "
                "the interaction changes clearance, half-life and accumulation instead. Adjust "
                "the interval and monitor (TDM where available).")
    return "If it is used, give the adjusted dose and monitor (TDM where available)."


def _strength(ratio: Optional[float], adjusted) -> list[str]:
    if ratio is None:
        return []
    if ratio >= STRONG_INHIBITION_AUC_RATIO:
        return [f"STRONG INTERACTION: predicted AUC ratio {ratio:.1f}× (≥ 5, the FDA strong-"
                "inhibitor range). Consider avoiding the combination. " + _what_to_do(adjusted)]
    if ratio <= STRONG_INDUCTION_AUC_RATIO:
        return [f"STRONG INDUCTION: predicted AUC ratio {ratio:.2f}× (exposure falls by 80% or "
                "more, the FDA strong-inducer range). Consider an alternative to the inducer or "
                "to this drug. " + _what_to_do(adjusted)]
    return []


ADULT_VALUE_FLAG = (
    "ADULT INHIBITION/INDUCTION VALUE ASSUMED: each interaction value was measured in adults "
    "(repeated perpetrator dosing, oral victim-drug AUC with gut and liver lumped). A child's "
    "perpetrator exposure differs, and for an IV victim drug the gut share does not apply, so "
    "the true effect may be smaller. The child's own pathway shares (after maturation) are used."
)

INDUCTION_TIME_COURSE_FLAG = (
    "STEADY-STATE INDUCTION ASSUMED: the adjusted dose assumes full induction. For rifampicin, "
    "full induction is reached in about 1 week after starting and dissipates in roughly 2 "
    "weeks after stopping (Niemi 2003, PMID 12882588); other inducers' time course is not cited "
    "here and may differ. On "
    "the first days of an inducer the unadjusted dose applies, and after the inducer stops the "
    "dose must come back down as exposure rises."
)


# What each effect status means, for display (the UI shows `label`, "not assessed" if absent).
EFFECT_LABELS = {
    "applied": "applied",
    "no_shared_pathway": "no effect on this drug's attributed pathways",
    "not_assessed_no_curve": "not assessed (no maturation curve)",
    "not_assessed_mixed": "not assessed (mixed interaction)",
    "not_assessed_multiple_inducers": "not assessed (more than one inducer)",
}

_NOT_SAFE = "Silence is not evidence of safety: check this combination separately."


def _place_effects(name: str, key: Optional[str], drug: str, fm: dict, seen: set) -> dict:
    """One co-medication -> its report entry, effects placed onto the drug's pathways."""
    if key is None:
        return {"name": name, "matched": None, "status": "not_assessed", "effects": [],
                "reason": "Interaction not assessed: no cited interaction value in PaedScale's "
                          "table for this medicine. This is not evidence of safety."}
    if is_probe_drug(drug, key):
        return {"name": name, "matched": key, "status": "not_assessed", "effects": [],
                "reason": "Same medicine as the drug being dosed; not assessed as an interaction."}
    if key in seen:
        return {"name": name, "matched": key, "status": "duplicate", "effects": [],
                "reason": "Listed more than once; counted once."}
    seen.add(key)
    effects = []
    for e in PERPETRATORS[key]:
        keys = fm_keys_for_enzyme(e["enzyme"], fm)
        if keys:
            status = "applied"
        elif not curves_for_enzyme(e["enzyme"]):
            status = "not_assessed_no_curve"
        else:
            status = "no_shared_pathway"
        effects.append(dict(e, perpetrator=key, pathways=keys, status=status,
                            label=EFFECT_LABELS[status]))
    return {"name": name, "matched": key, "effects": effects}


def _refuse_conflicts(entries: list[dict]) -> list[str]:
    """Refuse a pathway hit by an inhibitor and an inducer, or by more than one inducer.

    There is no cited rule for combining them, so the pathway is left unadjusted. Returns
    the alerts; marks the effects in place.
    """
    by_key: dict[str, list[dict]] = {}
    for c in entries:
        for e in c["effects"]:
            if e["status"] == "applied":
                for k in e["pathways"]:
                    by_key.setdefault(k, []).append(e)
    alerts = []
    for k, effects in by_key.items():
        inducers = [e for e in effects if e["effect"] == INDUCER]
        if not inducers or (len(inducers) == 1 and len(effects) == 1):
            continue
        mixed = len(inducers) < len(effects)
        status = "not_assessed_mixed" if mixed else "not_assessed_multiple_inducers"
        for e in effects:
            e["status"], e["label"] = status, EFFECT_LABELS[status]
        names = ", ".join(sorted({e["perpetrator"] for e in effects}))
        if mixed:
            alerts.append(f"MIXED INTERACTION on {k} ({names}): an inhibitor and an inducer act "
                          "on the same pathway, the net effect is not predictable and was not "
                          "assessed. The dose is NOT adjusted for it; monitor closely (TDM "
                          "where available).")
        else:
            alerts.append(f"MORE THAN ONE INDUCER on {k} ({names}): no cited rule combines "
                          "inductions, so it was not assessed. The dose is NOT adjusted for it; "
                          "exposure is likely lower, so monitor closely (TDM where available).")
    return alerts


def _entry_status(c: dict) -> None:
    if "status" in c:
        return
    st = [e["status"] for e in c["effects"]]
    if "applied" in st:
        c["status"] = "applied"
    elif "not_assessed_mixed" in st:
        c["status"], c["reason"] = "not_assessed", ("Not assessed: mixed interaction (an "
                                                    "inhibitor and an inducer on one pathway).")
    elif "not_assessed_multiple_inducers" in st:
        c["status"], c["reason"] = "not_assessed", ("Not assessed: more than one inducer on "
                                                    "one pathway.")
    elif "not_assessed_no_curve" in st:
        enz = ", ".join(e["enzyme"] for e in c["effects"] if e["status"] == "not_assessed_no_curve")
        c["status"], c["reason"] = "not_assessed", (f"Not assessed (no maturation curve for "
                                                    f"{enz}): its share of this drug's clearance, "
                                                    "if any, is not adjusted.")
    else:
        c["status"], c["reason"] = "no_shared_pathway", ("Acts on an enzyme that carries none of "
                                                         "this drug's attributed clearance.")


def _flags(entries: list[dict], fm: dict) -> list[str]:
    effects = [e for c in entries for e in c["effects"]]
    applied = [e for e in effects if e["status"] == "applied"]
    flags = []
    if applied:
        flags.append(ADULT_VALUE_FLAG)
    if any(e["effect"] == INDUCER for e in applied):
        flags.append(INDUCTION_TIME_COURSE_FLAG)
    for e in effects:
        if e["status"] == "not_assessed_no_curve":
            flags.append(f"INTERACTION NOT ASSESSED ({e['perpetrator']} on {e['enzyme']}, "
                         f"{e['kind']} {e['value']:g}): PaedScale has no maturation curve for "
                         f"{e['enzyme']}, so any {e['enzyme']} share of this drug's clearance "
                         "was not adjusted. " + _NOT_SAFE)
    for c in entries:
        if c["matched"] is None:
            flags.append(f"INTERACTION NOT ASSESSED: {c['name']} (no cited interaction value). "
                         + _NOT_SAFE)
    unattributed = 1.0 - sum(fm.values())
    if unattributed > 0.01 and any(c["matched"] for c in entries):
        flags.append(f"{unattributed * 100:.0f}% of clearance is unattributed to a pathway; an "
                     "interaction on that share is not assessed.")
    return flags


# A dose unit such as "mg/kg", "mg/day" or "mg/kg/dose" is not a combination: a slash followed
# by a unit is kept.
_UNIT_SLASH = re.compile(r"/(?=\s*(kg|m2|day|d|h|hr|dose|ml)\b)", re.I)


def _split_entry(entry: str) -> list[str]:
    protected = _UNIT_SLASH.sub("\0", entry)
    return [p.replace("\0", "/") for p in re.split(r"[/+&,;]| and ", protected, flags=re.I)]


def assess_interactions(comedications: Optional[list[str]], **case) -> Optional[dict]:
    """Resolve co-medications into per-pathway multipliers and an auditable report.

    `case` takes compute_pediatric_dose's keyword arguments. Returns None when there are no
    co-medications, so a case without them is untouched. The report's `pathway_modifiers`
    are what the caller passes to compute_pediatric_dose for the adjusted dose.
    """
    if "pathway_modifiers" in case:
        raise TypeError("assess_interactions computes the pathway modifiers itself")
    # A combination typed as one entry ("lopinavir/ritonavir", "A and B") is split, so that
    # each medicine is assessed or listed as not assessed, never dropped.
    names = [p.strip() for n in (comedications or []) for p in _split_entry(str(n)) if p.strip()]
    if not names:
        return None
    fm = case.get("fm") or {}
    seen: set = set()
    entries = [_place_effects(n, match_perpetrator(n), case.get("drug") or "", fm, seen)
               for n in names]
    alerts = _refuse_conflicts(entries)
    for c in entries:
        _entry_status(c)
    modifiers: dict[str, float] = {}
    for c in entries:
        for e in c["effects"]:
            if e["status"] == "applied":
                for k in e["pathways"]:
                    modifiers[k] = modifiers.get(k, 1.0) * _multiplier(e)

    base = compute_pediatric_dose(**case)
    adjusted = compute_pediatric_dose(pathway_modifiers=modifiers, **case) if modifiers else base
    ratio = base.cl_child_l_h / adjusted.cl_child_l_h if adjusted.cl_child_l_h > 0 else None
    refused = bool(alerts)
    return {
        "comedications": entries,
        "pathway_modifiers": modifiers,
        "auc_ratio": ratio,
        "cl_child_without_l_h": base.cl_child_l_h,
        "cl_child_with_l_h": adjusted.cl_child_l_h,
        "unadjusted_dose_mg_per_day": base.recommended_dose_mg_per_day,
        "unadjusted_dose_mg_per_kg_per_day": base.recommended_dose_mg_per_kg_per_day,
        "adjusted_dose_mg_per_day": adjusted.recommended_dose_mg_per_day,
        "adjusted_dose_mg_per_kg_per_day": adjusted.recommended_dose_mg_per_kg_per_day,
        "alerts": alerts + (_strength(ratio, adjusted) if modifiers else []),
        "flags": _flags(entries, fm),
        "grade_cap": "B" if (modifiers or refused) else None,
        "grade_cap_reason": ("co-medication interaction applied with adult inhibition/induction "
                             "values" if modifiers else
                             "co-medication interaction refused, not assessed" if refused else None),
    }


def interaction_uncertainty(pu: Optional[dict], report: Optional[dict]) -> Optional[dict]:
    """Name the applied interaction values in a parameter-uncertainty band.

    The band (engine/uncertainty.py) samples maturation TM50/Hill only; an applied IR or IC
    is held at its point value, so it is listed under parameters_without_uncertainty and the
    method says so. Returns a new dict; unchanged when nothing was applied.
    """
    applied = [e for c in (report or {}).get("comedications", []) for e in c["effects"]
               if e["status"] == "applied"]
    if not pu or not applied:
        return pu
    names = [f"interaction.{e['perpetrator']}.{e['enzyme']}.{e['kind']}" for e in applied]
    return dict(pu,
                parameters_without_uncertainty=list(pu.get("parameters_without_uncertainty")
                                                    or []) + names,
                method=(pu.get("method") or "") + (
                    " Interaction values (" + ", ".join(names) + ") are held at their point "
                    "value: the band does not cover interaction uncertainty."))
