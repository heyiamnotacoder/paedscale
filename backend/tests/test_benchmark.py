"""
FDA-label benchmark harness (harness only — product code never imports `benchmark`).
Deterministic, no API key, no network: label text is snapshotted in benchmark/labels/.

Run:  python3 -m pytest -q tests/test_benchmark.py
"""

import pytest

from benchmark.growth import median_weight_kg


def test_growth_reference_uses_who_under_five_and_cdc_after():
    # WHO 2006 day-0 medians: boys 3.3464, girls 3.2322 kg -> sex average 3.2893
    assert abs(median_weight_kg(age_days=0) - 3.2893) < 1e-3
    # CDC 2000 at 120.5 months: boys 32.088, girls 33.064 -> 32.576
    assert abs(median_weight_kg(age_days=120.5 * 30.4375) - 32.576) < 1e-2
    # monotone across the WHO -> CDC seam
    assert median_weight_kg(age_days=1850) < median_weight_kg(age_days=1950)


def test_preterm_weight_comes_from_the_preterm_reference():
    w28 = median_weight_kg(age_days=0, gestational_age_weeks=28)
    assert 0.9 < w28 < 1.4, w28            # Fenton 50th centile region at 28 wk
    assert w28 < median_weight_kg(age_days=0, gestational_age_weeks=34)


# ---------------------------------------------------------------------------
# Reference-set integrity: every number is backed by verbatim label text.
# ---------------------------------------------------------------------------
import json
import os
import re

BENCH = os.path.join(os.path.dirname(__file__), "..", "benchmark")


def _refset():
    with open(os.path.join(BENCH, "reference_set.json")) as f:
        return json.load(f)["drugs"]


def _label_text(name):
    with open(os.path.join(BENCH, "labels", name)) as f:
        return " ".join(json.load(f)["sections"].values())


def test_every_reference_number_has_a_verbatim_label_quote():
    for drug, d in _refset().items():
        if not d["included"]:
            assert d["excluded_by"] in {"E1", "E2", "E3", "E4"} and d["reason"], drug
            continue
        text = _label_text(d["label"])
        quotes = [d["fe"]["quote"], d["adult"]["quote"]] + [b["quote"] for b in d["bands"]]
        for q in quotes:
            assert q and q in text, (drug, q[:80])


def test_reference_doses_sit_inside_their_labeled_ranges():
    for drug, d in _refset().items():
        if not d["included"]:
            continue
        lo, hi = d["adult"]["range_daily"]
        assert lo <= d["adult"]["daily"] <= hi, drug
        assert d["bands"], drug
        for b in d["bands"]:
            lo, hi = b["range_per_kg_daily"]
            assert lo <= b["ref_per_kg_daily"] <= hi, (drug, b["id"])
            assert 0 <= b["pna_days"][0] <= b["pna_days"][1] <= 18 * 365.25, (drug, b["id"])


def test_model_inputs_follow_the_protocol_class_rule():
    rule = {"aminoglycoside": "cmax", "beta-lactam": "time_mic"}
    for drug, d in _refset().items():
        if d["included"]:
            assert d["target_metric"] == rule.get(d["class"], "css"), drug
            assert 0.0 <= d["fe"]["value"] <= 1.0, drug
            assert d["nonrenal_enzyme"] in (None, "cyp3a4", "ugt2b7"), drug


def test_product_code_never_imports_the_benchmark_or_eval_data():
    root = os.path.join(os.path.dirname(__file__), "..")
    for pkg in ("engine", "agents", "api", "retrieval"):
        for dirpath, _, files in os.walk(os.path.join(root, pkg)):
            for fn in files:
                if fn.endswith(".py"):
                    src = open(os.path.join(dirpath, fn)).read()
                    assert not re.search(r"^\s*(from|import)\s+benchmark\b", src, re.M), fn


# ---------------------------------------------------------------------------
# Scaling methods (identical inputs for all) and endpoint arithmetic.
# ---------------------------------------------------------------------------
from benchmark.methods import METHODS, predict_band, virtual_patients
from benchmark.metrics import cluster_bootstrap_ci, summarize

