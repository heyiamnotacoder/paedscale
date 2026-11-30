"""
PaedScale — drug / enzyme -> maturation-curve lookup (deterministic; no I/O, no LLM).

Helps the agent pick an `fm` key; it does not decide the clearance split. The agent still
judges which pathways clear a drug and in what fractions. These lookups only say which
published curve, if any, describes a named drug or enzyme:

  * curve_for_drug: a drug-specific curve for that drug, else the pathway curve whose
    probe it is, else None.
  * curves_for_enzyme: the pathway curves that cover an enzyme or transporter. A
    drug-specific curve is never offered for another drug's enzyme, and an enzyme with no
    curve returns [] (abstain; never borrow a neighbouring isoform's curve).
"""

from __future__ import annotations

import re
from typing import Optional

from engine.constants import DRUG_SPECIFIC, MATURATION, PATHWAY

# Spelling variants -> the probe name used in MATURATION (INN/USAN, British/American).
_DRUG_ALIASES = {"acetaminophen": "paracetamol", "busulphan": "busulfan"}


def is_probe_drug(drug: Optional[str], probe: Optional[str]) -> bool:
    """True when `drug` names the curve's probe: any word of it, after aliasing.

    Salts, combinations and punctuation are ignored ("clindamycin phosphate",
    "paracetamol/codeine"). Brand names are not recognised: pass the generic name.
    """
    if not drug or not probe:
        return False
    words = re.split(r"[^a-z0-9]+", drug.lower())
    return probe.lower() in {_DRUG_ALIASES.get(w, w) for w in words}


def _enzyme_names(name: str) -> list[str]:
    """Split "CYP3A4/CYP3A5", "OAT1/3" or "UGT1A6/9" into full names, normalised."""
    parts = [re.sub(r"[^a-z0-9]", "", p) for p in re.split(r"[/,;&+]| and ", str(name).lower())]
    parts = [p for p in parts if p]
    out = []
    for p in parts:
        if out and p.isdigit():  # "/3" after "oat1" -> "oat3"; "/5" after "cyp3a4" -> "cyp3a5"
            stem = re.sub(r"\d+$", "", out[0])
            p = stem + p
        out.append(p)
    return out


def _norm_enzyme(name: str) -> str:
    t = re.sub(r"[^a-z0-9]", "", str(name).lower())
    # CYP3A5 and bare CYP3A -> cyp3a4 (the curve covers the CYP3A sub-family)
    return "cyp3a4" if t in ("cyp3a5", "cyp3a") else t


def curve_for_drug(drug: str) -> Optional[str]:
    """Key of the curve estimated from this drug itself, or None."""
    for kind in (DRUG_SPECIFIC, PATHWAY):
        for key, c in MATURATION.items():
            if c.get("kind") == kind and is_probe_drug(drug, c.get("probe_drug")):
                return key
    return None


def _covers(key: str, enzyme: str) -> bool:
    """True when curve `key` covers the enzyme/transporter (CYP3A5 / CYP3A count as cyp3a4)."""
    wanted = {_norm_enzyme(e) for e in _enzyme_names(enzyme)}
    return bool(wanted & {_norm_enzyme(x) for x in MATURATION[key].get("enzymes", [])})


def curves_for_enzyme(enzyme: str) -> list[str]:
    """Pathway-curve keys that cover this enzyme/transporter; [] when none is published."""
    return [k for k, c in MATURATION.items() if c.get("kind") == PATHWAY and _covers(k, enzyme)]


def fm_keys_for_enzyme(enzyme: str, fm_keys) -> list[str]:
    """The keys of this drug's fm whose curve covers the enzyme (pathway or drug-specific).

    Used to place a co-medication's effect on an enzyme onto the drug's own pathways; [] when
    none of them carries it (including an enzyme no curve covers).
    """
    return [k for k in fm_keys if k in MATURATION and _covers(k, enzyme)]


def curve_suggestions(drug: str, enzymes: Optional[list[str]]) -> dict:
    """What the published curves offer for a retrieved drug: its own curve, then per enzyme."""
    return {
        "drug_curve": curve_for_drug(drug),
        "by_enzyme": {e: curves_for_enzyme(e) for e in (enzymes or [])},
    }


def curve_key_list() -> str:
    """The valid fm keys in one line, for prompts that only need the names."""
    pathway = [k for k, c in MATURATION.items() if c.get("kind") == PATHWAY]
    specific = [k for k, c in MATURATION.items() if c.get("kind") == DRUG_SPECIFIC]
    return ", ".join(pathway) + "; drug-specific (own drug only): " + ", ".join(specific)


def curve_catalogue() -> str:
    """One line per curve, for the agent's tool description and prompts."""
    lines = []
    for key, c in MATURATION.items():
        scope = (f"{c['probe_drug']} only" if c.get("kind") == DRUG_SPECIFIC
                 else f"covers {'/'.join(c['enzymes'])}"
                 + (f"; probe {c['probe_drug']}" if c.get("probe_drug") else ""))
        unc = "" if (c.get("tm50_ci95") or c.get("hill_ci95")) else "; no published uncertainty"
        lines.append(f"{key}: {c['label']} — {scope}; TM50 {c['tm50_weeks']:g} wk, "
                     f"Hill {c['hill']:g}{unc}")
    return "\n".join(lines)
