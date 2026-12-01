"""
The AIIMS study's analysis (issue #19), as pre-specified in docs/prospective/sap.md.

`analyse(records)` takes de-identified study records and returns every pre-specified number:
the patient flow, data-quality failures, exclusions, abstention, the primary endpoint (first
eligible level per patient), the all-levels sensitivity set, subgroups, the engine's grade
cap, and the secondary endpoints. The predictor and the Bayesian refiner are parameters so the
rules can be tested with hand-worked stubs; by default the predictor is the index test
(prospective.model.a_priori) and the refiner is absent until the Bayesian TDM feature (#18)
is merged, when the two endpoints that need it are reported as pending.
"""

from __future__ import annotations

import statistics
from typing import Callable, Optional

from prospective.metrics import BANDS, cluster_bootstrap, fold_error_summary
from prospective.model import a_priori, concentrations, steady_state_exposure
from prospective.schema import DRUGS, validate_record
from prospective.subgroups import AGE_GROUPS, age_group, subgroups

DEFAULT_SEED = 20261201
DEFAULT_N_BOOT = 2000
GRADE_CAPS = ("uncapped", "B", "C")
CONCORDANCE = (0.67, 1.5)
PENDING_18 = "Needs the Bayesian TDM feature (#18), which is not merged yet."

# refine(record, a priori prediction, earlier levels) -> {"cl_l_h", "vd_l"}: individual PK
Refine = Callable[[dict, dict, list[dict]], dict]


# ------------------------------------------------------------------ level rows and sets
def _during_infusion(t: float, doses: list[dict]) -> bool:
    """True when a level was drawn after an infusion started and before it ended.

    A level charted at the very minute a dose starts is a trough drawn before it, not during."""
    return any(d["time_h"] < t < d["time_h"] + d["infusion_h"] for d in doses)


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


def _blq_levels(patients: list[tuple]) -> dict:
    """Levels below the limit of quantification have no fold error; count them, and how many
    PaedScale also predicted below the limit (agreement)."""
    n = agree = 0
    for rec, _, rows in patients:
        for r in rows:
            if r["blq"]:
                n += 1
                agree += r["predicted_mg_l"] < rec["assay"]["lloq_mg_l"]
    return {"n": n, "predicted_below_lloq": agree}


def _eligible(rows: list[dict]) -> list[dict]:
    return sorted((r for r in rows if r["primary_eligible"]), key=lambda r: r["time_h"])


def _summary(rows: list[dict], *, n_boot: int, seed: int) -> dict:
    """Fold-error summary with patient-clustered bootstrap 95% CIs for every metric."""
    out = fold_error_summary([r["fold_error"] for r in rows])
    out["ci95"] = cluster_bootstrap(
        rows, lambda sample: fold_error_summary([r["fold_error"] for r in sample]),
        n_boot=n_boot, seed=seed)["ci95"]
    out["ci95"].pop("n", None)
    return out


def _endpoint(rows: list[dict], *, n_boot: int, seed: int) -> dict:
    return {
        "rows": rows,
        "pooled": _summary(rows, n_boot=n_boot, seed=seed),
        "by_drug": {d: _summary([r for r in rows if r["drug"] == d], n_boot=n_boot, seed=seed)
                    for d in DRUGS},
    }


# ------------------------------------------------------------------ secondary endpoints
def _as_level(row: dict) -> dict:
    return {"time_h": row["time_h"], "conc_mg_l": row["observed_mg_l"]}


def _bayesian(patients: list[tuple], refine: Optional[Refine], *, n_boot: int,
              seed: int) -> dict:
    """(a) Each eligible level after the first, predicted from a fit to the earlier ones."""
    if refine is None:
        return {"status": "pending", "reason": PENDING_18}
    refined, a_priori_rows = [], []
    for rec, pred, rows in patients:
        eligible = _eligible(rows)
        for j in range(1, len(eligible)):
            fit = refine(rec, pred, [_as_level(r) for r in eligible[:j]])
            target = eligible[j]
            c = concentrations(rec["doses"], [target["time_h"]], cl_l_h=fit["cl_l_h"],
                               vd_l=fit["vd_l"])[0]
            refined.append(dict(target, predicted_mg_l=c, fold_error=c / target["observed_mg_l"]))
            a_priori_rows.append(target)
    return {"status": "run", "rows": refined,
            "refined": _summary(refined, n_boot=n_boot, seed=seed),
            "a_priori_same_levels": _summary(a_priori_rows, n_boot=n_boot, seed=seed)}


def _prescribed_regimen(rec: dict) -> Optional[dict]:
    """The course's regimen: median dose, median dosing interval, median infusion time."""
    doses = rec["doses"]
    if len(doses) < 2:
        return None
    gaps = [b["time_h"] - a["time_h"] for a, b in zip(doses, doses[1:])]
    return {"dose_mg": statistics.median(d["dose_mg"] for d in doses),
            "interval_h": statistics.median(gaps),
            "infusion_h": statistics.median(d["infusion_h"] for d in doses)}


def _on_target(exposure: dict, target: dict) -> bool:
    if target["metric"] == "auc24":
        ok = target["low"] <= exposure["auc24_mg_h_l"] <= target["high"]
    else:
        ok = target["low"] <= exposure["peak_mg_l"] <= target["high"]
    cap = target.get("trough_max")
    return ok and (cap is None or exposure["trough_mg_l"] <= cap)