CSS_DRUG = {"target_metric": "css", "fe": {"value": 0.9}, "nonrenal_enzyme": None,
            "adult": {"daily": 700.0}}
CMAX_DRUG = dict(CSS_DRUG, target_metric="cmax")
BAND_6Y = {"pna_days": [6 * 365.25, 6 * 365.25], "ga_weeks": None}
BAND_NEO = {"pna_days": [0, 7], "ga_weeks": None}


def test_virtual_patients_use_a_log_spaced_grid_inside_the_band():
    pts = virtual_patients(BAND_NEO)
    ages = [p["pna_days"] for p in pts]
    assert len(pts) == 7 and ages[0] == 1.0 and abs(ages[-1] - 7.0) < 1e-9
    assert all(b > a for a, b in zip(ages, ages[1:]))
    assert len(virtual_patients(BAND_6Y)) == 1


def test_weight_linear_is_the_adult_mg_per_kg_at_any_age():
    assert abs(predict_band("weight_linear", CSS_DRUG, BAND_NEO) - 10.0) < 1e-9
    assert abs(predict_band("weight_linear", CSS_DRUG, BAND_6Y) - 10.0) < 1e-9


def test_allometry_gives_more_per_kg_to_smaller_children():
    w = virtual_patients(BAND_6Y)[0]["weight_kg"]
    expected = 10.0 * (w / 70.0) ** -0.25
    assert abs(predict_band("allometry", CSS_DRUG, BAND_6Y) - expected) < 1e-9


def test_paedscale_ties_weight_linear_for_cmax_drugs():
    for band in (BAND_NEO, BAND_6Y):
        assert abs(predict_band("paedscale", CMAX_DRUG, band) - predict_band("weight_linear", CMAX_DRUG, band)) < 1e-9
        assert abs(predict_band("allometry_class", CMAX_DRUG, band) - predict_band("weight_linear", CMAX_DRUG, band)) < 1e-9


def test_paedscale_differs_from_allometry_class_only_by_maturation():
    # A newborn on the steep GFR curve gets far less than size-only allometry...
    assert predict_band("paedscale", CSS_DRUG, BAND_NEO) < 0.6 * predict_band("allometry_class", CSS_DRUG, BAND_NEO)
    # ...an adolescent on the plateau gets essentially the same.
    teen = {"pna_days": [15 * 365.25, 15 * 365.25], "ga_weeks": None}
    assert abs(predict_band("paedscale", CSS_DRUG, teen) / predict_band("allometry_class", CSS_DRUG, teen) - 1) < 0.01
    assert set(METHODS) == {"weight_linear", "bsa", "allometry", "allometry_class", "paedscale"}


def test_endpoint_arithmetic_on_a_worked_example():
    rows = [{"drug": "a", "fe": 2.0}, {"drug": "a", "fe": 0.5}]
    s = summarize(rows)
    assert abs(s["aafe"] - 2.0) < 1e-9 and abs(s["afe"] - 1.0) < 1e-9
    assert s["within_2"] == 1.0 and s["within_1_5"] == 0.0


def test_aggregation_is_drug_weighted():
    rows = [{"drug": "a", "fe": 1.0}, {"drug": "a", "fe": 1.0}, {"drug": "b", "fe": 10.0}]
    assert abs(summarize(rows)["aafe"] - 10 ** 0.5) < 1e-9          # (0 + 1) / 2 drugs
    assert abs(summarize(rows, weight="pair")["aafe"] - 10 ** (1 / 3)) < 1e-9


def test_cluster_bootstrap_is_seeded_and_brackets_the_estimate():
    rows = [{"drug": d, "fe": f} for d, f in zip("abcdefgh", [1.1, 0.8, 1.6, 0.9, 1.3, 2.2, 0.7, 1.0])]
    stat = lambda rs: summarize(rs)["aafe"]
    a = cluster_bootstrap_ci(rows, stat, n_boot=2000, seed=3)
    b = cluster_bootstrap_ci(rows, stat, n_boot=2000, seed=3)
    assert a == b and a["lo"] <= stat(rows) <= a["hi"] and a["n_clusters"] == 8


