"""
PaedScale — Claude orchestration layer.

Maps drug → pathways, retrieves adult PK (subagent), runs deterministic engine,
concordance + grade. Decision support, not prescribing.

Requires ANTHROPIC_API_KEY. Engine (pk_engine.py) needs no key.
Detail lives in lean skills (backend/skills/) via load_skill — keep SYSTEM short.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from typing import Optional
import os

from anthropic import Anthropic

import retrieval
from engine.formulation import attach_administration
from engine.pathway_map import curve_catalogue, curve_suggestions
from engine.pk_cache import CACHE as PK_CACHE
from engine.uncertainty import INTERACTIVE_DRAWS, dose_uncertainty_interval
from engine.critical_illness import assess_critical_illness, check_against_paper
from engine.interactions import assess_interactions, interaction_uncertainty
from engine.pediatric_hi import cap_grade
from engine.body_size import (ABOVE_TBW_WARNING, CITE_DESCRIPTOR_CHOICE, body_size_payload,
                               size_kwargs)
from engine.target_concentration import TARGETS, add_alert, target_concentration_regimen
from engine.pk_engine import compute_pediatric_dose, result_to_dict, size_descriptor_comparison
from engine.ages import age_refusal, non_negative, postnatal_weeks_from_case, resolve_case_ages
from engine.renal import OF_FLOOR, renal_assessment_for_case, renal_reduction_applied, renal_to_dict
from skills import load_skill, list_skills

ORCHESTRATOR_MODEL = os.environ.get("ORCHESTRATOR_MODEL", "claude-opus-4-8")
MAX_TOKENS = int(os.environ.get("PAEDSCALE_MAX_TOKENS", "4000"))

SYSTEM = """You are PaedScale: pediatric STARTING dose from adult PK via allometry × maturation.
Decision support for a clinician — NOT a prescriber.

Pipeline (lean):
1. load_skill('mechanism') if needed → map elimination / fm / target_metric / mechanism fields.
   Empty lists for absent transporters/metabolites. Cite-or-abstain.
2. retrieve_drug_data FIRST — only PK source (live or shared cache). Skip this call if the
   user message already includes a cached dossier with CL+Vd. Null/unavailable → grade D, no invented numbers.
3. CONTRAINDICATIONS (before or with dosing): from the label/dossier + clinical knowledge, list
   situations where this drug should be AVOIDED in contraindications_avoid (allergy/class
   cross-reactivity, absolute contraindications, major condition warnings). Compare to case
   allergies[] and conditions[]. If the patient MATCHES a true contraindication (e.g. allergy
   to this drug or class, absolute contraindication present), HARD STOP: final_dose_* = null,
   grade = D, blocked=true, block_reason = "SAFETY STOP — CONTRAINDICATED: …", and put that
   string as the FIRST flag. Never invent a dose for a contraindicated patient. Always still
   fill contraindications_avoid so the clinician sees the full avoid-list.
4. compute_pediatric_dose with retrieved PK + child covariates (use case renal fraction;
   hepatic_function_fraction stays 1.0). Pediatric + hepatic on + hepatic fm ≥ 0.3: HI
   rewrites the adult reference dose from the cited table, then allometry — do not invent an
   OF. No cited applicable row → blocked/abstain, grade D. Adult HI label × allometry is
   grade ceiling B; renal+HI stacked is ceiling C.
   Adult HI calculator (calculator_mode=adult_hi) is NOT this pipeline: it is a deterministic
   cited-label lookup with no allometry, no maturation, and no A–D grade.
   Pass oral_bioavailability from the dossier; if a route is clinically non-viable (e.g. an oral
   route for a drug not systemically absorbed orally, F=0), pass routes_allowed (e.g. ["iv"]).
   If compute returns blocked=true the case is NOT prescribable: submit_recommendation with
   final_dose_mg_per_kg_per_day AND final_dose_mg_per_day = null, grade = D, and block_reason
   verbatim as the FIRST flag. Never fabricate or carry forward a dose for a blocked case.
5. load_skill('edge_cases') + assess_edge_cases when relevant; merge flags.
6. web_search pediatric guideline → concordance 0.67×–1.5× (none → grade B).
7. Grade A/B/C/D; flag NTI→TDM, metabolites, oral-F, assumed-term, exposure-matching PD assumption.
8. submit_recommendation once, last. Lean reasoning. Flag toxic/sub-therapeutic doses.

Engine vs guideline (validated limits — act on them):
- Cmax aminoglycosides: allometry×adult-Vd often UNDERdoses children; if engine ≪ published
  pediatric peak/extended-interval dose, prefer the guideline STARTING dose, flag exposure-target
  mismatch + TDM, grade ceiling B.
- time_mic β-lactams: daily-dose match is a PROXY for fT>MIC — guideline-anchor interval/infusion;
  flag proxy; grade ceiling B.
- Michaelis–Menten / null adult CL (e.g. phenytoin): do NOT invent linear CL; guideline-only or D.
- Titration drugs with no adult mg/day: no false precision; guideline/titrate language, not fake CSS.
- Cited exposure target (vancomycin AUC, gentamicin peak/trough): after compute, call
  compute_target_regimen (it uses the engine's adult-scaled Vd; a peak target flags it as
  likely too low).
  It is a TDM-confirmed STARTING regimen, decision support only; report its flags.
- Co-medications (case.comedications): the engine applies cited CYP inhibition/induction itself
  and returns `interactions` (AUC ratio, adjusted vs unadjusted dose). Never adjust for or invent
  interactions yourself. A guideline dose does not include them: prefer the engine's adjusted
  dose, report the AUC ratio, and name every "not assessed" co-medication in the rationale.
- Critical illness (case ecmo / therapeutic_hypothermia / measured CrCl): the engine applies a
  cited population model or leaves the dose unchanged, and returns `critical_illness`. Never set
  these states yourself. In the rationale name the population model (with PMID) or the reason
  none was used; a DISCORDANT paper-dose alert means prefer the paper's dose."""

