"""
PaedScale — web dosing calculator (issue #16). Deterministic: no LLM, no network, no key.

The clinician types adult PK they already trust, each value with its source, and gets the
engine dose with its 90% parameter-uncertainty band, plus an age sweep: dose per kg from a
24-week preterm newborn to 18 years at median weight-for-age, with the band and the naive
weight-linear line. The PK is user-supplied and unverified, so every result is UNGRADED
(`graded: False`, `pk_source: "user"`): no A–D grade and no guideline concordance. The math
is the engine's (compute_pediatric_dose and the seeded maturation-curve draws of
engine/uncertainty.py), the same functions the agent path calls.

Cite-or-abstain: a PK value whose source is missing or does not look like a PMID, a DOI or a
DailyMed set ID is refused. This is a format check only; the source is not looked up.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import re
from functools import lru_cache
from typing import Iterator, Optional

from engine.body_size import body_size_payload, size_kwargs, size_refusal_for_case
from engine.critical_illness import attach_critical_illness_report, with_critical_illness
from engine.growth import CITATIONS as GROWTH_CITATIONS, median_weight_kg
from engine.interactions import assess_interactions, interaction_uncertainty
from engine.pk_engine import compute_pediatric_dose, result_to_dict, size_descriptor_comparison
from engine.renal import renal_assessment_for_case, renal_to_dict
from engine.uncertainty import (DEFAULT_SEED, INTERACTIVE_DRAWS, SAFETY_BOUNDS, curve_draws,
                                dose_uncertainty_interval, quantiles)

log = logging.getLogger(__name__)

UNGRADED_LABEL = "Ungraded — user-supplied PK, not verified by PaedScale"

# PMID: 4–9 digits, no leading zero (PubMed IDs run past 40 million). DOI: the Crossref
# pattern 10.<4-9 digits>/<suffix>. DailyMed set ID: a UUID. Optional prefixes ("PMID:",
# "doi:", https://doi.org/, "setid") are accepted.
_SOURCE_PATTERNS = (
    re.compile(r"^(pmid\s*:?\s*)?[1-9]\d{3,8}$", re.I),
    re.compile(r"^(doi\s*:?\s*|https?://(dx\.)?doi\.org/)?10\.\d{4,9}/\S+$", re.I),
    re.compile(r"^(set\s*id\s*[:=]?\s*)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I),
)

# Sourced PK values (field name = compute_pediatric_dose keyword); fm is sourced per pathway.
SOURCED_FIELDS = ("cl_adult_l_h", "vd_adult_l", "adult_dose_mg_per_day", "oral_bioavailability",
                  "toxic_dose_mg_per_kg_per_day", "effective_dose_mg_per_kg_per_day")

# Age sweep: fewer draws per point than the single-dose band, fixed seed, and the SAME curve
# draws at every age (common random numbers), so the band is smooth across age and a sweep
# point equals dose_uncertainty_interval(n_draws=SWEEP_DRAWS) for that child.
SWEEP_DRAWS = 400
SWEEP_PRETERM_GA_WEEKS = (24, 26, 28, 30, 32, 34, 36)   # newborns, day 0
SWEEP_TERM_POINTS = 33                                   # day 0, then log-spaced to 18 y
SWEEP_MAX_YEARS = 18.0
DAYS_PER_YEAR = 365.25


def looks_like_source(source: Optional[str]) -> bool:
    """True when `source` has the form of a PMID, a DOI or a DailyMed set ID."""
    s = (source or "").strip()
    return any(p.match(s) for p in _SOURCE_PATTERNS)


def sourced_values(pk: dict) -> Iterator[tuple[str, dict]]:
    """Every (name, {value, source}) the clinician supplied; pathways are named fm.<key>."""
    for f in SOURCED_FIELDS:
        if pk.get(f) is not None:
            yield f, pk[f]
    for pw, v in (pk.get("fm") or {}).items():
        yield f"fm.{pw}", v


def unsourced_fields(pk: dict) -> list[str]:
    """Names of the PK values whose source is missing or malformed (empty when all cited)."""
    return [name for name, v in sourced_values(pk) if not looks_like_source(v.get("source"))]


def _pk_kwargs(pk: dict) -> dict:
    """compute_pediatric_dose keyword arguments that come from the adult PK."""
    values = {name: v["value"] for name, v in sourced_values(pk)}
    kwargs = {f: values.get(f) for f in SOURCED_FIELDS}
    kwargs.update(drug=pk["drug"], target_metric=pk["target_metric"],
                  route=pk.get("route") or "iv",
                  fm={pw: v["value"] for pw, v in (pk.get("fm") or {}).items()})
    return kwargs


def engine_kwargs(pk: dict, child: dict) -> dict:
    """compute_pediatric_dose keyword arguments for a calculator request (no interactions).

    The dosing-weight descriptor comes from the child as the clinician chose it (size_kwargs,
    the same reader as /pk and the agent); none chosen means total body weight.
    """
    return dict(_pk_kwargs(pk), weight_kg=child["weight_kg"], age_years=child.get("age_years"),
                pma_weeks=child.get("pma_weeks"),
                gestational_age_weeks=child.get("gestational_age_weeks"),
                postnatal_age_weeks=child.get("postnatal_age_weeks"), **size_kwargs(child))


def _finite(x):
    """JSON has no Infinity/NaN: a blocked result's infinite half-life goes out as null."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