# ---------------------------------------------------------------------------
# Scoring + analysis pipeline on a synthetic reference set (independent truth).
# ---------------------------------------------------------------------------
from benchmark.run import analyze, ich_stratum, score

SYNTH = {
    # reference doses set to exactly weight-linear (10 mg/kg/day) -> linear FE = 1
    "linear_truth": {"included": True, "label": "-", "class": "x", "target_metric": "css", "unit": "mg",
                     "fe": {"value": 0.9, "flags": []}, "nonrenal_enzyme": None,
                     "adult": {"daily": 700.0}, "renal_mechanism": {"value": "glomerular_filtration"},
                     "bands": [{"id": "neo", "pna_days": [0, 7], "ga_weeks": None, "ref_per_kg_daily": 10.0,
                                "range_per_kg_daily": [8, 12], "flags": []},
                               {"id": "child", "pna_days": [365.25, 5844], "ga_weeks": None,
                                "ref_per_kg_daily": 10.0, "range_per_kg_daily": [10, 10], "flags": []}]},
    "skip_me": {"included": False, "excluded_by": "E1", "reason": "test"},
}


def test_ich_strata_follow_e11():
    assert ich_stratum({"pna_days": [0, 7], "ga_weeks": 30}) == "preterm_newborn"
    assert ich_stratum({"pna_days": [0, 7], "ga_weeks": None}) == "term_newborn"
    assert ich_stratum({"pna_days": [30.4375, 365.25], "ga_weeks": None}) == "infant_toddler"
    assert ich_stratum({"pna_days": [2 * 365.25, 11 * 365.25], "ga_weeks": None}) == "child"
    assert ich_stratum({"pna_days": [12 * 365.25, 17 * 365.25], "ga_weeks": None}) == "adolescent"


def test_score_emits_one_row_per_method_band_and_skips_exclusions():
    rows = score(SYNTH)
    assert len(rows) == 2 * 5 and {r["drug"] for r in rows} == {"linear_truth"}
    lin = [r for r in rows if r["method"] == "weight_linear"]
    assert all(abs(r["fe"] - 1.0) < 1e-12 for r in lin)
    assert [r["in_range"] for r in lin] == [True, True]


def test_analyze_reports_hypotheses_with_cluster_counts():
    res = analyze(score(SYNTH), n_boot=200)
    h1 = res["hypotheses"]["H1"]
    assert h1["comparator"] == "allometry_class" and h1["n_clusters"] == 1
    assert abs(res["by_method"]["all"]["weight_linear"]["aafe"] - 1.0) < 1e-12


# ---------------------------------------------------------------------------
# Review fixes (pre-scoring).
# ---------------------------------------------------------------------------
from benchmark.methods import pathway_fractions


def test_preterm_weight_has_no_drop_at_the_term_handover():
    prev = median_weight_kg(0, gestational_age_weeks=30)
    for day in range(1, 200):
        w = median_weight_kg(day, gestational_age_weeks=30)
        assert w >= prev * 0.999, (day, prev, w)
        prev = w


def test_ga_shift_moves_preterm_bands_only():
    pre = {"pna_days": [0, 7], "ga_weeks": 32}
    term_defined = {"pna_days": [0, 28], "ga_weeks": 37}
    assert virtual_patients(pre, ga_shift=2)[0]["ga_weeks"] == 34
    assert virtual_patients(term_defined, ga_shift=2)[0]["ga_weeks"] == 37
    assert virtual_patients(BAND_NEO, ga_shift=2)[0]["ga_weeks"] == 40


def test_fm_maps_fe_to_gfr_and_the_rest_to_the_named_enzyme():
    assert pathway_fractions({"fe": {"value": 0.29}, "nonrenal_enzyme": "ugt2b7"}) == {"renal_gfr": 0.29, "ugt2b7": 0.71}
    assert pathway_fractions({"fe": {"value": 0.0}, "nonrenal_enzyme": "cyp3a4"}) == {"cyp3a4": 1.0}
    assert pathway_fractions({"fe": {"value": 0.66}, "nonrenal_enzyme": None}) == {"renal_gfr": 0.66}