TOOLS = [
    {
        "type": "web_search_20250305",
        "name": "web_search",
        "max_uses": 2,
    },
    {
        "name": "load_skill",
        "description": f"Load a lean skill. Names: {', '.join(list_skills())}.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "retrieve_drug_data",
        "description": "LIVE retrieval subagent (PubMed + openFDA). ONLY source of drug PK. "
                       "Returns source_mode live|cache|unavailable.",
        "input_schema": {
            "type": "object",
            "properties": {"drug": {"type": "string"}, "indication": {"type": "string"}},
            "required": ["drug"],
        },
    },
    {
        "name": "compute_pediatric_dose",
        "description": (
            "Deterministic allometry × maturation engine. fm keys must be one of these published "
            "curves (a drug-specific key only for its own drug; others are flagged surrogates):\n"
            + curve_catalogue()
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "drug": {"type": "string"},
                "weight_kg": {"type": "number"},
                "cl_adult_l_h": {"type": "number"},
                "vd_adult_l": {"type": "number"},
                "fm": {
                    "type": "object",
                    "description": "pathway -> fraction, e.g. {\"renal_gfr\": 0.9}",
                    "additionalProperties": {"type": "number"},
                },
                "target_metric": {"type": "string", "enum": ["css", "auc", "cmax", "time_mic"]},
                "age_years": {"type": "number"},
                "pma_weeks": {"type": "number"},
                "gestational_age_weeks": {"type": "number"},
                "postnatal_age_weeks": {"type": "number"},
                "adult_dose_mg_per_day": {"type": "number"},
                "adult_interval_h": {"type": "number"},
                "renal_function_fraction": {"type": "number"},
                "hepatic_function_fraction": {"type": "number"},
                "toxic_dose_mg_per_kg_per_day": {"type": "number"},
                "effective_dose_mg_per_kg_per_day": {"type": "number"},
                "route": {"type": "string", "enum": ["iv", "oral"]},
                "oral_bioavailability": {"type": "number"},
                "routes_allowed": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional clinically viable routes, e.g. [\"iv\"] for a drug "
                                   "not systemically absorbed orally. Non-viable route → hard stop.",
                },
            },
            "required": ["drug", "weight_kg", "cl_adult_l_h", "vd_adult_l", "fm"],
        },
    },
    {
        "name": "compute_target_regimen",
        "description": "Deterministic target-concentration regimen from the LAST compute_pediatric_dose "
                       "call: dose + interval that put predicted levels in a cited window "
                       "(vancomycin AUC24 400-600; gentamicin peak/trough). Omit target_id to "
                       "auto-select by drug and age. Decision support; confirm by TDM.",
        "input_schema": {
            "type": "object",
            "properties": {
                "target_id": {"type": "string", "enum": sorted(TARGETS)},
                "aim": {"type": "number", "description": "Aim inside the cited window."},
                "interval_h": {"type": "number"},
            },
        },
    },
    {
        "name": "assess_edge_cases",
        "description": "Deterministic flags for prodrug/obesity/protein-binding/illness. "
                       "Call after retrieve (and after compute if dose set). Merge flags.",
        "input_schema": {
            "type": "object",
            "properties": {
                "case": {"type": "object"},
                "dossier": {"type": "object"},
                "engine_result": {"type": "object"},
            },
            "required": ["case"],
        },
    },
    {
        "name": "submit_recommendation",
        "description": "Final structured recommendation. Call exactly once, last.",
        "input_schema": {
            "type": "object",
            "properties": {
                "final_dose_mg_per_kg_per_day": {"type": ["number", "null"]},
                "final_dose_mg_per_day": {"type": ["number", "null"]},
                "route": {"type": "string"},
                "interval": {"type": "string"},
                "mechanism": {
                    "type": "object",
                    "properties": {
                        "elimination": {"type": "string", "enum": ["renal", "hepatic", "mixed"]},
                        "pathways": {"type": "array", "items": {"type": "string"}},
                        "enzymes": {"type": "array", "items": {"type": "string"}},
                        "transporters": {"type": "array", "items": {"type": "string"}},
                        "active_metabolites": {"type": "array", "items": {"type": "string"}},
                        "protein_binding_percent": {"type": ["number", "null"]},
                    },
                    "required": ["elimination", "pathways", "enzymes",
                                 "transporters", "active_metabolites"],
                },
                "grade": {"type": "string", "enum": ["A", "B", "C", "D"]},
                "grade_rationale": {"type": "string"},
                "concordance": {
                    "type": "object",
                    "properties": {
                        "guideline_dose_mg_per_kg_per_day": {"type": ["number", "null"]},
                        "ratio": {"type": ["number", "null"]},
                        "verdict": {"type": "string"},
                        "source": {"type": "string"},
                    },
                },
                "rationale": {"type": "string"},
                "assumptions": {"type": "array", "items": {"type": "string"}},
                "uncertainty": {"type": "string"},
                "flags": {"type": "array", "items": {"type": "string"}},
                "contraindications_avoid": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Conditions / situations where this drug should be avoided "
                                   "(allergy class, absolute CIs, major warnings). Always fill.",
                },
                "contraindication_matched": {
                    "type": ["string", "null"],
                    "description": "If patient allergies/conditions match a true CI, the "
                                   "matched reason; else null.",
                },
                "blocked": {
                    "type": "boolean",
                    "description": "true when not prescribable (contraindication, route, toxic).",
                },
                "block_reason": {
                    "type": ["string", "null"],
                    "description": "SAFETY STOP reason when blocked.",
                },
                "citations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"claim": {"type": "string"}, "source": {"type": "string"}},
                    },
                },
            },
            "required": ["mechanism", "grade", "grade_rationale", "rationale", "flags",
                         "contraindications_avoid"],
        },
    },
]


# Keyword args accepted by compute_pediatric_dose (filter model junk).
_COMPUTE_KEYS = frozenset({
    "drug", "weight_kg", "cl_adult_l_h", "vd_adult_l", "fm", "target_metric",
    "age_years", "pma_weeks", "gestational_age_weeks", "postnatal_age_weeks",
    "adult_dose_mg_per_day", "adult_interval_h", "renal_function_fraction",
    "hepatic_function_fraction", "toxic_dose_mg_per_kg_per_day",
    "effective_dose_mg_per_kg_per_day", "route", "oral_bioavailability",
    "routes_allowed",
})


# The clinician's measurements and dosing-weight choice: the case wins over the model's copy.
_CASE_SIZE_KEYS = ("weight_kg", "age_years", "postnatal_age_weeks", "height_cm", "sex",
                   "size_descriptor")


def _assess_edge_cases(args: dict, case: Optional[dict] = None) -> dict:
    try:
        from engine.edge_cases import assess_edge_cases
        model_case = dict(args.get("case") or {})
        if case:   # always the clinician's values, even None: the model may not supply a height
            model_case.update({k: case.get(k) for k in _CASE_SIZE_KEYS})
        return assess_edge_cases(
            model_case,
            args.get("dossier"),
            args.get("engine_result"),
        )
    except Exception as e:
        return {"flags": [], "adjustments": {}, "notes": [], "citations": [], "error": str(e)}


def _dossier_core_pk_ok(dossier: dict | None) -> bool:
    """True when both adult CL and Vd are present (usable for the engine)."""
    if not dossier:
        return False
    return dossier.get("cl_adult_l_h") is not None and dossier.get("vd_adult_l") is not None


def _force_safety_block(rec: dict, reason: str, *, flag_token: str = "SAFETY STOP") -> None:
    """Null doses, grade D, blocked — deterministic submit override."""
    rec["final_dose_mg_per_kg_per_day"] = None
    rec["final_dose_mg_per_day"] = None
    rec["grade"] = "D"
    rec["blocked"] = True
    rec["block_reason"] = reason
    flags = list(rec.get("flags") or [])
    if not any(flag_token in str(f).upper() or reason in str(f) for f in flags):
        flags.insert(0, reason if reason.upper().startswith("SAFETY") else f"SAFETY STOP: {reason}")
    rec["flags"] = flags


def _adult_hi_compute_payload(adult_hi: dict, case: dict) -> dict:
    """Tool-return for adult HI: label dose, never pathways / allometry."""
    blocked = bool(adult_hi.get("blocked"))
    dose = adult_hi.get("adult_dose_mg_per_day")
    dpk = None
    wt = case.get("weight_kg")
    if not blocked and dose is not None and wt not in (None, ""):
        try:
            dpk = round(float(dose) / float(wt), 3)
        except (TypeError, ValueError, ZeroDivisionError):
            dpk = None
    payload = {
        "blocked": blocked,
        "block_reason": adult_hi.get("block_reason"),
        "recommended_dose_mg_per_day": (
            None if blocked or dose is None else round(float(dose), 2)
        ),
        "recommended_dose_mg_per_kg_per_day": None if blocked else dpk,
        "hi_outcome": adult_hi.get("outcome"),
        "hi_outcome_label": adult_hi.get("outcome_label"),
        "allometry_applied": False,
        "grade": None,
    }
    if blocked:
        payload["recommended_dose_mg_per_day"] = None
        payload["recommended_dose_mg_per_kg_per_day"] = None
    return payload


def _load_adult_hi_dossier(case: dict, on_step=None) -> tuple[dict, str, dict]:
    """Cited HI table for adult facade: cache hi_table, else live openFDA extract.

    Does not write a PK-null dossier into the cache (would poison pediatric runs).
    """
    drug = case.get("drug") or ""
    indication = case.get("indication")
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_hit": False, "model": None}
    cached = PK_CACHE.get(drug, indication)
    cached_dossier = (cached or {}).get("dossier") if cached else None
    if cached_dossier:
        usage["cache_hit"] = True
        if on_step:
            on_step("pk_cache hit — reused cited HI table")
        return cached_dossier, "cache", usage
    if on_step:
        on_step("→ retrieve_drug_data — openFDA label lookup (adult HI, no allometry)")
    from engine.hi_table import maybe_extract_hi_table
    from retrieval.retrieval_tools import openfda_label

    label = openfda_label(drug, max_field_chars=8000)
    table = maybe_extract_hi_table(
        label if label.get("found") else {},
        drug=drug,
        indication=indication,
    )
    typical = (table or {}).get("typical_adult_dose_mg_per_day")
    dossier = {
        "hi_table": table,
        "hi_table_pediatric": None,
        "typical_adult_dose_mg_per_day": typical,
        "oral_bioavailability": None,
        "citations": (
            [{"claim": "openFDA hepatic-impairment dosing", "source": table["citation"]}]
            if table and table.get("citation") else []
        ),
    }
    mode = "openfda" if label.get("found") else "unavailable"
    return dossier, mode, usage


