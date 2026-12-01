"""Figures for the AIIMS study report (issue #19; harness only, matplotlib PNG + PDF).

Same palette and styling as the benchmark's figures. The numbers behind each figure are in the
run's results.json.
"""
from __future__ import annotations

from benchmark.figures import BLUE, GRAY, INK, INK2, ORANGE, plt, save_figure, style_axes
from prospective.metrics import BANDS
from prospective.subgroups import AGE_GROUPS

DRUG_STYLE = {"vancomycin": (BLUE, "o"), "gentamicin": (ORANGE, "^"), "amikacin": (GRAY, "s")}
BAND = BANDS["within_0_67_1_5"]


def _save(fig, out, name, label):
    save_figure(fig, out, name, None, study=f"PaedScale AIIMS prospective validation ({label})")


def predicted_vs_observed(rows: list[dict], out: str, label: str) -> None:
    """Each primary-set level: predicted against observed, log-log, with the 0.67–1.5× band."""
    fig, ax = plt.subplots(figsize=(5.6, 5.0))
    style_axes(ax)
    values = [v for r in rows for v in (r["observed_mg_l"], r["predicted_mg_l"])] or [1.0]
    lo, hi = min(values) / 1.5, max(values) * 1.5
    line = [lo, hi]
    ax.fill_between(line, [x * BAND[0] for x in line], [x * BAND[1] for x in line],
                    color="#eef4fc", zorder=0, label=f"Within {BAND[0]:g}–{BAND[1]:g}×")
    ax.plot(line, line, color=INK2, linewidth=0.8)
    for drug, (col, mk) in DRUG_STYLE.items():
        pts = [r for r in rows if r["drug"] == drug]
        ax.scatter([r["observed_mg_l"] for r in pts], [r["predicted_mg_l"] for r in pts], s=18,
                   marker=mk, color=col, edgecolors="white", linewidths=0.5, zorder=3,
                   label=f"{drug} (n={len(pts)})")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_xlabel("Observed level (mg/L)", color=INK)
    ax.set_ylabel("PaedScale a priori prediction (mg/L)", color=INK)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _save(fig, out, "fig_predicted_vs_observed", label)


def fold_error_by_age_group(rows: list[dict], groups: dict[str, str], out: str,
                            label: str) -> None:
    """Primary-set fold errors by pre-specified age group."""
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    style_axes(ax)
    ax.axhspan(*BAND, color="#eef4fc", zorder=0)
    ax.axhline(1.0, color=INK2, linewidth=0.8)
    for i, g in enumerate(AGE_GROUPS):
        pts = [r for r in rows if groups[r["study_id"]] == g]
        for j, r in enumerate(pts):          # deterministic spread within the column
            col, mk = DRUG_STYLE[r["drug"]]
            ax.scatter(i + ((j % 9) - 4) * 0.04, r["fold_error"], s=16, marker=mk, color=col,
                       edgecolors="white", linewidths=0.5, zorder=3)
    ax.set_yscale("log")
    ax.set_xticks(range(len(AGE_GROUPS)))
    ax.set_xticklabels([f"{g}\n(n={sum(groups[r['study_id']] == g for r in rows)})"
                        for g in AGE_GROUPS], fontsize=8)
    ax.set_ylabel("Fold error (predicted ÷ observed)", color=INK)
    _save(fig, out, "fig_fold_error_by_age_group", label)