def test_concordance_band_uses_the_documented_0_67_bound():
    assert summarize([{"drug": "a", "fe": 0.67}])["within_1_5"] == 1.0
    assert summarize([{"drug": "a", "fe": 0.669}])["within_1_5"] == 0.0


def test_bca_agrees_with_scipy_when_each_cluster_is_one_row():
    import numpy as np
    from scipy.stats import bootstrap
    vals = [0.12, -0.30, 0.05, 0.41, -0.08, 0.22, 0.17, -0.15, 0.33, 0.02, 0.27, -0.21]
    rows = [{"drug": str(i), "x": v} for i, v in enumerate(vals)]
    ours = cluster_bootstrap_ci(rows, lambda rs: sum(r["x"] for r in rs) / len(rs), n_boot=20000, seed=5)
    ref = bootstrap((np.array(vals),), np.mean, method="BCa", n_resamples=20000,
                    random_state=np.random.default_rng(5)).confidence_interval
    assert ours["method"] == "bca"
    assert abs(ours["lo"] - ref.low) < 0.02 and abs(ours["hi"] - ref.high) < 0.02, (ours, ref)


# ---------------------------------------------------------------------------
# Review fixes for 541ed77 (pre-scoring).
# ---------------------------------------------------------------------------
def test_cluster_bootstrap_keeps_a_drug_drawn_twice_as_two_clusters():
    # Every resample draws k clusters with replacement; duplicates must stay separate,
    # so a drug-count statistic is exactly k in every replicate.
    rows = [{"drug": d, "fe": 1.0} for d in "abcde" for _ in range(2)]
    n_drugs = lambda rs: float(summarize(rs)["n_drugs"])
    ci = cluster_bootstrap_ci(rows, n_drugs, n_boot=300, seed=1)
    assert ci["lo"] == ci["hi"] == 5.0


def _cmax_drug():
    d = json.loads(json.dumps(SYNTH["linear_truth"]))
    d["target_metric"] = "cmax"
    return d


def test_compare_reports_volume_matched_ties_instead_of_dropping_them():
    from benchmark.run import compare
    rows = score({"amg": _cmax_drug(), "lin": SYNTH["linear_truth"]}, methods=("paedscale", "allometry_class"))
    c = compare(rows, "paedscale", "allometry_class", n_boot=50)
    assert c["n_tied_drugs"] == 1 and c["n_tied_pairs"] == 2


def _drug_with(mech=None, band_flags=(), fe_flags=(), adult_flags=()):
    d = json.loads(json.dumps(SYNTH["linear_truth"]))
    d["renal_mechanism"] = {"value": mech}
    d["fe"]["flags"], d["adult"]["flags"] = list(fe_flags), list(adult_flags)
    for b in d["bands"]:
        b["flags"] = list(band_flags)
    return d


def test_s9_keeps_only_drugs_whose_label_names_filtration_without_secretion():
    from benchmark.run import SUBSETS
    keep = SUBSETS["S9_gfr_only_renal"]
    b = {"flags": []}
    assert keep("x", _drug_with("glomerular_filtration"), b)
    for mech in ("secretion", "unspecified", "not_renal_predominant"):
        assert not keep("x", _drug_with(mech), b), mech


def test_s2_excludes_exactly_the_flags_the_protocol_lists():
    from benchmark.run import SUBSETS
    keep = SUBSETS["S2_exclude_mismatch_qualitative_upto"]
    for flag_kw in ({"band_flags": ["indication_mismatch"]}, {"fe_flags": ["fe_qualitative"]},
                    {"band_flags": ["up_to"]}, {"adult_flags": ["adult_up_to"]}):
        dd = _drug_with(**flag_kw)
        assert not keep("x", dd, dd["bands"][0]), flag_kw
    dd = _drug_with(fe_flags=["fe_not_in_label"])
    assert keep("x", dd, dd["bands"][0])