def _run_adult_hi_case(case: dict, on_step=None) -> dict:
    """Product path for Adult HI calculator: label lookup, no orchestrator, no A–D."""
    from engine.adult_hi import (
        merge_adult_hi_into_recommendation,
        recommendation_from_adult_hi,
        run_adult_hi_facade,
    )
    from engine.formulation import attach_administration

    trace: list[str] = []
    dossier, source_mode, usage = _load_adult_hi_dossier(case, on_step=on_step)
    if on_step:
        on_step("→ adult_hi_facade — cited label lookup, no allometry")
    result = run_adult_hi_facade(case, dossier, route=case.get("route"))
    rec = recommendation_from_adult_hi(case, result, dossier)
    _apply_organ_function_flags(rec, case, applied_renal_frac=None)
    merge_adult_hi_into_recommendation(rec, result)
    attach_interactions(rec, {}, case)  # label lookup: interactions are not assessed here
    attach_critical_illness(rec, {}, case)  # nor critical illness
    attach_administration(rec, case)
    if on_step:
        label = rec.get("hi_outcome_label") or rec.get("hi_outcome") or "done"
        on_step(f"→ adult HI outcome: {label}")
    return {
        "recommendation": rec,
        "trace": trace,
        "usage": {
            "input_tokens": usage.get("input_tokens") or 0,
            "output_tokens": usage.get("output_tokens") or 0,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "retrieval_input_tokens": 0,
            "retrieval_output_tokens": 0,
            "retrieval_model": None,
            "model": "adult_hi_facade",
            "source_mode": source_mode,
        },
    }


def _is_finite_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _bound(x) -> Optional[float]:
    """A cited mg/kg/day bound as a finite float, or None. Numeric strings are read."""
    if isinstance(x, str):
        try:
            x = float(x)
        except ValueError:
            return None
    return float(x) if _is_finite_number(x) else None


def apply_final_dose_safety_flags(rec: dict, dossier: Optional[dict],
                                  weight_kg: Optional[float] = None) -> dict:
    """Flag a final dose past a cited toxic/effective bound (CLAUDE.md safety-bounds rule).

    The engine checks its own dose; the final dose may be guideline-anchored, so it is
    checked again here, independently of the optional parameter-uncertainty interval.
    Both stated doses are checked: mg/kg/day directly, and mg/day divided by the patient's
    weight (when the weight is a positive finite number). Each bound flags at most once,
    on the dose furthest past it, and a derived value says how it was derived.
    """
    doses = []   # (mg/kg/day, how it reads in the flag)
    dpk = rec.get("final_dose_mg_per_kg_per_day")
    if _is_finite_number(dpk):
        doses.append((dpk, f"{dpk:g} mg/kg/day"))
    per_day = rec.get("final_dose_mg_per_day")
    if _is_finite_number(per_day) and _is_finite_number(weight_kg) and weight_kg > 0:
        derived = per_day / weight_kg
        doses.append((derived, f"{per_day:g} mg/day for {weight_kg:g} kg (= {derived:.3g} mg/kg/day)"))
    dossier = dossier or {}
    toxic = _bound(dossier.get("toxic_dose_mg_per_kg_per_day"))
    effective = _bound(dossier.get("effective_dose_mg_per_kg_per_day"))
    flags = list(rec.get("flags") or [])
    stated = rec.get("final_dose_mg_per_kg_per_day") is not None or per_day is not None
    if not doses and stated and (toxic is not None or effective is not None):
        flags.append("NOT CHECKED AGAINST SAFETY BOUNDS: the final dose could not be expressed "
                     "in mg/kg/day, so it was not compared with the cited thresholds.")
    if doses and toxic is not None:
        value, text = max(doses, key=lambda d: d[0])
        if value > toxic:
            flags.append(f"ABOVE TOXIC THRESHOLD: recommended {text} exceeds the cited "
                         f"toxic threshold {toxic:g} mg/kg/day.")
    if doses and effective is not None:
        value, text = min(doses, key=lambda d: d[0])
        if value < effective:
            flags.append(f"BELOW EFFECTIVE THRESHOLD: recommended {text} is below the cited "
                         f"effective threshold {effective:g} mg/kg/day.")
    rec["flags"] = flags
    return rec


def _dose_withheld(rec: dict) -> bool:
    """No final mg/kg/day to put an interval around: blocked, or titration / M-M drugs.

    attach_body_size uses _has_final_dose on purpose: a mg/day-only dose still names its weight.
    """
    return bool(rec.get("blocked")) or rec.get("final_dose_mg_per_kg_per_day") is None


def _has_final_dose(rec: dict) -> bool:
    """A prescribable final dose in either unit (mg/kg/day or mg/day only)."""
    return not rec.get("blocked") and (rec.get("final_dose_mg_per_kg_per_day") is not None
                                       or rec.get("final_dose_mg_per_day") is not None)


def attach_parameter_uncertainty(rec: dict, state: dict) -> dict:
    """Attach the engine's 90% parameter-uncertainty interval to a prescribable recommendation.

    Model-independent: the interval comes from the last successful engine call. It describes
    the PK-extrapolated engine dose (maturation-parameter uncertainty only), not a
    guideline-anchored final dose, and it is dropped whenever the recommendation withholds a
    dose (blocked, or no final mg/kg/day such as titration or Michaelis–Menten drugs).
    """
    pu = state.get("last_parameter_uncertainty")
    rec["parameter_uncertainty"] = None if (_dose_withheld(rec) or not pu) else pu
    return rec


def attach_body_size(rec: dict, state: dict, case: Optional[dict] = None) -> dict:
    """Body size on the recommendation, deterministically (not left to the model).

    Obesity by BMI-for-age percentile (when height and sex allow it) adds its flag and its
    CDC / Barlow citations. When the clinician chose a descriptor and the dose is prescribable,
    the descriptor, the weight used and TBW go on rec["body_size"], a flag says them in words,
    each method citation joins rec["citations"], and a dose above the TBW dose keeps its engine
    warning as a flag.
    """
    from engine.edge_cases import percentile_obesity, without_dosing_weight
    flags = list(rec.get("flags") or [])
    cites = list(rec.get("citations") or [])

    def cite(claim: str, source: str) -> None:
        if not any(c.get("source") == source for c in cites if isinstance(c, dict)):
            cites.append({"claim": claim, "source": source})

    dose_given = _has_final_dose(rec)
    if not dose_given:   # no dose, so no flag may say what one was built on
        flags = [without_dosing_weight(f) if isinstance(f, str) and f.startswith("OBESITY")
                 else f for f in flags]
    try:
        obesity = percentile_obesity(case, dose_given=dose_given) if case else None
    except Exception:   # optional context: never lose the recommendation over it
        obesity = None
    if obesity:
        flag, sources = obesity
        # One percentile flag: the deterministic one replaces any copy the model merged in.
        flags = [f for f in flags if not (isinstance(f, str) and f.startswith("OBESITY: BMI "))]
        flags.append(flag)
        for c in sources:
            cite("Obesity by BMI-for-age percentile", c)
    if flags or "flags" in rec:
        rec["flags"] = flags
    if cites:
        rec["citations"] = cites
    size = state.get("last_body_size")
    if not size or not dose_given:   # a mg/day-only final dose still names its weight
        return rec
    rec["body_size"] = {k: v for k, v in size.items() if k != "warnings"}
    if size["descriptor"] == "tbw":
        flags.append(f"DOSING WEIGHT: the engine dose is built on total body weight "
                     f"{size['total_body_weight_kg']:g} kg (the default).")
    else:
        flags.append(
            f"DOSING WEIGHT: the engine dose is built on {size['label'].lower()} "
            f"{size['dosing_weight_kg']:g} kg (total body weight "
            f"{size['total_body_weight_kg']:g} kg), as chosen by the clinician; mg/kg figures "
            "are per kg total body weight. A guideline-anchored final dose may use another "
            "weight: check which one it states.")
    flags.extend(w for w in size["warnings"] if w not in flags)
    for c in size["citations"]:
        cite(f"{size['label']} formula", c)
    cite("Choice of size descriptor in obese children", CITE_DESCRIPTOR_CHOICE)
    rec["flags"], rec["citations"] = flags, cites
    return rec


