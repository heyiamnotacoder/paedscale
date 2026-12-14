"""Post hoc analyses requested by the peer review of the manuscript.

    cd backend && python3 -m benchmark.posthoc [n_boot]        # -> benchmark/output/posthoc/

Label PROTOCOL.md Amendment 4 and external/PROTOCOL.md Amendment 27 define them. All were
specified after every primary result had been read, so all are descriptive: none changes a
pre-registered hypothesis, endpoint or decision. They reuse the scoring code of both evaluations
unchanged; only the inputs named below differ.

* Small-sample checks: a Student-t interval and an exact sign-flip test on the drug-level
  differences behind each hypothesis (and the clearance strata with a bootstrap interval).
* The label benchmark's original co-primary comparisons (PROTOCOL.md "Endpoints", replaced by
  Amendment 1): PaedScale against each size-only method under 2 years and at all ages.
* Clearance: PaedScale against weight-linear scaling under 2 years.
* Clearance: fe = 1 for gentamicin and vancomycin, whose label fe is 24-hour urinary recovery.
* Clearance: every eligible observation, without the two-studies-per-stratum screening cap.
"""
from __future__ import annotations

import copy
import json
import math
import os

from benchmark import run
from benchmark.external import score
from benchmark.methods import NEWBORN_STRATA, UNDER2_STRATA
from benchmark.metrics import by_drug, sign_flip_p, t_interval

OUT = os.path.join(run.OUT, "posthoc")
FE_ONE = ("gentamicin", "vancomycin")
UNCAPPED = 999
TIE = 1e-12
MAX_EXACT_DRUGS = 21     # 2^21 sign assignments: every analysis here has at most 21 drugs
SIZE_METHODS = ("allometry", "bsa", "weight_linear")


def small_sample(per_drug_mean_d: dict[str, float]) -> dict:
    """t-interval and exact sign-flip p on drug-level differences in |log10 FE|, read as ratios
    of typical fold errors. Tied drugs stay in as zeros, as in the bootstrap."""
    xs = list(per_drug_mean_d.values())
    m, lo, hi = t_interval(xs)
    return {"n_drugs": len(xs), "n_tied_drugs": sum(abs(x) <= TIE for x in xs),
            "ratio": 10 ** m, "t_ci95_ratio": [10 ** lo, 10 ** hi],
            "sign_flip_p": sign_flip_p(xs) if len(xs) <= MAX_EXACT_DRUGS else None}


def with_fe(ds: dict, overrides: dict[str, float]) -> dict:
    """A copy of a clearance dataset with some drugs' fe replaced; the original is untouched."""
    unknown = set(overrides) - set(ds)
    if unknown:
        raise KeyError(f"not in the dataset: {sorted(unknown)}")
    out = dict(ds)
    for name, fe in overrides.items():
        out[name] = copy.deepcopy(ds[name])
        out[name]["drug"]["fe"]["value"] = fe
    return out


def newborn_bias(rows: list[dict]) -> dict:
    """PaedScale's AFE in newborns (both strata), per drug and drug-weighted."""
    nb = [r for r in rows if r["method"] == "paedscale" and r["stratum"] in NEWBORN_STRATA]
    per = {d: sum(math.log10(r["fe"]) for r in rs) / len(rs) for d, rs in sorted(by_drug(nb).items())}
    return {"all": 10 ** (sum(per.values()) / len(per)) if per else None,
            "by_drug": {d: 10 ** v for d, v in per.items()}, "n_obs": len(nb), "n_drugs": len(per)}


def _with_small_sample(h: dict) -> dict:
    return {**h, "small_sample": small_sample(h["per_drug_mean_d"])} if h.get("per_drug_mean_d") else h


def label_analyses(n_boot: int) -> dict:
    rows = run.score(run.load_reference_set())
    pops = {"newborn": [r for r in rows if r["stratum"] in NEWBORN_STRATA],
            "under2": [r for r in rows if r["stratum"] in UNDER2_STRATA], "all": rows}
    hyp = {k: _with_small_sample(run.compare(pops[p], "paedscale", run.PRIMARY_COMPARATOR, n_boot))
           for k, p in (("H1", "newborn"), ("H2", "under2"), ("H3", "all"))}
    original = {p: {c: _with_small_sample(run.compare(pops[p], "paedscale", c, n_boot)) for c in SIZE_METHODS}
                for p in ("under2", "all")}
    return {"hypotheses": hyp, "original_coprimary": original}


def _counts(rows: list[dict]) -> dict[str, int]:
    return {d: len(rs) // len(score.METHODS) for d, rs in sorted(by_drug(rows).items())}


def clearance_analyses(n_boot: int) -> dict:
    ds = score.load_dataset()
    rows, _ = score.rows_for(ds)
    under2 = [r for r in rows if r["under2"]]
    hyp = score.two_hypotheses(rows, n_boot)
    strata = {}
    for st in UNDER2_STRATA:
        rs = [r for r in rows if r["stratum"] == st]
        if len(by_drug(rs)) >= score.MIN_DRUGS_STRATUM_CI:
            strata[st] = _with_small_sample(score.compare(rs, "paedscale", score.PRIMARY, n_boot))

    fe_rows, _ = score.rows_for(with_fe(ds, {d: 1.0 for d in FE_ONE}))
    capped_rows = rows
    uncapped_rows, _ = score.rows_for(ds, per_stratum=UNCAPPED)
    return {
        "hypotheses": {k: _with_small_sample(h) for k, h in hyp.items()},
        "strata": strata,
        "vs_weight_linear_under2": _with_small_sample(score.compare(under2, "paedscale", "weight_linear", n_boot)),
        "fe_one": {
            "drugs": list(FE_ONE),
            "hypotheses": score.two_hypotheses(fe_rows, n_boot, descriptive=True),
            "vs_weight_linear_under2": score.compare([r for r in fe_rows if r["under2"]], "paedscale",
                                                     "weight_linear", n_boot),
            "newborn_bias": newborn_bias(fe_rows), "newborn_bias_primary": newborn_bias(rows),
            "newborn_bias_primary_not_critically_ill": newborn_bias(
                [r for r in rows if "critically_ill" not in r["flags"]]),
        },
        "uncapped": {
            "hypotheses": score.two_hypotheses(uncapped_rows, n_boot, descriptive=True),
            "vs_weight_linear_all": score.compare(uncapped_rows, "paedscale", "weight_linear", n_boot),
            "n_obs": len(uncapped_rows) // len(score.METHODS),
            "obs_by_drug": _counts(uncapped_rows), "obs_by_drug_capped": _counts(capped_rows),
        },
    }


def main(n_boot: int = 10000, out: str = OUT) -> dict:
    res = {"provenance": run.provenance(n_boot), "label": label_analyses(n_boot),
           "clearance": clearance_analyses(n_boot)}
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    return res


if __name__ == "__main__":
    import sys
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10000)