def _three_drug_set():
    neo_only = json.loads(json.dumps(SYNTH["linear_truth"]))
    neo_only["fe"]["value"] = 0.5
    return {"a": SYNTH["linear_truth"], "b": _drug_with("secretion"), "c": neo_only}


def test_s6_leave_one_out_covers_the_newborn_primary_and_all_ages():
    from benchmark.run import sensitivity
    s6 = sensitivity(_three_drug_set(), n_boot=50)["S6_leave_one_drug_out"]
    for pop in ("newborn", "all"):
        assert set(s6[pop]["by_left_out_drug"]) == {"a", "b", "c"}
        assert s6[pop]["min"] <= s6[pop]["max"]


def test_every_reported_summary_gets_a_full_bootstrap_ci():
    res = analyze(score(_three_drug_set()), n_boot=60)
    tables = [res["by_method"][pop] for pop in ("all", "under2", "newborn")] + list(res["by_stratum"].values())
    for t in tables:
        for s in t.values():
            assert s["ci_n_boot"] == 60
            for k in ("aafe", "afe", "within_1_5", "within_2", "within_label_range"):
                lo, hi = s[k + "_ci95"]
                assert lo <= hi, k


def test_provenance_records_commit_tree_state_settings_and_versions():
    from benchmark.run import SEED, provenance
    p = provenance(n_boot=123)
    assert re.fullmatch(r"[0-9a-f]{40}", p["engine_commit"])
    assert isinstance(p["working_tree_dirty"], bool)
    assert p["n_boot"] == 123 and p["seed"] == SEED
    assert {"python", "scipy", "matplotlib"} <= set(p["versions"])


def test_pairs_csv_carries_the_provenance_line(tmp_path):
    from benchmark.run import write_pairs_csv
    path = tmp_path / "pairs.csv"
    write_pairs_csv(score(SYNTH), str(path), {"engine_commit": "abc", "working_tree_dirty": False})
    first, header = path.read_text().splitlines()[:2]
    assert first.startswith("# ") and "engine_commit=abc" in first and header.startswith("drug,band")


def test_figures_render_even_when_a_bca_interval_excludes_its_estimate(tmp_path):
    from benchmark import figures
    rows = score(_three_drug_set())
    res = analyze(rows, n_boot=40)
    h3 = res["hypotheses"]["H3"]
    h3["ci95"] = [h3["mean_abs_log10_diff"] + 0.01, h3["mean_abs_log10_diff"] + 0.02]  # BCa can do this
    figures.make_all(rows, res, str(tmp_path))
    names = {p.name for p in tmp_path.iterdir()}
    for n in ("fig1_maturation_curves", "fig2_fold_error_by_stratum", "fig3_paired_difference_by_drug"):
        assert {n + ".png", n + ".pdf"} <= names


def test_concordance_band_is_one_constant_shared_by_metrics_and_figures():
    from benchmark import figures, metrics
    assert metrics.CONCORDANCE_BAND == (0.67, 1.5)
    assert figures.CONCORDANCE_BAND is metrics.CONCORDANCE_BAND


def _label(*names, version="1", set_id="s", eff="20260101", da="pediatric patients"):
    return {"openfda": {"generic_name": list(names)}, "version": version, "set_id": set_id,
            "effective_time": eff, "dosage_and_administration": [da]}


def test_label_selection_drops_combination_products_but_keeps_salts_and_diluents():
    from benchmark.curation.fetch_labels import same_active_ingredient
    assert same_active_ingredient("ampicillin", _label("AMPICILLIN SODIUM"))
    assert same_active_ingredient("cefazolin", _label("CEFAZOLIN SODIUM AND DEXTROSE"))
    assert same_active_ingredient("piperacillin and tazobactam", _label("PIPERACILLIN AND TAZOBACTAM"))
    assert not same_active_ingredient("ampicillin", _label("AMPICILLIN AND SULBACTAM"))
    assert not same_active_ingredient("fentanyl", _label("FENTANYL CITRATE AND BUPIVACAINE"))