_TARGET_TOOL_KEYS = tuple(next(t for t in TOOLS if t["name"] == "compute_target_regimen")
                          ["input_schema"]["properties"])
_CONCORDANCE_BAND = (0.67, 1.5)


def _target_regimen_for(state: dict, args: dict) -> dict:
    """Run the target-concentration solver on the last prescribable engine case."""
    engine_case = state.get("last_compute_case")
    if not engine_case:
        return {"error": "Call compute_pediatric_dose successfully first: the target regimen "
                         "uses its predicted clearance and volume."}
    opts = {k: args[k] for k in _TARGET_TOOL_KEYS if args.get(k) is not None}
    if any(k.startswith("vd_") for k in args):
        # Cite-or-abstain: a model-chosen volume cannot be tied reliably to a retrieved source,
        # so the regimen uses the engine's adult-scaled Vd and flags it for peak targets.
        return {"error": "A pediatric volume cannot be supplied here: the regimen uses the "
                         "engine's adult-scaled volume (flagged as likely too low for a peak "
                         "target). Anchor to the guideline dose and recommend TDM instead."}
    try:
        out = target_concentration_regimen(dict(engine_case), opts.pop("target_id", None),
                                           n_draws=INTERACTIVE_DRAWS, **opts)
    except Exception as e:  # a tool error goes back to the model; it must never end the run
        return {"error": f"{type(e).__name__}: {e}"}
    state["last_target_regimen"] = out
    return out


def _build_target_regimen(state: dict):
    """compute_target_regimen tool handler (cite-or-abstain lives in the engine module)."""
    return lambda args: _target_regimen_for(state, args or {})


def attach_target_regimen(rec: dict, state: dict) -> dict:
    """Attach the target-concentration regimen to a prescribable recommendation.

    Uses the model's own compute_target_regimen result when there is one, else the default
    target for the drug and age, so a drug with a cited window always shows it. Dropped on a
    blocked or grade-D recommendation and for drugs without a cited window; a regimen that is
    itself a SAFETY STOP is kept so its reason is shown. A regimen outside the 0.67–1.5×
    concordance band of the recommended dose is flagged.
    """
    reg = None
    if not rec.get("blocked") and str(rec.get("grade") or "").upper() != "D":
        reg = state.get("last_target_regimen")
        if reg is None and state.get("last_compute_case"):
            reg = _target_regimen_for(state, {})
        if not reg or "error" in reg or not (reg.get("available") or reg.get("blocked")):
            reg = None
    final = rec.get("final_dose_mg_per_kg_per_day")
    weight = (state.get("last_compute_case") or {}).get("weight_kg")
    per_day = rec.get("final_dose_mg_per_day")
    if not (_is_finite_number(final) and final > 0) and _is_finite_number(per_day) \
            and _is_finite_number(weight) and weight > 0:
        final = per_day / weight
    if reg and reg.get("regimen") and _is_finite_number(final) and final > 0:
        reg = dict(reg, **{k: [w for w in reg.get(k) or [] if not w.startswith("DISCORDANT")]
                           for k in ("warnings", "alerts")})
        ratio = reg["regimen"]["daily_dose_mg_per_kg"] / final
        if not (_CONCORDANCE_BAND[0] <= ratio <= _CONCORDANCE_BAND[1]):
            flag = (f"DISCORDANT with the recommended dose: the target regimen gives "
                    f"{reg['regimen']['daily_dose_mg_per_kg']:.1f} mg/kg/day, {ratio:.2f}× the "
                    f"recommended {final:.3g} mg/kg/day (outside 0.67–1.5×). Check which one the "
                    "evidence supports.")
            add_alert(reg, flag, first=True)
    rec["target_regimen"] = reg
    return rec


UNASSESSED_COMEDICATIONS_FLAG = (
    "CO-MEDICATIONS NOT ASSESSED ({meds}): no engine calculation ran for this recommendation, so "
    "drug interactions were not checked. This is not evidence of safety."
)
GUIDELINE_EXCLUDES_INTERACTION_FLAG = (
    "GUIDELINE DOSES DO NOT INCLUDE THIS INTERACTION: the engine dose is adjusted for the "
    "co-medications; a guideline or label dose is not. Predicted AUC ratio {ratio} applies to "
    "any dose given alongside them."
)


def attach_interactions(rec: dict, state: dict, case: dict) -> dict:
    """Attach the co-medication report to the recommendation (model-independent).

    Only when the case lists co-medications, so other outputs are unchanged. Co-medications
    are never dropped silently: with no engine report (no compute ran, or it failed, or the
    adult-HI calculator) they are flagged as not assessed. On a prescribable recommendation
    the report's alerts and flags join its flags and the grade is capped at B; a blocked or
    grade-D one keeps the report but gets no dose advice.
    """
    meds = case.get("comedications")
    if not meds:
        return rec
    report = state.get("last_interactions")
    rec["interactions"] = report
    flags = list(rec.get("flags") or [])
    if not report:
        flags.append(UNASSESSED_COMEDICATIONS_FLAG.format(meds=", ".join(meds)))
    elif not rec.get("blocked") and str(rec.get("grade") or "").upper() != "D":
        extra = list(report["alerts"]) + list(report["flags"])
        if report["pathway_modifiers"] and report.get("auc_ratio") is not None:
            extra.append(GUIDELINE_EXCLUDES_INTERACTION_FLAG.format(
                ratio=f"{report['auc_ratio']:.2f}"))
        flags += [f for f in extra if f not in flags]
        if report.get("grade_cap"):
            cap_grade(rec, report["grade_cap"], report["grade_cap_reason"])
    rec["flags"] = flags
    return rec


UNASSESSED_CRITICAL_ILLNESS_FLAG = (
    "CRITICAL ILLNESS NOT ASSESSED ({states}): no engine calculation ran for this "
    "recommendation, so the dose was not checked against a population model. Use TDM."
)


def _critical_states(case: dict) -> list[str]:
    states = [name for key, name in (("ecmo", "ECMO"),
                                     ("therapeutic_hypothermia", "therapeutic hypothermia"))
              if case.get(key)]
    if case.get("measured_crcl_ml_min_1_73m2"):
        states.append("measured creatinine clearance")
    return states


def attach_critical_illness(rec: dict, state: dict, case: dict) -> dict:
    """Attach the critical-illness report (model-independent), like attach_interactions.

    Only when the case sets a critical-illness input, so other outputs are unchanged. With no
    engine report the states are flagged as not assessed and the grade capped at C. On a
    prescribable recommendation the report's alerts and flags join its flags and its grade cap
    applies; a blocked or grade-D one keeps the report but gets no dose advice.
    """
    states = _critical_states(case)
    if not states:
        return rec
    report = state.get("last_critical_illness")
    rec["critical_illness"] = report
    flags = list(rec.get("flags") or [])
    blocked = rec.get("blocked") or str(rec.get("grade") or "").upper() == "D"
    if report is None and not (case.get("ecmo") or case.get("therapeutic_hypothermia")):
        rec["flags"] = flags     # measured CrCl without ARC: the renal flag already says why
        return rec
    if report is None:
        flags.append(UNASSESSED_CRITICAL_ILLNESS_FLAG.format(states=", ".join(states)))
        cap_grade(rec, "C", "critical illness not assessed")
    elif not blocked:
        flags += [f for f in list(report["alerts"]) + list(report["flags"]) if f not in flags]
        if report.get("grade_cap"):
            cap_grade(rec, report["grade_cap"], report["grade_cap_reason"])
    rec["flags"] = flags
    return rec