def _ungraded(out: dict, pk: dict) -> dict:
    return _finite({**out, "graded": False, "pk_source": "user", "label": UNGRADED_LABEL,
                    "pk_sources": {name: v["source"] for name, v in sourced_values(pk)}})


def _with_interactions(kwargs: dict, comedications) -> tuple[dict, Optional[dict]]:
    """Cited CYP interactions (engine/interactions.py) as pathway multipliers, plus the report.

    The multipliers do not depend on age, so the sweep applies the same ones at every point.
    """
    report = assess_interactions(comedications, **kwargs)
    if report and report["pathway_modifiers"]:
        kwargs = dict(kwargs, pathway_modifiers=report["pathway_modifiers"])
    return kwargs, report


def calculator_dose(pk: dict, child: dict, comedications=None) -> dict:
    """One child: the engine dose, its 90% parameter-uncertainty band (with the parameter that
    drives it), the chosen dosing weight, cited interactions, critical illness, and the engine's
    flags.

    Kidney function and critical illness are read as /pk reads them: creatinine or a measured
    clearance sets the renal OF, and ECMO / therapeutic hypothermia / ARC go through
    with_critical_illness. None of them set, the output is what it was without them.

    Raises ValueError (with the reason) for a request the engine refuses: unusable ages, a
    dosing weight that cannot be computed, a pathway with no published maturation curve, or a
    creatinine safety stop.
    """
    refusal = size_refusal_for_case(child)
    if refusal:
        raise ValueError(refusal)
    renal = renal_assessment_for_case(child)
    if renal and renal.safety_stop:
        raise ValueError(" ".join(renal.notes))
    kwargs = engine_kwargs(pk, child)
    if renal:
        kwargs["renal_function_fraction"] = renal.renal_function_fraction
    kwargs, interactions = _with_interactions(kwargs, comedications)
    # The PK form has no protein binding or logP, so an ECMO note says circuit loss was not
    # assessed rather than guessing.
    kwargs, interactions, critical = with_critical_illness(
        kwargs, interactions, comedications, ecmo=bool(child.get("ecmo")),
        therapeutic_hypothermia=bool(child.get("therapeutic_hypothermia")),
        serum_creatinine_mg_dl=child.get("serum_creatinine_mg_dl"),
        renal=renal_to_dict(renal), dossier=None)
    result = compute_pediatric_dose(**kwargs)
    out = result_to_dict(result)
    if child.get("size_descriptor") is not None:
        # The full case, interactions included, so the chosen row matches the dose shown.
        out["body_size"] = body_size_payload(result.body_size,
                                             lambda: size_descriptor_comparison(**kwargs))
    out["parameter_uncertainty"] = None
    if not out.get("blocked"):
        # Optional context, as in /pk: a failure here must never discard the engine dose.
        try:
            out["parameter_uncertainty"] = interaction_uncertainty(
                dose_uncertainty_interval(n_draws=INTERACTIVE_DRAWS, **kwargs), interactions)
        except Exception:
            log.exception("calculator uncertainty band failed")
            out.setdefault("warnings", []).append(
                "The parameter-uncertainty draws failed, so there is no 90% band for the dose, "
                "clearance or half-life, no dominant parameter, and no share of plausible doses "
                "past a toxic or effective bound. The point values above stand without them.")
    if interactions is not None:
        out["interactions"] = interactions
    if renal is not None:
        out["renal_assessment"] = renal_to_dict(renal)
    attach_critical_illness_report(out, critical)
    return _ungraded(out, pk)


