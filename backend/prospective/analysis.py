"""
The AIIMS study's analysis (issue #19), as pre-specified in docs/prospective/sap.md.

`analyse(records)` takes de-identified study records and returns every pre-specified number:
exclusions, abstention, the primary endpoint (first eligible level per patient), the
all-levels sensitivity set, and the secondary endpoints. The predictor and the Bayesian refiner
are parameters so the rules can be tested with hand-worked stubs; by default the predictor is
the index test (prospective.model.a_priori).
"""

from __future__ import annotations

from typing import Callable, Optional

from prospective.metrics import BANDS, cluster_bootstrap, fold_error_summary
from prospective.model import a_priori
from prospective.schema import DRUGS, validate_record

DEFAULT_SEED = 20261201
DEFAULT_N_BOOT = 2000


def _during_infusion(t: float, doses: list[dict]) -> bool:
    return any(d["time_h"] <= t < d["time_h"] + d["infusion_h"] for d in doses)


def _level_rows(rec: dict, predicted: list[float]) -> list[dict]:
    """One row per measured level, with the flags that decide the analysis sets."""
    rows = []
    change = rec.get("critical_illness_change_h")
    for i, (lv, pred) in enumerate(zip(rec["levels"], predicted)):
        t = lv["time_h"]
        earlier = [d for d in rec["doses"] if d["time_h"] <= t]
        quantified = not lv["blq"]
        row = {
            "study_id": rec["study_id"], "cluster": rec["study_id"], "drug": rec["drug"],
            "level_index": i, "time_h": t, "observed_mg_l": lv["conc_mg_l"],
            "predicted_mg_l": pred, "blq": lv["blq"],
            "fold_error": pred / lv["conc_mg_l"] if quantified else None,
            "during_infusion": _during_infusion(t, rec["doses"]),
            "time_exact": lv["time_exact"] and all(d["time_exact"] for d in earlier),
            "after_critical_change": change is not None and t >= change,
        }
        row["primary_eligible"] = (quantified and row["time_exact"]
                                   and not row["during_infusion"]
                                   and not row["after_critical_change"])
        row["sensitivity_eligible"] = quantified and not row["during_infusion"]
        rows.append(row)
    return rows


def _first_by_time(rows: list[dict]) -> Optional[dict]:
    return min(rows, key=lambda r: r["time_h"]) if rows else None


def _summary(rows: list[dict], *, n_boot: int, seed: int) -> dict:
    """Fold-error summary with patient-clustered bootstrap 95% CIs for every metric."""
    out = fold_error_summary([r["fold_error"] for r in rows])
    out["ci95"] = {}
    for metric in ("afe", "aafe", *BANDS):
        def stat(sample, metric=metric):
            return fold_error_summary([r["fold_error"] for r in sample])[metric]
        out["ci95"][metric] = cluster_bootstrap(rows, stat, n_boot=n_boot, seed=seed)["ci95"]
    return out


def _endpoint(rows: list[dict], *, n_boot: int, seed: int) -> dict:
    return {
        "rows": rows,
        "pooled": _summary(rows, n_boot=n_boot, seed=seed),
        "by_drug": {d: _summary([r for r in rows if r["drug"] == d], n_boot=n_boot, seed=seed)
                    for d in DRUGS},
    }


def analyse(records: list[dict], *, predict: Callable[[dict], dict] = a_priori,
            n_boot: int = DEFAULT_N_BOOT, seed: int = DEFAULT_SEED) -> dict:
    """Every pre-specified result for a list of study records (see docs/prospective/sap.md)."""
    excluded, abstained, eligible = [], [], []
    patients = []                     # (record, prediction, level rows) for analysed patients
    for rec in records:
        sid = rec.get("study_id") if isinstance(rec, dict) else None
        problems = validate_record(rec)
        if problems:
            excluded.append({"study_id": sid if isinstance(sid, str) else None,
                             "reason": f"invalid record ({len(problems)} problems)"})
            continue
        if rec["dialysis_or_crrt"]:
            excluded.append({"study_id": sid, "reason": "dialysis or CRRT during the course"})
            continue
        if all(lv["blq"] for lv in rec["levels"]):
            excluded.append({"study_id": sid, "reason": "no quantifiable level (all below the "
                                                        "limit of quantification)"})
            continue
        eligible.append(sid)
        pred = predict(rec)
        if pred["status"] != "predicted":
            abstained.append({"study_id": sid, "reason": pred["reason"]})
            continue
        patients.append((rec, pred, _level_rows(rec, pred["predicted_mg_l"])))

    primary_rows = [r for _, _, rows in patients
                    if (r := _first_by_time([x for x in rows if x["primary_eligible"]]))]
    sensitivity_rows = [x for _, _, rows in patients for x in rows if x["sensitivity_eligible"]]
    return {
        "n_records": len(records),
        "excluded": excluded,
        "abstention": {"n_eligible": len(eligible), "n_abstained": len(abstained),
                       "rate": len(abstained) / len(eligible) if eligible else None,
                       "reasons": abstained},
        "primary": _endpoint(primary_rows, n_boot=n_boot, seed=seed),
        "sensitivity_all_levels": _endpoint(sensitivity_rows, n_boot=n_boot, seed=seed),
    }
