"""The AIIMS study report (issue #19): results.json → report.md, in the order of the SAP."""

from __future__ import annotations

SYNTHETIC_BANNER = (
    "> **SYNTHETIC DATA. These numbers describe a simulated cohort built from PaedScale's own "
    "predictions; they say nothing about how PaedScale performs in real children.** They exist "
    "to prove the analysis code before any patient is enrolled.")


def _pct(x) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def _num(x, fmt=".2f") -> str:
    return "–" if x is None else format(x, fmt)


def _ci(s: dict, key: str, pct: bool) -> str:
    lo, hi = s["ci95"].get(key, (None, None))
    if lo is None:
        return ""
    return f" ({_pct(lo)}–{_pct(hi)})" if pct else f" ({lo:.2f}–{hi:.2f})"


def _table(named: list[tuple[str, dict]]) -> list[str]:
    lines = ["| Set | n | AFE (95% CI) | AAFE (95% CI) | Within 0.67–1.5× | Within 0.8–1.25× |",
             "|---|---|---|---|---|---|"]
    for name, s in named:
        lines.append(
            f"| {name} | {s['n']} | {_num(s['afe'])}{_ci(s, 'afe', False)} | "
            f"{_num(s['aafe'])}{_ci(s, 'aafe', False)} | "
            f"{_pct(s['within_0_67_1_5'])}{_ci(s, 'within_0_67_1_5', True)} | "
            f"{_pct(s['within_0_8_1_25'])}{_ci(s, 'within_0_8_1_25', True)} |")
    return lines


def _ratio(r: dict) -> str:
    lo, hi = r["ci95"]
    if r["ratio"] is None:
        return "not estimable"
    return f"{r['ratio']:.2f}" + (f" (95% CI {lo:.2f}–{hi:.2f})" if lo is not None else "")


def _endpoint_table(ep: dict) -> list[str]:
    return _table([("All drugs", ep["pooled"])] + list(ep["by_drug"].items()))


def _iqr(q) -> str:
    return "–" if q is None else f"{q['median']:.2f} ({q['q1']:.2f}–{q['q3']:.2f})"


def _characteristics_table(table: dict) -> list[str]:
    """TRIPOD+AI 20b / STROBE 14: eligible children, overall and by drug."""
    cols = ["all", *(k for k in table if k != "all")]
    rows = [("Children", lambda t: str(t["n"]))]
    rows += [(f"Unit: {u}", lambda t, u=u: str(t["unit"][u])) for u in table["all"]["unit"]]
    rows += [("Female", lambda t: str(t["sex"]["F"]))]
    rows += [(f"Age group: {g}", lambda t, g=g: str(t["age_group"][g]))
             for g in table["all"]["age_group"]]
    rows += [("Age, years, median (IQR)", lambda t: _iqr(t["age_years"])),
             ("Weight, kg, median (IQR)", lambda t: _iqr(t["weight_kg"])),
             ("ECMO at the first dose", lambda t: str(t["ecmo"])),
             ("Therapeutic hypothermia at the first dose",
              lambda t: str(t["therapeutic_hypothermia"])),
             ("Any coded co-medication", lambda t: str(t["any_comedication"])),
             ("Levels per child, median (IQR)", lambda t: _iqr(t["levels_per_child"])),
             ("Levels, total (below LLOQ)",
              lambda t: f"{t['levels']['total']} ({t['levels']['below_lloq']})"),
             ("Missing height", lambda t: str(t["missing"]["height_cm"])),
             ("Missing creatinine", lambda t: str(t["missing"]["serum_creatinine_mg_dl"])),
             ("Missing gestational age (under 2 years)",
              lambda t: str(t["missing"]["gestational_age_weeks_under_2y"]))]
    head = "| | " + " | ".join("All drugs" if c == "all" else c for c in cols) + " |"
    return [head, "|---" * (len(cols) + 1) + "|",
            *(f"| {name} | " + " | ".join(f(table[c]) for c in cols) + " |"
              for name, f in rows)]


