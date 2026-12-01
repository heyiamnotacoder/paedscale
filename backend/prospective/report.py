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


def _endpoint_table(ep: dict) -> list[str]:
    return _table([("All drugs", ep["pooled"])] + list(ep["by_drug"].items()))


def build_report(results: dict) -> str:
    """Markdown report of one analysis run."""
    flow, sec = results["flow"], results["secondary"]
    out = ["# PaedScale AIIMS prospective validation: analysis report", ""]
    if results["source"] == "synthetic":
        out += [SYNTHETIC_BANNER, ""]
    out += [f"Source: {results['source']}. Bootstrap: {results['n_boot']} patient-level "
            f"resamples, seed {results['seed']}. Analysis plan: docs/prospective/sap.md.", "",
            "## Patient flow", "",
            f"- Records received: {flow['records']}",
            f"- Data-quality failures (record not valid or not de-identified; returned to the "
            f"site): {flow['data_quality_failures']}",
            f"- Excluded (dialysis/CRRT, or no quantifiable level): {flow['excluded']}",
            f"- Eligible: {flow['eligible']}",
            f"- PaedScale abstained: {flow['abstained']}",
            f"- Predicted: {flow['predicted']}, of whom {flow['no_primary_level']} had no "
            "level that met the primary-set rules",
            f"- In the primary set: {flow['primary']}",
            f"- Levels below the limit of quantification (no fold error): "
            f"{results['blq_levels']['n']}, of which PaedScale also predicted below the limit: "
            f"{results['blq_levels']['predicted_below_lloq']}", "",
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
        reasons[a["reason"].split(":")[0][:120]] = reasons.get(a["reason"].split(":")[0][:120], 0) + 1
    out += [f"- {n} × {r}" for r, n in sorted(reasons.items(), key=lambda x: -x[1])] + [""]
    sub = results["subgroups"]
    out += ["## Subgroups (primary set)", "",
            *_table([(g, s) for g, s in sub["age_group"].items()]), ""]
    for name in (k for k in sub if k != "age_group"):
        out += [f"**{name.replace('_', ' ')}** (unclassified: {sub[name]['n_unclassified']})", "",
                *_table([("yes", sub[name]["yes"]), ("no", sub[name]["no"])]), ""]
    out += ["![Fold error by age group](fig_fold_error_by_age_group.png)", "",
            "## By the engine's grade cap (primary set)", "",
            *_table(list(results["by_grade_cap"].items())), "",
            "## Secondary endpoints", "", "### (a) Bayesian refinement of the next level", ""]
    b = sec["bayesian_refinement"]
    if b["status"] == "run":
        out += _table([("Refined (fit to earlier levels)", b["refined"]),
                       ("A priori, same levels", b["a_priori_same_levels"])])
    else:
        out += [f"Pending: {b['reason']}"]
    out += ["", "### (b) Simulated target attainment with each child's fitted PK", ""]
    t = sec["target_attainment"]
    out += ([f"n = {t['n']}: on target under the PaedScale regimen {_pct(t['paedscale_on_target'])}"
             f", under the prescribed regimen {_pct(t['prescribed_on_target'])}."]
            if t["status"] == "run" else [f"Pending: {t['reason']}"])
    c = sec["dose_concordance"]
    out += ["", "### (c) PaedScale starting dose vs the prescribed dose", "",
            f"n = {c['n']}: within 0.67–1.5× {_pct(c['within_0_67_1_5'])}.", ""]
    return "\n".join(out)