def test_label_selection_breaks_effective_time_ties_by_version_then_set_id():
    from benchmark.curation.fetch_labels import select
    a = _label("X", version="9", set_id="a")
    b = _label("X", version="10", set_id="b")   # numeric, not string, comparison of version
    c = _label("X", version="10", set_id="c")
    assert select([a, b, c])["set_id"] == "c" and select([a, b])["set_id"] == "b"


def test_active_ingredient_match_ignores_dosage_form_qualifiers_and_is_one_to_one():
    from benchmark.curation.fetch_labels import same_active_ingredient
    assert same_active_ingredient("vancomycin", _label("VANCOMYCIN INJECTION, USP"))
    assert not same_active_ingredient("sand", _label("SANDOSTATIN"))               # whole words only
    assert not same_active_ingredient("piperacillin and tazobactam", _label("PIPERACILLIN"))
    assert not same_active_ingredient("ampicillin", _label("AMPICILLIN SODIUM, SULBACTAM SODIUM"))


def test_provenance_survives_a_missing_git_checkout(monkeypatch):
    import subprocess
    from benchmark import run
    def boom(*a, **k):
        raise FileNotFoundError("git")
    monkeypatch.setattr(subprocess, "check_output", boom)
    p = run.provenance(n_boot=1)
    assert p["engine_commit"] == "unknown" and p["working_tree_dirty"] is None


def test_by_method_without_bootstrap_reports_no_intervals():
    from benchmark.run import by_method
    s = by_method(score(SYNTH), n_boot=0)["paedscale"]
    assert s["aafe_ci95"] is None and s["ci_n_boot"] == 0


def test_uncertainty_coverage_is_drug_weighted_with_a_clustered_ci(monkeypatch):
    # Fixed interval [9, 11] mg/kg/day: drug "a" has two bands inside it, drug "b" one outside.
    # Drug-weighted coverage is (1 + 0) / 2 = 0.5; pair-weighting would give 2/3.
    import engine.uncertainty
    from benchmark.run import uncertainty_coverage
    fixed = {"dose_mg_per_kg_per_day": {"p05": 9.0, "p50": 10.0, "p95": 11.0}}
    monkeypatch.setattr(engine.uncertainty, "dose_uncertainty_interval", lambda **kw: fixed)
    a = json.loads(json.dumps(SYNTH["linear_truth"]))
    b = json.loads(json.dumps(SYNTH["linear_truth"]))
    b["bands"] = [dict(b["bands"][0], ref_per_kg_daily=100.0)]
    c = uncertainty_coverage({"a": a, "b": b}, n_boot=50)
    assert c["n_bands"] == 3 and c["n_drugs"] == 2 and c["coverage_90"] == 0.5
    lo, hi = c["coverage_90_ci95"]
    assert 0.0 <= lo <= hi <= 1.0


def test_active_ingredient_match_drops_strength_and_premix_components():
    from benchmark.curation.fetch_labels import same_active_ingredient
    assert same_active_ingredient("heparin", _label("HEPARIN SODIUM, 1,000 UNITS"))
    assert same_active_ingredient("cefazolin", _label("CEFAZOLIN, IN DEXTROSE"))
    assert same_active_ingredient("vancomycin", _label("VANCOMYCIN INJECTION, STERILE"))
    assert not same_active_ingredient("cefazolin", _label("CEFAZOLIN, LIDOCAINE"))


def test_uncertainty_coverage_counts_blocked_bands_and_reports_a_true_median(monkeypatch):
    import engine.uncertainty
    from benchmark.run import uncertainty_coverage
    widths = iter([1.1, 1.3, None])   # third band: blocked point estimate -> no interval
    def fake(**kw):
        w = next(widths)
        return None if w is None else {"dose_mg_per_kg_per_day": {"p05": 10.0, "p50": 10.0 * w ** 0.5, "p95": 10.0 * w}}
    monkeypatch.setattr(engine.uncertainty, "dose_uncertainty_interval", fake)
    d = json.loads(json.dumps(SYNTH["linear_truth"]))
    d["bands"].append(dict(d["bands"][0], id="extra"))
    c = uncertainty_coverage({"a": d}, n_boot=20)
    assert c["n_bands"] == 2 and c["n_bands_blocked"] == 1
    assert abs(c["median_fold_width"] - 1.2) < 1e-9
    assert c["coverage_90_ci_method"] in ("bca", "percentile")