def _build_compute(case: dict, state: dict):
    """Return a compute_pediatric_dose tool handler closed over case + retrieval state.

    Injects authoritative organ fractions / route / safety bounds from the case and
    last dossier so the model cannot omit renal OF or invent PK after abstention.
    Dossier CL/Vd/fm/F/toxic/effective always win when present (not fill-if-omitted).
    """
    def _compute(args: dict) -> dict:
        # Live-or-abstain: refuse pediatric compute without core PK. Adult HI is
        # label lookup and does not need CL/Vd.
        state["last_parameter_uncertainty"] = None  # only the latest successful engine call counts
        state["last_body_size"] = None
        state["last_compute_case"] = None
        state["last_target_regimen"] = None
        state["last_interactions"] = None
        state["last_critical_illness"] = None
        try:
            from engine.child_pugh import resolve_calculator_mode as _mode
            try:
                _facade = _mode(case)
            except ValueError:
                _facade = "pediatric"
            renal_stop = (case.get("renal_assessment") or {}).get("safety_stop")
            if renal_stop:
                reason = " ".join(case["renal_assessment"].get("notes") or []) or (
                    "SAFETY STOP — implausible serum creatinine.")
                state["blocked_reason"] = reason   # a property of the case: sticky, unlike PK
                return {
                    "error": reason, "blocked": True, "block_reason": reason,
                    "recommended_dose_mg_per_day": None,
                    "recommended_dose_mg_per_kg_per_day": None,
                }
            if _facade != "adult_hi" and (state.get("pk_block_reason") or not state.get("pk_ok")):
                reason = state.get("pk_block_reason") or (
                    "SAFETY STOP — no cited adult PK retrieved; call retrieve_drug_data "
                    "successfully before compute (cite-or-abstain)."
                )
                return {
                    "error": reason,
                    "blocked": True,
                    "block_reason": reason,
                    "recommended_dose_mg_per_day": None,
                    "recommended_dose_mg_per_kg_per_day": None,
                }
            # Keep explicit nulls for oral_bioavailability (unknown F must reach the engine).
            merged: dict = {}
            for k, v in (args or {}).items():
                if k not in _COMPUTE_KEYS:
                    continue
                if v is None and k != "oral_bioavailability":
                    continue
                merged[k] = v
            # Authoritative organ function from normalized case (not model defaults).
            if case.get("renal_function_fraction") is not None:
                merged["renal_function_fraction"] = case["renal_function_fraction"]
            if case.get("hepatic_function_fraction") is not None:
                merged["hepatic_function_fraction"] = case["hepatic_function_fraction"]
            # Prefer case route when model omits it.
            if "route" not in merged and case.get("route"):
                merged["route"] = case["route"]
            # The patient's weight and ages come from the case only: the model may not rewrite
            # the weight (a dosing weight is the clinician's choice, below) or supply a PMA/GA the
            # case lacks, which would displace the patient's ages or hide the "assumed TERM" flag.
            merged.pop("assume_term", None)  # the engine's default; the model may not hide it
            for k in ("weight_kg", "age_years", "pma_weeks", "gestational_age_weeks",
                      "postnatal_age_weeks"):
                merged.pop(k, None)
                if case.get(k) is not None:
                    merged[k] = case[k]
            # Dosing weight (#14): the clinician's descriptor comes from the case only. The model
            # cannot pass one (not in _COMPUTE_KEYS); with none chosen the dose is on TBW.
            merged.update(size_kwargs(case))
            if "drug" not in merged and case.get("drug"):
                merged["drug"] = case["drug"]
            dossier = state.get("last_dossier") or {}
            # Prefer retrieved adult dose when model omits it.
            if "adult_dose_mg_per_day" not in merged and dossier.get("typical_adult_dose_mg_per_day") is not None:
                merged["adult_dose_mg_per_day"] = dossier["typical_adult_dose_mg_per_day"]
            # Authoritative dossier fields — always override model invention when present.
            if dossier.get("cl_adult_l_h") is not None:
                merged["cl_adult_l_h"] = dossier["cl_adult_l_h"]
            if dossier.get("vd_adult_l") is not None:
                merged["vd_adult_l"] = dossier["vd_adult_l"]
            if dossier.get("fm"):
                merged["fm"] = dossier["fm"]
            if dossier.get("target_metric"):
                merged["target_metric"] = dossier["target_metric"]
            for k in ("toxic_dose_mg_per_kg_per_day", "effective_dose_mg_per_kg_per_day",
                      "oral_bioavailability"):
                if k in dossier and dossier[k] is not None:
                    merged[k] = dossier[k]
            # Pediatric HI facade (#5): bake cited HI into adult dose, then allometry.
            # Adult HI facade (#6): label lookup only — never call the engine.
            from engine.child_pugh import resolve_calculator_mode
            from engine.adult_hi import run_adult_hi_facade
            from engine.pediatric_hi import run_pediatric_hi_facade

            try:
                mode = resolve_calculator_mode(case)
            except ValueError:
                mode = "pediatric"
            if mode == "adult_hi":
                adult_hi = run_adult_hi_facade(
                    case,
                    dossier,
                    route=merged.get("route") or case.get("route"),
                )
                state["last_adult_hi"] = adult_hi
                state["last_hi_resolution"] = adult_hi.get("resolution")
                return _adult_hi_compute_payload(adult_hi, case)

            ped_hi = run_pediatric_hi_facade(
                case,
                dossier,
                fm=merged.get("fm") or dossier.get("fm") or {},
                route=merged.get("route") or case.get("route"),
            )
            state["last_pediatric_hi"] = ped_hi
            if ped_hi.get("entered"):
                merged["hepatic_function_fraction"] = 1.0
                state["last_hi_resolution"] = ped_hi.get("resolution")
                if ped_hi.get("blocked"):
                    reason = ped_hi.get("block_reason") or (
                        "SAFETY STOP — no cited applicable hepatic-impairment adjustment; abstain."
                    )
                    state["blocked_reason"] = reason
                    return {
                        "blocked": True,
                        "block_reason": reason,
                        "recommended_dose_mg_per_day": None,
                        "recommended_dose_mg_per_kg_per_day": None,
                    }
                if ped_hi.get("adult_dose_mg_per_day") is not None:
                    merged["adult_dose_mg_per_day"] = ped_hi["adult_dose_mg_per_day"]
            # Oral + unknown F: pass None so the engine hard-stops (do not invent F=1.0).
            route = (merged.get("route") or case.get("route") or "iv").lower()
            if route == "oral" and "oral_bioavailability" not in merged:
                merged["oral_bioavailability"] = None

            state["last_compute_renal_frac"] = merged.get(
                "renal_function_fraction", case.get("renal_function_fraction", 1.0)
            )
            # Co-medications come from the case only; the model can neither add nor drop
            # them, nor pass modifiers (pathway_modifiers is not in _COMPUTE_KEYS).
            interactions = assess_interactions(case.get("comedications"), **merged)
            state["last_interactions"] = interactions
            if interactions and interactions["pathway_modifiers"]:
                merged["pathway_modifiers"] = interactions["pathway_modifiers"]
            # Critical illness comes from the case only (#17): the model can neither switch the
            # states nor pass a population model (neither is in _COMPUTE_KEYS).
            critical = assess_critical_illness(
                ecmo=bool(case.get("ecmo")),
                therapeutic_hypothermia=bool(case.get("therapeutic_hypothermia")),
                serum_creatinine_mg_dl=case.get("serum_creatinine_mg_dl"),
                renal=case.get("renal_assessment"), dossier=dossier,
                **dict(merged, drug=case.get("drug") or merged.get("drug"),
                       route=case.get("route") or merged.get("route") or "iv"))
            state["last_critical_illness"] = critical
            if critical and critical["population_model"]:
                merged["population_model"] = critical["population_model"]
                if interactions is not None:   # its doses must describe the model's dose
                    interactions = assess_interactions(case.get("comedications"), **merged)
                    state["last_interactions"] = interactions
            r = compute_pediatric_dose(**merged)
            out = result_to_dict(r)
            if interactions is not None:
                out["interactions"] = interactions
            if critical is not None:
                check_against_paper(critical, out)
                out["critical_illness"] = critical
            if case.get("size_descriptor") is not None:
                out["body_size"] = body_size_payload(
                    r.body_size, lambda: size_descriptor_comparison(**merged))
            if out.get("blocked"):
                state["blocked_reason"] = out.get("block_reason") or "not prescribable"
            else:
                # Seeded Monte Carlo over the published TM50/Hill CIs (engine/uncertainty.py).
                # Optional context: a failure here must never discard a valid engine dose.
                try:
                    pu = interaction_uncertainty(
                        dose_uncertainty_interval(n_draws=INTERACTIVE_DRAWS, **merged),
                        interactions)
                except Exception:
                    pu = None
                out["parameter_uncertainty"] = pu
                state["last_parameter_uncertainty"] = pu
                if "body_size" in out:   # only a prescribable engine dose names its weight
                    state["last_body_size"] = {**out["body_size"], "warnings": [
                        w for w in r.warnings if w.startswith(ABOVE_TBW_WARNING)]}
                state["last_compute_case"] = dict(merged)
                # Successful non-blocked compute clears a prior engine latch only if
                # this run is prescribable (PK-not-ready never latched blocked_reason).
                state["blocked_reason"] = None
            return out
        except Exception as e:
            return {"error": str(e)}

    return _compute


