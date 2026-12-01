"""
The Bayesian refiner for the AIIMS study's secondary endpoints (a) and (b) (issue #19).

An adapter over the Bayesian TDM feature (engine/tdm.py, #18): the index test's a priori CL
and V are the prior, the cited between-child variability and residual error for the drug and
age band come from prior_variability, and map_fit gives the individual CL and V from the
levels supplied. Where no cited variability exists (amikacin, or an age outside the cited
bands) it declines (None), as the product does (cite-or-abstain), and the analysis counts the
child as not fitted.
"""

from __future__ import annotations

from typing import Optional

from engine.tdm import map_fit, prior_variability
from prospective.model import engine_child


def tdm_refine(record: dict, prediction: dict, levels: list[dict]) -> Optional[dict]:
    """Individual {"cl_l_h", "vd_l"} fitted to `levels`, or None without cited variability."""
    variability = prior_variability(record["drug"], engine_child(record))
    if variability is None:
        return None
    fit = map_fit(prediction["cl_l_h"], prediction["vd_l"], variability, record["doses"],
                  levels)
    return {"cl_l_h": fit["cl_l_h"], "vd_l": fit["vd_l"]}