def sweep_grid() -> list[dict]:
    """The fixed age grid: preterm newborns by gestation, then term from birth to 18 years."""
    pts = [{"gestational_age_weeks": float(ga), "postnatal_age_days": 0.0}
           for ga in SWEEP_PRETERM_GA_WEEKS]
    last = SWEEP_MAX_YEARS * DAYS_PER_YEAR
    n = SWEEP_TERM_POINTS - 1          # log-spaced from day 1 to 18 y, after day 0
    days = [0.0] + [math.exp(math.log(last) * i / (n - 1)) for i in range(n)]
    pts += [{"gestational_age_weeks": 40.0, "postnatal_age_days": d} for d in days]
    for p in pts:
        pna_w = p["postnatal_age_days"] / 7.0
        p.update(postnatal_age_weeks=pna_w, age_years=p["postnatal_age_days"] / DAYS_PER_YEAR,
                 pma_weeks=p["gestational_age_weeks"] + pna_w,
                 weight_kg=median_weight_kg(p["postnatal_age_days"], p["gestational_age_weeks"]))
    return pts


# A sweep is a pure function of its inputs, so repeat requests (a shared link opened twice,
# a re-render) are served from a small in-process LRU keyed by the canonical request. Not
# engine/pk_cache.py: that cache admits only cited live retrieval dossiers, by design. No TTL
# is needed: an entry can never go stale, and 64 sweeps are well under 10 MB.
SWEEP_CACHE_SIZE = 64


def _grid_case(case: dict, p: dict) -> dict:
    """compute_pediatric_dose keyword arguments for the grid child `p`."""
    return dict(case, weight_kg=p["weight_kg"], age_years=p["age_years"],
                gestational_age_weeks=p["gestational_age_weeks"],
                postnatal_age_weeks=p["postnatal_age_weeks"])


def _share(xs: list[float], past) -> Optional[float]:
    """Share of `xs` for which `past(x)` holds; None when there are none."""
    return sum(map(past, xs)) / len(xs) if xs else None


def _age_text(p: dict) -> str:
    """A grid point's age in words (for alerts)."""
    d = p["postnatal_age_days"]
    if d == 0:
        ga = p["gestational_age_weeks"]
        return f"a newborn at {ga:g} weeks' gestation" if ga < 37 else "a term newborn"
    if d < 31:
        return f"{d:.0f} days"
    return f"{d / 30.4375:.0f} months" if d < 730 else f"{p['age_years']:.1f} years"


def calculator_sweep(pk: dict, comedications=None, n_draws: int = SWEEP_DRAWS,
                     seed: int = DEFAULT_SEED) -> dict:
    """calculator_sweep_uncached, memoised on the canonical JSON of the inputs."""
    key = json.dumps({"pk": pk, "comedications": comedications}, sort_keys=True)
    return copy.deepcopy(_cached_sweep(key, n_draws, seed))


@lru_cache(maxsize=SWEEP_CACHE_SIZE)
def _cached_sweep(request_json: str, n_draws: int, seed: int) -> dict:
    req = json.loads(request_json)
    return calculator_sweep_uncached(req["pk"], req["comedications"], n_draws, seed)