def _normalize_case(case: dict) -> dict:
    """Map UI inputs to engine organ fractions; copy so we do not mutate caller.

    Renal: derive the organ-function modifier from labs (bedside Schwartz eGFR from
    serum creatinine + height). If labs are absent we apply NO reduction (fraction
    1.0) and rely on a data-gap flag — never a silent flat 0.5.
    Hepatic: no automatic clearance reduction; adjustment is drug-specific and is
    surfaced as a note (see _organ_function_flags). Child-Pugh class may be entered
    or calculated from labs (bilirubin, albumin, INR ± ascites/encephalopathy).
    """
    c = dict(case)
    from engine.child_pugh import resolve_calculator_mode

    try:
        c["calculator_mode"] = resolve_calculator_mode(c)
    except ValueError:
        c["calculator_mode"] = str(c.get("calculator_mode") or "").strip().lower() or "pediatric"
    if c["calculator_mode"] == "adult_hi":
        c["hepatic_impairment"] = True
    # postnatal days → weeks for engine if provided
    if c.get("postnatal_age_weeks") in (None, ""):
        pna = postnatal_weeks_from_case(c)
        if pna is not None:
            c["postnatal_age_weeks"] = pna
    # Always assessed, so a supplied fraction cannot bypass the creatinine safety stop. A
    # usable supplied fraction is flagged as supplied beside the labs; when the creatinine
    # estimate is lower, the lower one is used (conservative starting dose).
    renal = renal_assessment_for_case(c)
    if renal is not None:
        c["renal_assessment"] = renal_to_dict(renal)
        c["estimated_gfr_ml_min_1_73m2"] = renal.egfr_ml_min_1_73m2
    supplied, input_note = _supplied_renal_fraction(c.pop("renal_function_fraction", None))
    if input_note:
        c["renal_fraction_input_note"] = input_note
    lab_frac = renal.renal_function_fraction if renal else 1.0
    if supplied:
        c["renal_function_fraction_supplied"] = supplied
        estimated = renal is not None and renal.status in ("estimated", "augmented")
        c["renal_function_fraction"] = min(supplied, lab_frac) if estimated else supplied
    else:
        c["renal_function_fraction"] = lab_frac
    if "hepatic_function_fraction" not in c:
        c["hepatic_function_fraction"] = 1.0  # drug-specific; note instead of flat modifier
    # Child-Pugh: calculate from labs when present, else keep entered A/B/C
    try:
        from engine.child_pugh import resolve_child_pugh
        cp_patch = resolve_child_pugh(c)
        c.update(cp_patch)
    except Exception:
        pass
    # Normalize allergies/conditions to clean string lists
    for key in ("allergies", "conditions"):
        raw = c.get(key)
        if raw is None:
            c[key] = []
        elif isinstance(raw, str):
            c[key] = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
        elif isinstance(raw, list):
            c[key] = [str(x).strip() for x in raw if str(x).strip()]
        else:
            c[key] = []
    # Co-medications: a clean list, or no key at all (so a case without them is unchanged).
    meds = c.pop("comedications", None)
    meds = [str(x).strip() for x in meds if str(x).strip()] if isinstance(meds, list) else []
    if meds:
        c["comedications"] = meds
    # Same-drug allergy token overlap → deterministic submit hard-stop (not model-optional).
    try:
        from engine.child_pugh import allergy_tokens_overlap
        hits = allergy_tokens_overlap(c.get("allergies"), c.get("drug") or "")
        if hits:
            c["allergy_name_overlap_hint"] = hits
    except Exception:
        pass
    return c


def _organ_function_flags(case: dict, applied_renal_frac: float | None = None) -> list[str]:
    """Deterministic renal/hepatic-impairment flags built from the normalized case.

    Authoritative and model-independent: run_case injects these at submit time so the
    graded output always reflects what the engine actually did with organ function.
    `applied_renal_frac` is the fraction actually passed into the last compute (if any).
    """
    flags: list[str] = []
    renal = case.get("renal_assessment")
    supplied = case.get("renal_function_fraction_supplied")
    if renal and (renal.get("safety_stop") or not supplied):
        flags.append(_renal_flag(renal, applied_renal_frac))
    elif supplied and (renal or renal_reduction_applied(supplied)):
        flags.append(_supplied_renal_flag(case, supplied, renal, applied_renal_frac))
    elif case.get("renal_impairment"):
        flags.append(
            "RENAL impairment flagged but serum creatinine and/or height were not provided — "
            "GFR was NOT estimated and NO clearance reduction was applied. Provide height + "
            "serum creatinine for a Schwartz-based estimate; reassess interval and TDM."
        )
    if case.get("renal_fraction_input_note"):
        flags.append(case["renal_fraction_input_note"])
    if case.get("hepatic_impairment"):
        cp = case.get("child_pugh")
        src = case.get("child_pugh_source")
        score = case.get("child_pugh_score")
        if cp:
            src_txt = ""
            if src == "calculated" and score is not None:
                src_txt = f" (calculated score {score})"
            elif src == "entered":
                src_txt = " (entered)"
            cp_txt = f"Child-Pugh {str(cp).upper()}{src_txt} noted; "
        else:
            cp_txt = ""
        if case.get("child_pugh_calc_skipped"):
            then = ("The clinician-entered class was used." if cp
                    else "A clinician-entered class is needed.")
            flags.append(f"HEPATIC impairment: {case['child_pugh_calc_skipped']} {then}")
        flags.append(
            f"HEPATIC impairment: {cp_txt}dose adjustment is DRUG-SPECIFIC (depends on the drug's "
            "hepatic extraction ratio and metabolic pathway). No automatic clearance reduction was "
            "applied — consult a drug-specific hepatic-impairment reference; further research required."
        )
        age = case.get("age_years")
        try:
            if cp and age is not None and float(age) < 18:
                from engine.child_pugh import CHILD_PUGH_ON_CHILD_FLAG
                flags.append(CHILD_PUGH_ON_CHILD_FLAG)
        except (TypeError, ValueError):
            pass
    return flags


def _supplied_renal_fraction(raw) -> tuple[Optional[float], Optional[str]]:
    """A supplied renal fraction made safe to use, and a note when it was changed or ignored.

    Never above 1 (the starting dose is never raised for kidney function), never below the
    engine floor; blank means not supplied; anything else unusable is ignored, with a note.
    """
    if raw is None or raw == "":
        return None, None
    value = None if isinstance(raw, bool) else non_negative(raw)
    if value is None:
        return None, (f"RENAL function: the renal fraction supplied with the case ({raw!r}) "
                      "was ignored because it is not a number from 0 to 1.")
    if value > 1.0:
        return 1.0, (f"RENAL function: the supplied renal fraction {value:g} was capped at "
                     "1.0; the starting dose is never raised for kidney function.")
    if value < OF_FLOOR:
        return OF_FLOOR, (f"RENAL function: the supplied renal fraction {value:g} was raised "
                          f"to the engine floor of {OF_FLOOR:g}. Severe impairment or "
                          "dialysis needs a specialist regimen; dose by TDM.")
    return value, None


