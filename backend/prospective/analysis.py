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

from prospective.characteristics import characteristics
from prospective.metrics import (BANDS, DEFAULT_SEED, cluster_bootstrap, fold_error_summary,
                                 within)
from engine.target_concentration import TARGETS, target_attained
from engine.tdm import predict_concentrations
from prospective.model import a_priori, steady_state_exposure
from prospective.schema import DRUGS, validate_record
from prospective.subgroups import AGE_GROUPS, age_group, subgroups

DEFAULT_N_BOOT = 2000
GRADE_CAPS = ("uncapped", "B", "C")    # the caps the engine sets (SAP 7f); others stop
ASSUMED_TERM = "assumed TERM"          # the engine's warning text (engine/pk_engine.py)
PENDING_18 = "Needs the Bayesian TDM feature (#18), which is not merged yet."

# refine(record, a priori prediction, levels) -> {"cl_l_h", "vd_l"} (individual PK), or None
# when it cannot fit this child (no cited variability): see prospective/refine.py.
Refine = Callable[[dict, dict, list[dict]], Optional[dict]]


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
        before_first_dose = t <= rec["doses"][0]["time_h"]      # a pre-dose level: nothing to predict
        quantified = not lv["blq"] and not before_first_dose
        row = {
            "study_id": rec["study_id"], "cluster": rec["study_id"], "drug": rec["drug"],
            "level_index": i, "time_h": t, "observed_mg_l": lv["conc_mg_l"],
            "predicted_mg_l": pred, "blq": lv["blq"], "before_first_dose": before_first_dose,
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


def _count(items) -> dict:
    out: dict = {}
    for item in items:
        out[item] = out.get(item, 0) + 1
    return out


def _level_flow(rows: list[dict]) -> dict:
    """What happened to every level of the predicted children (a level can have several)."""
    return {"total": len(rows), "below_lloq": sum(r["blq"] for r in rows),
            "before_first_dose": sum(r["before_first_dose"] for r in rows),
            "during_infusion": sum(r["during_infusion"] for r in rows),
            "estimated_time": sum(not r["time_exact"] for r in rows),
            "after_ecmo_or_cooling_change": sum(r["after_critical_change"] for r in rows),
            "primary_eligible": sum(r["primary_eligible"] for r in rows)}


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
def _aafe_ratio(numerator: list[dict], denominator: list[dict], *, n_boot: int,
                seed: int) -> dict:
    """AAFE of `numerator` over AAFE of `denominator`, with a patient-clustered 95% CI (a
    patient's rows in both are resampled together, so a paired design stays paired)."""
    rows = ([dict(r, _ratio_arm="numerator") for r in numerator] +
            [dict(r, _ratio_arm="denominator") for r in denominator])

    def stat(sample: list[dict]) -> dict:
        top, bottom = (fold_error_summary([r["fold_error"] for r in sample
                                           if r["_ratio_arm"] == arm])["aafe"]
                       for arm in ("numerator", "denominator"))
        return {"ratio": top / bottom if top is not None and bottom is not None else None}
    ci = cluster_bootstrap(rows, stat, n_boot=n_boot, seed=seed)["ci95"]["ratio"]
    return {"ratio": stat(rows)["ratio"], "ci95": ci}


def _as_level(row: dict) -> dict:
    return {"time_h": row["time_h"], "conc_mg_l": row["observed_mg_l"]}


def _bayesian(patients: list[tuple], refine: Optional[Refine], *, n_boot: int,
              seed: int) -> dict:
    """(a) Each eligible level after the first, predicted from a fit to the earlier ones."""
    if refine is None:
        return {"status": "pending", "reason": PENDING_18}
    refined, a_priori_rows, not_fitted = [], [], set()
    for rec, pred, rows in patients:
        eligible = _eligible(rows)
        for j in range(1, len(eligible)):
            fit = refine(rec, pred, [_as_level(r) for r in eligible[:j]])
            if fit is None:
                not_fitted.add(rec["study_id"])
                break
            target = eligible[j]
            c = predict_concentrations(fit["cl_l_h"], fit["vd_l"], rec["doses"],
                                       [target["time_h"]])[0]
            refined.append(dict(target, predicted_mg_l=c, fold_error=c / target["observed_mg_l"]))
            a_priori_rows.append(target)
    return {"status": "run", "rows": refined, "n_not_fitted": len(not_fitted),
            "refined": _summary(refined, n_boot=n_boot, seed=seed),
            "a_priori_same_levels": _summary(a_priori_rows, n_boot=n_boot, seed=seed),
            "aafe_ratio_refined_vs_a_priori": _aafe_ratio(
                refined, a_priori_rows,
                n_boot=n_boot, seed=seed)}


def _prescribed_regimen(rec: dict) -> Optional[dict]:
    """The course's regimen: median dose, median dosing interval, median infusion time."""
    doses = rec["doses"]
    if len(doses) < 2:
        return None
    gaps = [b["time_h"] - a["time_h"] for a, b in zip(doses, doses[1:])]
    return {"dose_mg": statistics.median(d["dose_mg"] for d in doses),
            "interval_h": statistics.median(gaps),
            "infusion_h": statistics.median(d["infusion_h"] for d in doses)}


def _target_attainment(patients: list[tuple], refine: Optional[Refine]) -> dict:
    """(b) Share on target, simulated with each child's fitted PK, under both regimens."""
    if refine is None:
        return {"status": "pending", "reason": PENDING_18}
    rows, not_fitted, not_evaluable = [], 0, 0
    for rec, pred, levels in patients:
        prescribed, eligible = _prescribed_regimen(rec), _eligible(levels)
        if not (pred.get("regimen") and pred.get("target") and prescribed and eligible):
            not_evaluable += 1          # no cited window (amikacin), one dose, or no level
            continue
        fit = refine(rec, pred, [_as_level(r) for r in eligible])
        if fit is None:
            not_fitted += 1
            continue
        target = TARGETS[pred["target"]["target_id"]]
        hit = {name: target_attained(target, steady_state_exposure(**reg, cl_l_h=fit["cl_l_h"],
                                                                   vd_l=fit["vd_l"]))
               for name, reg in (("paedscale", pred["regimen"]), ("prescribed", prescribed))}
        rows.append({"study_id": rec["study_id"], "drug": rec["drug"], **hit})
    n = len(rows)
    return {"status": "run", "n": n, "n_not_fitted": not_fitted,
            "n_not_evaluable": not_evaluable, "rows": rows,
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
    n = len(rows)
    band = BANDS["within_0_67_1_5"]
    return {"n": n, "ratios": rows,
            "within_0_67_1_5": sum(within(r["ratio"], band) for r in rows) / n if n else None}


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
    eligible_records = []
    patients = []                     # (record, prediction, level rows) for analysed patients
    ids = _count(r.get("study_id") for r in records if isinstance(r, dict))
    for rec in records:
        sid = rec.get("study_id") if isinstance(rec, dict) else None
        problems = validate_record(rec)
        if ids.get(sid, 0) > 1:
            problems.append(f"study_id: {sid} appears in {ids[sid]} records")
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
        eligible_records.append(rec)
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
    unplanned = sorted({c for c in caps.values() if c not in GRADE_CAPS})
    if unplanned:
        raise ValueError(f"grade cap {unplanned} is not in the analysis plan (SAP 7f: none, B, "
                         "C); amend the plan before analysing")
    boot = dict(n_boot=n_boot, seed=seed)
    return {
        "flow": {"records": len(records), "data_quality_failures": len(failures),
                 "excluded": len(excluded), "eligible": len(eligible),
                 "abstained": len(abstained), "predicted": len(patients),
                 "no_primary_level": len(no_primary), "primary": len(primary),
                 "excluded_by_reason": _count(e["reason"] for e in excluded),
                 "levels": _level_flow([x for _, _, rows in patients for x in rows])},
        "characteristics": characteristics(eligible_records),
        "data_quality_failures": failures,
        "excluded": excluded,
        "no_primary_level": no_primary,
        "blq_levels": _blq_levels(patients),
        "assumed_term": [rec["study_id"] for rec, pred, _ in patients
                         if any(ASSUMED_TERM in w for w in pred.get("warnings") or [])],
        "abstention": {"n_eligible": len(eligible), "n_abstained": len(abstained),
                       "rate": len(abstained) / len(eligible) if eligible else None,
                       "reasons": abstained},
        "primary": _endpoint(primary, **boot),
        "sensitivity_all_levels": _endpoint(
            [x for _, _, rows in patients for x in rows if x["sensitivity_eligible"]], **boot),
        "subgroups": _by_subgroup(primary, context, **boot),
        "by_grade_cap": {
            **{c: _summary([r for r in primary if caps[r["study_id"]] == c], **boot)
               for c in GRADE_CAPS},
            "aafe_ratio_c_vs_uncapped_or_b": _aafe_ratio(
                [r for r in primary if caps[r["study_id"]] == "C"],
                [r for r in primary if caps[r["study_id"]] in ("uncapped", "B")],
                **boot)},
        "secondary": {
            "bayesian_refinement": _bayesian(patients, refine, **boot),
            "target_attainment": _target_attainment(patients, refine),
            "dose_concordance": _dose_concordance(patients),
        },
    }
