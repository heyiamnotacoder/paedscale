"""
PaedScale — web dosing calculator (issue #16). Deterministic: no LLM, no network, no key.

The clinician types adult PK they already trust, each value with its source, and gets the
engine dose with its 90% parameter-uncertainty band. The PK is user-supplied and unverified,
so every result is UNGRADED (`graded: False`, `pk_source: "user"`): no A–D grade and no
guideline concordance. The math is the engine's (compute_pediatric_dose and
dose_uncertainty_interval), the same functions the agent path calls.

Cite-or-abstain: a PK value whose source is missing or does not look like a PMID, a DOI or a
DailyMed set ID is refused. This is a format check only; the source is not looked up.
"""

from __future__ import annotations

import re
from typing import Optional

from engine.pk_engine import compute_pediatric_dose, result_to_dict
from engine.uncertainty import INTERACTIVE_DRAWS, dose_uncertainty_interval

UNGRADED_LABEL = "Ungraded — user-supplied PK, not verified by PaedScale"

# PMID: up to 8 digits. DOI: the Crossref pattern 10.<4-9 digits>/<suffix>. DailyMed set ID:
# a UUID. Optional prefixes ("PMID:", "doi:", https://doi.org/, "setid") are accepted.
_SOURCE_PATTERNS = (
    re.compile(r"^(pmid\s*:?\s*)?\d{1,8}$", re.I),
    re.compile(r"^(doi\s*:?\s*|https?://(dx\.)?doi\.org/)?10\.\d{4,9}/\S+$", re.I),
    re.compile(r"^(set\s*id\s*[:=]?\s*)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I),
)

# Sourced PK fields: (request field, engine keyword). fm is sourced per pathway.
REQUIRED_SOURCED = ("cl_adult_l_h", "vd_adult_l", "adult_dose_mg_per_day")
OPTIONAL_SOURCED = ("oral_bioavailability", "toxic_dose_mg_per_kg_per_day",
                    "effective_dose_mg_per_kg_per_day")


def looks_like_source(source: Optional[str]) -> bool:
    """True when `source` has the form of a PMID, a DOI or a DailyMed set ID."""
    s = (source or "").strip()
    return any(p.match(s) for p in _SOURCE_PATTERNS)


def unsourced_fields(pk: dict) -> list[str]:
    """Names of the PK values whose source is missing or malformed (empty when all cited)."""
    bad = [f for f in REQUIRED_SOURCED + OPTIONAL_SOURCED
           if pk.get(f) is not None and not looks_like_source(pk[f].get("source"))]
    bad += [f"fm.{pw}" for pw, v in (pk.get("fm") or {}).items()
            if not looks_like_source(v.get("source"))]
    return bad


def engine_kwargs(pk: dict, child: dict) -> dict:
    """compute_pediatric_dose keyword arguments for a calculator request."""
    value = lambda f: pk[f]["value"] if pk.get(f) is not None else None  # noqa: E731
    return dict(
        drug=pk["drug"], target_metric=pk["target_metric"], route=pk.get("route") or "iv",
        cl_adult_l_h=value("cl_adult_l_h"), vd_adult_l=value("vd_adult_l"),
        adult_dose_mg_per_day=value("adult_dose_mg_per_day"),
        fm={pw: v["value"] for pw, v in (pk.get("fm") or {}).items()},
        oral_bioavailability=value("oral_bioavailability"),
        toxic_dose_mg_per_kg_per_day=value("toxic_dose_mg_per_kg_per_day"),
        effective_dose_mg_per_kg_per_day=value("effective_dose_mg_per_kg_per_day"),
        weight_kg=child["weight_kg"], age_years=child.get("age_years"),
        pma_weeks=child.get("pma_weeks"),
        gestational_age_weeks=child.get("gestational_age_weeks"),
        postnatal_age_weeks=child.get("postnatal_age_weeks"),
    )


def _ungraded(out: dict, pk: dict) -> dict:
    sources = {f: pk[f]["source"] for f in REQUIRED_SOURCED + OPTIONAL_SOURCED
               if pk.get(f) is not None}
    sources.update({f"fm.{pw}": v["source"] for pw, v in (pk.get("fm") or {}).items()})
    return {**out, "graded": False, "pk_source": "user", "label": UNGRADED_LABEL,
            "pk_sources": sources}


def calculator_dose(pk: dict, child: dict) -> dict:
    """One child: the engine dose, its 90% parameter-uncertainty band, and the engine's flags.

    Raises ValueError (with the reason) for a request the engine refuses: unusable ages, or a
    pathway with no published maturation curve.
    """
    kwargs = engine_kwargs(pk, child)
    out = result_to_dict(compute_pediatric_dose(**kwargs))
    out["parameter_uncertainty"] = (None if out.get("blocked") else
                                    dose_uncertainty_interval(n_draws=INTERACTIVE_DRAWS, **kwargs))
    return _ungraded(out, pk)