def _supplied_renal_flag(case: dict, supplied: float, renal: dict | None,
                         applied_renal_frac: float | None) -> str:
    """RENAL flag when the case supplied its own renal fraction, set beside the labs."""
    frac = applied_renal_frac if applied_renal_frac is not None else case["renal_function_fraction"]
    head = f"RENAL function: renal clearance scaled to {float(frac):.2f}x"
    tail = " Reassess interval and TDM."
    if not renal:
        return f"{head} (fraction supplied with the case, not estimated from labs).{tail}"
    notes = " ".join(renal.get("notes") or [])
    if renal.get("status") == "augmented":
        return (f"{head} (fraction supplied with the case, lower than the measured-clearance "
                f"estimate of {renal['renal_function_fraction']:.2f}x, so the lower was used; "
                f"check which is right). {notes}{tail}")
    if renal.get("status") != "estimated":
        return (f"{head} (fraction supplied with the case). The creatinine estimate abstained: "
                f"{notes}{tail}")
    lab = renal["renal_function_fraction"]
    egfr = f"eGFR ~{renal['egfr_ml_min_1_73m2']:.0f} mL/min/1.73m^2 by {renal['equation']}"
    if lab < supplied - 0.05:
        why = (f"the creatinine estimate, {lab:.2f}x ({egfr}), is lower than the fraction "
               f"supplied with the case, {supplied:.2f}x, so the lower was used (conservative "
               "starting dose); check which is right.")
    elif lab > supplied + 0.05:
        why = (f"fraction supplied with the case; the creatinine estimate gives {lab:.2f}x "
               f"({egfr}); check which is right.")
    else:
        why = f"fraction supplied with the case; the creatinine estimate agrees ({egfr})."
    return f"{head}: {why} {notes}".rstrip() + tail


def _renal_flag(renal: dict, applied_renal_frac: float | None = None) -> str:
    """One deterministic RENAL flag from the engine's RenalAssessment (as a dict)."""
    notes = " ".join(renal.get("notes") or [])
    if renal.get("status") != "estimated":
        return f"RENAL function: {notes}".strip()
    frac = applied_renal_frac if applied_renal_frac is not None else renal["renal_function_fraction"]
    return (
        f"RENAL function: eGFR ~{renal['egfr_ml_min_1_73m2']:.0f} mL/min/1.73m^2 "
        f"({renal['equation']}) = ~{renal['gfr_ml_min']:.1f} mL/min vs ~"
        f"{renal['expected_gfr_ml_min']:.1f} mL/min expected for this weight and age "
        f"(Rhodin 2009) → renal clearance scaled to {float(frac):.2f}x. "
        "Cockcroft-Gault (adult) is not used. Reassess interval and TDM for renally cleared / "
        f"narrow-TI drugs. {notes}"
    ).strip()


def _apply_organ_function_flags(
    rec: dict, case: dict, applied_renal_frac: float | None = None,
) -> None:
    """Replace any renal/hepatic-impairment flags with the authoritative deterministic ones."""
    kept = [
        f for f in (rec.get("flags") or [])
        if not str(f).startswith(("RENAL impairment", "RENAL function", "HEPATIC impairment"))
    ]
    kept.extend(_organ_function_flags(case, applied_renal_frac=applied_renal_frac))
    rec["flags"] = kept