def _target_attainment(patients: list[tuple], refine: Optional[Refine]) -> dict:
    """(b) Share on target, simulated with each child's fitted PK, under both regimens."""
    if refine is None:
        return {"status": "pending", "reason": PENDING_18}
    rows = []
    for rec, pred, levels in patients:
        prescribed, eligible = _prescribed_regimen(rec), _eligible(levels)
        if not (pred.get("regimen") and pred.get("target") and prescribed and eligible):
            continue
        fit = refine(rec, pred, [_as_level(r) for r in eligible])
        hit = {name: _on_target(steady_state_exposure(**reg, cl_l_h=fit["cl_l_h"],
                                                      vd_l=fit["vd_l"]), pred["target"])
               for name, reg in (("paedscale", pred["regimen"]), ("prescribed", prescribed))}
        rows.append({"study_id": rec["study_id"], "drug": rec["drug"], **hit})
    n = len(rows)
    return {"status": "run", "n": n, "rows": rows,
            "paedscale_on_target": sum(r["paedscale"] for r in rows) / n if n else None,
            "prescribed_on_target": sum(r["prescribed"] for r in rows) / n if n else None}


def _dose_concordance(patients: list[tuple]) -> dict:
    """(c) PaedScale's starting dose / the prescribed daily dose, per kg."""
    rows = []
    for rec, pred, _ in patients:
        prescribed = _prescribed_regimen(rec)
        if not (prescribed and pred.get("dose_mg_per_kg_per_day")):
            continue
        per_kg = prescribed["dose_mg"] * 24.0 / prescribed["interval_h"] / rec["weight_kg"]
        reg = pred.get("regimen")
        target_per_kg = (reg["dose_mg"] * 24.0 / reg["interval_h"] / rec["weight_kg"]
                         if reg else None)
        rows.append({"study_id": rec["study_id"], "drug": rec["drug"],
                     "prescribed_mg_per_kg_per_day": per_kg,
                     "ratio": pred["dose_mg_per_kg_per_day"] / per_kg,
                     "target_regimen_ratio": target_per_kg / per_kg if reg else None})
    lo, hi = CONCORDANCE
    n = len(rows)
    return {"n": n, "ratios": rows,
            "within_0_67_1_5": sum(lo <= r["ratio"] <= hi for r in rows) / n if n else None}


def _by_subgroup(primary: list[dict], context: dict, *, n_boot: int, seed: int) -> dict:
    """(e) The primary endpoint within each pre-specified subgroup."""
    out: dict = {"age_group": {g: _summary([r for r in primary
                                            if age_group(context[r["study_id"]][0]) == g],
                                           n_boot=n_boot, seed=seed) for g in AGE_GROUPS}}
    member = {sid: subgroups(rec, pred) for sid, (rec, pred) in context.items()}
    names = next(iter(member.values())).keys() if member else ()
    for name in names:
        split = {"yes": [], "no": [], "unclassified": []}
        for r in primary:
            m = member[r["study_id"]][name]
            split["unclassified" if m is None else "yes" if m else "no"].append(r)
        out[name] = {"yes": _summary(split["yes"], n_boot=n_boot, seed=seed),
                     "no": _summary(split["no"], n_boot=n_boot, seed=seed),
                     "n_unclassified": len(split["unclassified"])}
    return out


# ------------------------------------------------------------------ the analysis
def analyse(records: list[dict], *, predict: Callable[[dict], dict] = a_priori,
            refine: Optional[Refine] = None, n_boot: int = DEFAULT_N_BOOT,
            seed: int = DEFAULT_SEED) -> dict:
    """Every pre-specified result for a list of study records (see docs/prospective/sap.md)."""
    failures, excluded, abstained, eligible, no_primary = [], [], [], [], []
    patients = []                     # (record, prediction, level rows) for analysed patients
    for rec in records:
        sid = rec.get("study_id") if isinstance(rec, dict) else None
        problems = validate_record(rec)
        if problems:
            failures.append({"study_id": sid if isinstance(sid, str) else None,
                             "problems": problems})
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
        rows = _level_rows(rec, pred["predicted_mg_l"])
        if not _eligible(rows):
            no_primary.append({"study_id": sid, "reason": "no level met the primary-set rules "
                                                          "(exact times, not during an infusion, "
                                                          "before any ECMO/cooling change)"})
        patients.append((rec, pred, rows))

    primary = [_eligible(rows)[0] for _, _, rows in patients if _eligible(rows)]
    context = {rec["study_id"]: (rec, pred) for rec, pred, _ in patients}
    caps = {sid: pred.get("grade_cap") or "uncapped" for sid, (_, pred) in context.items()}
    boot = dict(n_boot=n_boot, seed=seed)
    return {
        "flow": {"records": len(records), "data_quality_failures": len(failures),
                 "excluded": len(excluded), "eligible": len(eligible),
                 "abstained": len(abstained), "predicted": len(patients),
                 "no_primary_level": len(no_primary), "primary": len(primary)},
        "data_quality_failures": failures,
        "excluded": excluded,
        "no_primary_level": no_primary,
        "blq_levels": _blq_levels(patients),
        "abstention": {"n_eligible": len(eligible), "n_abstained": len(abstained),
                       "rate": len(abstained) / len(eligible) if eligible else None,
                       "reasons": abstained},
        "primary": _endpoint(primary, **boot),
        "sensitivity_all_levels": _endpoint(
            [x for _, _, rows in patients for x in rows if x["sensitivity_eligible"]], **boot),
        "subgroups": _by_subgroup(primary, context, **boot),
        "by_grade_cap": {c: _summary([r for r in primary if caps[r["study_id"]] == c], **boot)
                         for c in GRADE_CAPS},
        "secondary": {
            "bayesian_refinement": _bayesian(patients, refine, **boot),
            "target_attainment": _target_attainment(patients, refine),
            "dose_concordance": _dose_concordance(patients),
        },
    }