def calculator_sweep_uncached(pk: dict, comedications=None, n_draws: int = SWEEP_DRAWS,
                              seed: int = DEFAULT_SEED) -> dict:
    """Dose per kg across the age grid: p05/p50/p95 of the seeded draws, and weight-linear.

    Safety bounds are left out of the draws (as in dose_uncertainty_interval) so they do not
    truncate the band. Instead each point reports the share of its draws past each bound,
    and `alerts` names the ages where the median is past one (CLAUDE.md safety-bounds rule).
    A point the engine blocks (e.g. oral with unknown F) has null quantiles and its
    `block_reason`; when every point is blocked the sweep is `blocked` with that reason.
    Raises ValueError like calculator_dose.
    """
    base = _pk_kwargs(pk)
    grid = sweep_grid()
    # Interactions are assessed once (the multipliers are age-free); the report is for the
    # first grid child only in its dose fields, so those are dropped from the sweep's copy.
    _, interactions = _with_interactions(_grid_case(base, grid[0]), comedications)
    if interactions and interactions["pathway_modifiers"]:
        base = dict(base, pathway_modifiers=interactions["pathway_modifiers"])
    unbounded = {k: v for k, v in base.items() if k not in SAFETY_BOUNDS}
    draws = curve_draws(base["fm"], n_draws, seed)
    adult = base.get("adult_dose_mg_per_day")
    linear = adult / 70.0 if adult is not None else None
    toxic, effective = (base.get(k) for k in SAFETY_BOUNDS)
    points = []
    for p in grid:
        child = _grid_case(unbounded, p)
        published = compute_pediatric_dose(**child)
        doses = [] if published.blocked else [
            r.recommended_dose_mg_per_kg_per_day
            for r in (compute_pediatric_dose(maturation=c, **child) for c in draws)]
        doses = [d for d in doses if d is not None]
        q = quantiles(doses) or {"p05": None, "p50": None, "p95": None}
        points.append({
            **p, **q, "n_valid": len(doses), "weight_linear": linear,
            "block_reason": published.block_reason or None,
            "share_above_toxic": _share(doses, lambda d: d > toxic) if toxic is not None else None,
            "share_below_effective": (_share(doses, lambda d: d < effective)
                                      if effective is not None else None),
        })
    dosed = [p for p in points if p["p50"] is not None]
    alerts = []
    for bound, name, past in ((toxic, "above the toxic", lambda d, b: d > b),
                              (effective, "below the minimum effective", lambda d, b: d < b)):
        hit = [p for p in dosed if bound is not None and past(p["p50"], bound)]
        if hit:
            alerts.append(f"SAFETY BOUND: the engine median dose is {name} dose "
                          f"({bound:g} mg/kg/day) at {len(hit)} of {len(dosed)} ages, the "
                          f"youngest {_age_text(hit[0])} and the oldest {_age_text(hit[-1])}.")
    out = {
        "kind": ("Engine dose per kg across age at median weight-for-age, 90% "
                 "parameter-uncertainty band (maturation TM50/Hill only)"),
        "units": "mg/kg/day",
        "level": 0.90, "n_draws": n_draws, "seed": seed,
        "points": points,
        "blocked": not dosed,
        "block_reason": (points[0]["block_reason"] or "No dose at any age.") if not dosed else None,
        "alerts": alerts,
        "weight_linear_basis": "adult dose / 70 kg at every age (naive linear scaling)",
        "toxic_dose_mg_per_kg_per_day": base.get("toxic_dose_mg_per_kg_per_day"),
        "effective_dose_mg_per_kg_per_day": base.get("effective_dose_mg_per_kg_per_day"),
        "growth_reference": GROWTH_CITATIONS,
        "dosing_weight": "total body weight (median for age); a size descriptor needs the "
                         "child's own height, so it applies to the single dose only",
    }
    if interactions is not None:
        # Its alerts (and dose fields) are worked out for the first grid child only, so they
        # are left out: the strength of an interaction depends on age. The multipliers do not.
        out["interactions"] = {k: interactions[k] for k in
                               ("comedications", "pathway_modifiers", "flags")}
    return _ungraded(out, pk)