def run_case(case: dict, on_step=None, max_turns: int = 12) -> dict:
    """Run one dosing case end-to-end."""
    case = _normalize_case(case)
    from engine.child_pugh import hi_gate_error

    mode = case["calculator_mode"]  # resolved by _normalize_case
    gate = hi_gate_error(case)
    if not gate and mode != "adult_hi":
        gate = age_refusal(resolve_case_ages(case))  # the engine would refuse anyway
    renal = case.get("renal_assessment") or {}
    if not gate and renal.get("safety_stop"):
        gate = " ".join(renal.get("notes") or [])
    if gate:
        if on_step:
            on_step(gate)
        return {"error": gate, "recommendation": None}
    if mode == "adult_hi":
        return _run_adult_hi_case(case, on_step=on_step)
    client = Anthropic()
    user_msg = (
        "Dose this case. Follow your pipeline and finish with submit_recommendation.\n\n"
        f"Case: {json.dumps(case)}"
    )
    trace: list[str] = []
    in_tok = out_tok = cache_read = cache_write = 0
    retr_in = retr_out = 0
    # Deterministic safety state shared with tool handlers (not model-trust).
    state: dict = {
        "blocked_reason": None,   # engine / route / toxic hard-stop
        "pk_ok": False,           # True after live/cache dossier with CL+Vd
        "pk_block_reason": None,  # sticky when retrieval unavailable / null PK
        "last_dossier": None,
        "last_compute_renal_frac": case.get("renal_function_fraction"),
    }
    # Prefetch shared PK cache so a repeat drug skips the retrieval subagent.
    cached = PK_CACHE.get(case.get("drug") or "", case.get("indication"))
    cached_dossier = (cached or {}).get("dossier") if cached else None
    if cached_dossier and _dossier_core_pk_ok(cached_dossier):
        state["pk_ok"] = True
        state["pk_block_reason"] = None
        state["last_dossier"] = cached_dossier
        user_msg += (
            "\n\nPK dossier already retrieved (source_mode=cache). "
            "Do NOT call retrieve_drug_data unless this dossier is missing CL or Vd. "
            "Use it for compute_pediatric_dose.\n"
            + json.dumps(cached_dossier, default=str)[:4000]
        )
        if on_step:
            on_step("pk_cache hit — skipped live retrieval")
        trace.append("pk_cache hit — skipped live retrieval")
    messages = [{"role": "user", "content": user_msg}]
    local_tools = {
        "compute_pediatric_dose": _build_compute(case, state),
        "compute_target_regimen": _build_target_regimen(state),
        "load_skill": lambda a: load_skill(a.get("name", "")),
        "assess_edge_cases": lambda a: _assess_edge_cases(a, case),
    }

    for _ in range(max_turns):
        resp = client.messages.create(
            model=ORCHESTRATOR_MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            tools=TOOLS,
            messages=messages,
            cache_control={"type": "ephemeral"},
        )
        in_tok += resp.usage.input_tokens
        out_tok += resp.usage.output_tokens
        cache_read += getattr(resp.usage, "cache_read_input_tokens", 0) or 0
        cache_write += getattr(resp.usage, "cache_creation_input_tokens", 0) or 0

        tool_uses = []
        for block in resp.content:
            if block.type == "text" and block.text.strip():
                trace.append(block.text.strip())
                if on_step:
                    on_step(block.text.strip())
            elif block.type == "tool_use":
                tool_uses.append(block)
            elif block.type == "server_tool_use" and getattr(block, "name", "") == "web_search":
                q = ""
                if isinstance(getattr(block, "input", None), dict):
                    q = block.input.get("query", "")
                if on_step:
                    on_step(f"→ web_search — finding pediatric guideline{(': ' + q) if q else ' …'}")

        messages.append({"role": "assistant", "content": resp.content})

        if resp.stop_reason != "tool_use":
            break

        tool_results = []
        for tu in tool_uses:
            if tu.name == "submit_recommendation":
                rec = dict(tu.input) if tu.input else {}
                from engine.child_pugh import resolve_calculator_mode as _rmode_early
                try:
                    _facade_early = _rmode_early(case)
                except ValueError:
                    _facade_early = "pediatric"
                # 1) PK cite-or-abstain: never allow a pediatric dose without retrieval.
                # Adult HI is a label lookup and does not need CL/Vd.
                if _facade_early != "adult_hi" and (
                    state.get("pk_block_reason") or not state.get("pk_ok")
                ):
                    reason = state.get("pk_block_reason") or (
                        "SAFETY STOP — adult PK was not retrieved (or was null); "
                        "abstain, do not invent numbers (grade D)."
                    )
                    _force_safety_block(rec, reason)
                # 2) Engine hard stop (route / toxic / empty fm / …).
                if state.get("blocked_reason"):
                    _force_safety_block(rec, state["blocked_reason"])
                # 3) Deterministic same-drug allergy hard-stop (token overlap).
                allergy_hits = case.get("allergy_name_overlap_hint") or []
                if allergy_hits:
                    hits_txt = ", ".join(str(h) for h in allergy_hits)
                    reason = (
                        f"SAFETY STOP — CONTRAINDICATED: allergy matches drug name "
                        f"({hits_txt})."
                    )
                    _force_safety_block(rec, reason, flag_token="CONTRAINDICATED")
                    rec["contraindication_matched"] = rec.get("contraindication_matched") or hits_txt
                # 4) Model-reported contraindication hard-stop.
                matched = rec.get("contraindication_matched")
                matched_s = str(matched).strip() if matched is not None else ""
                br = str(rec.get("block_reason") or "")
                ci_hit = bool(matched_s) or "CONTRAINDICATED" in br.upper()
                if ci_hit:
                    reason = br if "CONTRAINDICATED" in br.upper() else (
                        f"SAFETY STOP — CONTRAINDICATED: {matched_s or br or 'patient matches a listed contraindication'}"
                    )
                    if not reason.upper().startswith("SAFETY"):
                        reason = f"SAFETY STOP — CONTRAINDICATED: {reason}"
                    _force_safety_block(rec, reason, flag_token="CONTRAINDICATED")
                # Ensure avoid-list is always a list (even if model omitted)
                avoid = rec.get("contraindications_avoid")
                if not isinstance(avoid, list):
                    rec["contraindications_avoid"] = []
                # Authoritative renal/hepatic-impairment flags (model-independent).
                _apply_organ_function_flags(
                    rec, case, applied_renal_frac=state.get("last_compute_renal_frac"),
                )
                from engine.adult_hi import (
                    merge_adult_hi_into_recommendation,
                    run_adult_hi_facade,
                )
                from engine.pediatric_hi import (
                    merge_pediatric_hi_into_recommendation,
                    run_pediatric_hi_facade,
                )
                from engine.child_pugh import resolve_calculator_mode as _rmode
                try:
                    _facade = _rmode(case)
                except ValueError:
                    _facade = "pediatric"
                if _facade == "adult_hi":
                    adult_hi = state.get("last_adult_hi")
                    if adult_hi is None:
                        dossier = state.get("last_dossier") or {}
                        adult_hi = run_adult_hi_facade(
                            case, dossier, route=case.get("route"),
                        )
                        state["last_adult_hi"] = adult_hi
                    if adult_hi.get("blocked"):
                        rec["final_dose_mg_per_kg_per_day"] = None
                        rec["final_dose_mg_per_day"] = None
                        rec["blocked"] = True
                        rec["block_reason"] = adult_hi.get("block_reason")
                    merge_adult_hi_into_recommendation(rec, adult_hi)
                else:
                    ped_hi = state.get("last_pediatric_hi")
                    if ped_hi is None:
                        dossier = state.get("last_dossier") or {}
                        ped_hi = run_pediatric_hi_facade(
                            case, dossier, fm=dossier.get("fm") or {},
                        )
                        state["last_pediatric_hi"] = ped_hi
                    if ped_hi.get("blocked"):
                        _force_safety_block(
                            rec,
                            ped_hi.get("block_reason")
                            or "SAFETY STOP — no cited applicable hepatic-impairment adjustment; abstain.",
                        )
                    merge_pediatric_hi_into_recommendation(rec, ped_hi)
                attach_interactions(rec, state, case)
                attach_critical_illness(rec, state, case)
                apply_final_dose_safety_flags(rec, state.get("last_dossier"), case.get("weight_kg"))
                attach_parameter_uncertainty(rec, state)
                attach_body_size(rec, state, case)
                attach_target_regimen(rec, state)
                attach_administration(rec, case)
                return {
                    "recommendation": rec,
                    "trace": trace,
                    "usage": {"input_tokens": in_tok, "output_tokens": out_tok,
                              "cache_read_input_tokens": cache_read,
                              "cache_creation_input_tokens": cache_write,
                              "retrieval_input_tokens": retr_in,
                              "retrieval_output_tokens": retr_out,
                              "retrieval_model": retrieval.RETRIEVAL_MODEL,
                              "model": ORCHESTRATOR_MODEL},
                }
            if tu.name == "retrieve_drug_data":
                if on_step:
                    on_step(f"→ retrieve_drug_data({tu.input.get('drug')}) …")
                rout = retrieval.fetch(tu.input["drug"], tu.input.get("indication"))
                retr_in += rout["usage"].get("input_tokens", 0)
                retr_out += rout["usage"].get("output_tokens", 0)
                dossier = rout.get("dossier") or {}
                mode = rout.get("source_mode") or "unavailable"
                if on_step:
                    if mode == "cache":
                        on_step("→ pk_cache hit — skipped live PubMed/openFDA")
                    elif mode == "live":
                        on_step("→ retrieve_drug_data — live PubMed/openFDA")
                # Latch retrieval outcome — product path never invents PK after fail/null.
                if mode == "unavailable" or not _dossier_core_pk_ok(dossier):
                    state["pk_ok"] = False
                    state["last_dossier"] = dossier
                    conf = (dossier.get("confidence") or "").strip()
                    state["pk_block_reason"] = (
                        "SAFETY STOP — PK retrieval unavailable or core adult PK (CL/Vd) "
                        f"null (source_mode={mode}"
                        + (f"; {conf}" if conf else "")
                        + "). Abstain — do not invent numbers (grade D)."
                    )
                    if on_step:
                        on_step(f"→ retrieval {mode} — PK abstain latched")
                else:
                    state["pk_ok"] = True
                    state["pk_block_reason"] = None
                    state["last_dossier"] = dossier
                payload = {
                    "source_mode": mode,
                    "dossier": dossier,
                    # Deterministic lookup: which published curve covers this drug / enzyme.
                    "maturation_curves": curve_suggestions(
                        tu.input["drug"], dossier.get("enzymes")),
                }
                tool_results.append({
                    "type": "tool_result", "tool_use_id": tu.id,
                    "content": json.dumps(payload),
                })
            elif tu.name in local_tools:
                if on_step:
                    on_step(f"→ {tu.name} …")
                out = local_tools[tu.name](tu.input)
                if tu.name == "compute_pediatric_dose" and isinstance(out, dict) and out.get("blocked"):
                    state["blocked_reason"] = out.get("block_reason") or state.get("blocked_reason") or "not prescribable"
                    if on_step:
                        on_step(f"→ SAFETY STOP — {state['blocked_reason']}")
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": json.dumps(out),
                })
        if tool_results:
            messages.append({"role": "user", "content": tool_results})

    return {
        "recommendation": None,
        "trace": trace,
        "error": "Agent did not submit a recommendation within the turn budget.",
        "usage": {"input_tokens": in_tok, "output_tokens": out_tok,
                  "cache_read_input_tokens": cache_read,
                  "cache_creation_input_tokens": cache_write,
                  "retrieval_input_tokens": retr_in,
                  "retrieval_output_tokens": retr_out,
                  "retrieval_model": retrieval.RETRIEVAL_MODEL,
                  "model": ORCHESTRATOR_MODEL},
    }


if __name__ == "__main__":
    import sys
    demo = {"drug": "vancomycin", "indication": "sepsis", "age_years": 6,
            "weight_kg": 20, "renal_impairment": False, "hepatic_impairment": False}
    if len(sys.argv) > 1:
        demo["drug"] = sys.argv[1]
    out = run_case(demo, on_step=lambda s: print("  ·", s[:120]))
    print("\n=== RECOMMENDATION ===")
    print(json.dumps(out["recommendation"], indent=2))
    print("usage:", out["usage"])