def build_report(results: dict) -> str:
    """Markdown report of one analysis run."""
    flow, sec = results["flow"], results["secondary"]
    source = results.get("source", "unspecified")
    out = ["# PaedScale AIIMS prospective validation: analysis report", ""]
    if source == "synthetic":
        out += [SYNTHETIC_BANNER, ""]
    out += [f"Source: {source}. Bootstrap: {results.get('n_boot', '?')} patient-level "
            f"resamples, seed {results.get('seed', '?')}. Analysis plan: "
            "docs/prospective/sap.md.", "",
            "## Patient flow", "",
            f"- Records received: {flow['records']}",
            f"- Data-quality failures (record not valid or not de-identified; returned to the "
            f"site): {flow['data_quality_failures']}",
            f"- Excluded: {flow['excluded']}",
            *[f"  - {reason}: {n}" for reason, n in flow["excluded_by_reason"].items()],
            f"- Eligible: {flow['eligible']}",
            f"- PaedScale abstained: {flow['abstained']}",
            f"- Predicted: {flow['predicted']}, of whom {flow['no_primary_level']} had no "
            "level that met the primary-set rules",
            f"- In the primary set: {flow['primary']}",
            f"- Levels of the predicted children: {flow['levels']['total']} (below the limit "
            f"of quantification {flow['levels']['below_lloq']}, before the first dose "
            f"{flow['levels']['before_first_dose']}, during an infusion "
            f"{flow['levels']['during_infusion']}, estimated dose or sample time "
            f"{flow['levels']['estimated_time']}, after an ECMO/cooling change "
            f"{flow['levels']['after_ecmo_or_cooling_change']}; meeting the primary-set rules "
            f"{flow['levels']['primary_eligible']}; a level may have several of these)",
            f"- Children under 2 with no gestational age, so assumed term by the engine: "
            f"{len(results['assumed_term'])}",
            f"- Levels below the limit of quantification (no fold error): "
            f"{results['blq_levels']['n']}, of which PaedScale also predicted below the limit: "
            f"{results['blq_levels']['predicted_below_lloq']}", "",
            "## Participant characteristics (eligible children)", "",
            *_characteristics_table(results["characteristics"]), "",
            "## Primary endpoint: a priori prediction of the first eligible level", "",
            *_endpoint_table(results["primary"]), "",
            "![Predicted against observed](fig_predicted_vs_observed.png)", "",
            "## Sensitivity: every quantified level outside an infusion", "",
            *_endpoint_table(results["sensitivity_all_levels"]), "",
            "## Abstention", "",
            f"PaedScale abstained for {results['abstention']['n_abstained']} of "
            f"{results['abstention']['n_eligible']} eligible children "
            f"({_pct(results['abstention']['rate'])}).", ""]
    reasons: dict[str, int] = {}
    for a in results["abstention"]["reasons"]:
        key = a["reason"].split(":")[0][:120]
        reasons[key] = reasons.get(key, 0) + 1
    out += [f"- {n} × {r}" for r, n in sorted(reasons.items(), key=lambda x: -x[1])] + [""]
    sub = results["subgroups"]
    out += ["## (e) Subgroups (primary set)", "",
            *_table([(g, s) for g, s in sub["age_group"].items()]), ""]
    for name in (k for k in sub if k != "age_group"):
        out += [f"**{name.replace('_', ' ')}** (unclassified: {sub[name]['n_unclassified']})", "",
                *_table([("yes", sub[name]["yes"]), ("no", sub[name]["no"])]), ""]
    out += ["![Fold error by age group](fig_fold_error_by_age_group.png)", "",
            "## (f) By the engine's grade cap (primary set)", "",
            "The deterministic path is ungraded; the grade cap the engine sets (critical "
            "illness, interactions) stands in for the A–D grade.", "",
            *_table([(k, v) for k, v in results["by_grade_cap"].items()
                     if k != "aafe_ratio_c_vs_uncapped_or_b" and v["n"]]), "",
            "AAFE ratio, cap C against uncapped or B: "
            f"{_ratio(results['by_grade_cap']['aafe_ratio_c_vs_uncapped_or_b'])}.", "",
            "## Secondary endpoints", "", "### (a) Bayesian refinement of the next level", ""]
    b = sec["bayesian_refinement"]
    if b["status"] == "run":
        out += _table([("Refined (fit to earlier levels)", b["refined"]),
                       ("A priori, same levels", b["a_priori_same_levels"])])
        out += ["", "AAFE ratio, refined against a priori (paired): "
                f"{_ratio(b['aafe_ratio_refined_vs_a_priori'])}. Children not fitted (no "
                f"cited variability): {b['n_not_fitted']}."]
    else:
        out += [f"Pending: {b['reason']}"]
    out += ["", "### (b) Simulated target attainment with each child's fitted PK", ""]
    t = sec["target_attainment"]
    out += ([f"n = {t['n']}: on target under the PaedScale regimen {_pct(t['paedscale_on_target'])}"
             f", under the prescribed regimen {_pct(t['prescribed_on_target'])}. Not evaluable "
             f"(no cited window, a single dose, or no eligible level): {t['n_not_evaluable']}; "
             f"not fitted: {t['n_not_fitted']}."]
            if t["status"] == "run" else [f"Pending: {t['reason']}"])
    c = sec["dose_concordance"]
    out += ["", "### (c) PaedScale starting dose vs the prescribed dose", "",
            f"n = {c['n']}: within 0.67–1.5× {_pct(c['within_0_67_1_5'])}.", ""]
    return "\n".join(out)