def test_active_ingredient_match_handles_strengths_before_diluents_and_hyphens():
    from benchmark.curation.fetch_labels import same_active_ingredient
    assert same_active_ingredient("gentamicin", _label("GENTAMICIN SULFATE, IN 0.9% SODIUM CHLORIDE"))
    assert same_active_ingredient("cefazolin", _label("CEFAZOLIN SODIUM, 5% DEXTROSE"))
    assert same_active_ingredient("heparin", _label("HEPARIN SODIUM, 5,000 USP UNITS PER ML"))
    assert not same_active_ingredient("cefazolin", _label("CEFAZOLIN, DEXTROSE-FREE LIDOCAINE"))


def test_uncertainty_coverage_survives_every_band_blocked(monkeypatch):
    import engine.uncertainty
    from benchmark.run import uncertainty_coverage
    monkeypatch.setattr(engine.uncertainty, "dose_uncertainty_interval", lambda **kw: None)
    c = uncertainty_coverage({"a": SYNTH["linear_truth"]}, n_boot=20)
    assert c["n_bands"] == 0 and c["n_bands_blocked"] == 2 and c["coverage_90"] is None


def test_figures_keep_every_point_visible_and_use_plain_ratio_ticks(tmp_path, monkeypatch):
    """Fig 2: the legend sits outside the plot and the y range holds every fold error.
    Fig 3: the ratio axis is labelled with plain numbers, not powers of ten."""
    from benchmark import figures
    saved = {}
    monkeypatch.setattr(figures, "save_figure", lambda fig, out, name, prov=None, **kw: saved.__setitem__(name, fig))
    rows = score(_three_drug_set())
    rows.append({**rows[0], "fe": 7.5})            # a far outlier must stay in view
    res = analyze(rows, n_boot=40)
    figures.fold_error_by_stratum(rows, str(tmp_path))
    figures.paired_difference_forest(res, str(tmp_path))
    ax2 = saved["fig2_fold_error_by_stratum"].axes[0]
    lo, hi = ax2.get_ylim()
    assert lo <= min(r["fe"] for r in rows) and hi >= 7.5
    leg = ax2.get_legend()
    fig2 = saved["fig2_fold_error_by_stratum"]
    fig2.canvas.draw()
    assert leg.get_window_extent().y1 <= ax2.get_window_extent().y0   # legend below the axes
    ax3 = saved["fig3_paired_difference_by_drug"].axes[0]
    saved["fig3_paired_difference_by_drug"].canvas.draw()
    labels = [t.get_text() for t in ax3.get_xticklabels() + ax3.get_xticklabels(minor=True) if t.get_text()]
    assert labels and not any("10^" in s or "times" in s or "{" in s for s in labels)


def test_the_engine_reproduces_the_committed_label_pairs(tmp_path):
    """Evaluation 1 was scored once (PROTOCOL.md). An engine change that moves any committed
    prediction fails here, so re-scoring is a deliberate act, not something CI hides."""
    import csv
    import os

    from benchmark.run import OUT, load_reference_set, write_pairs_csv
    from benchmark.run import score as score_refset
    path = tmp_path / "pairs.csv"
    write_pairs_csv(score_refset(load_reference_set()), str(path),
                    {"engine_commit": "test", "working_tree_dirty": False})

    def read(p):
        with open(p, encoding="utf-8") as f:
            return list(csv.DictReader(line for line in f if not line.startswith("#")))
    got, want = read(path), read(os.path.join(OUT, "pairs.csv"))
    assert len(got) == len(want)
    for g, w in zip(got, want):
        for k in w:                              # pred/fe are written to 6 significant figures
            if k in ("pred", "fe"):
                assert float(g[k]) == pytest.approx(float(w[k]), rel=1e-5), (k, w)
            else:
                assert g[k] == w[k], (k, w)
