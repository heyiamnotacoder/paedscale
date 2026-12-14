"""Run from the repo root: python3 -m pytest -q paper/test_build.py"""
import math

import pytest

from paper import build


def test_every_placeholder_is_filled_and_an_unknown_one_stops_the_build():
    assert build.render("AAFE {{a}} and {{b}}", {"a": "1.2", "b": "x"}) == "AAFE 1.2 and x"
    with pytest.raises(KeyError, match="missing"):
        build.render("{{missing}}", {})


def test_a_log10_difference_and_its_interval_read_as_a_ratio():
    # mean log10 difference log10(0.8); CI from log10(0.5) to 0 -> ratio 0.80 (0.50-1.00)
    h = {"mean_abs_log10_diff": math.log10(0.8), "ci95": [math.log10(0.5), 0.0]}
    assert build.ratio_with_ci(h) == "0.80 (95% CI 0.50–1.00)"


def test_an_interval_that_barely_crosses_one_is_not_rounded_onto_it():
    h = {"mean_abs_log10_diff": math.log10(0.91), "ci95": [math.log10(0.80), 0.00016]}
    assert build.ratio_with_ci(h) == "0.91 (95% CI 0.80–1.0004)"


def test_a_table_cell_gives_the_interval_without_repeating_its_name():
    h = {"mean_abs_log10_diff": math.log10(0.8), "ci95": [math.log10(0.5), 0.0]}
    assert build.ratio_with_ci(h, label=False) == "0.80 (0.50–1.00)"


def test_the_manuscript_fills_from_the_committed_benchmark_outputs():
    """Every placeholder in the manuscript has a value in the committed results."""
    import json
    import os
    with open(os.path.join(build.OUTPUT, "results.json")) as f:
        results = json.load(f)
    with open(os.path.join(build.BENCH, "reference_set.json")) as f:
        refset = json.load(f)
    with open(os.path.join(build.HERE, "manuscript.md")) as f:
        text = build.render_manuscript(f.read(), build.all_values(results, refset, *build.load_external()))
    assert "{{" not in text and "0.77 (95% CI 0.58–0.96)" in text and "0.61 (95% CI 0.50–0.79)" in text


def _committed():
    import json
    import os
    with open(os.path.join(build.OUTPUT, "results.json")) as f:
        results = json.load(f)
    with open(os.path.join(build.BENCH, "reference_set.json")) as f:
        refset = json.load(f)
    return results, refset


def test_fractions_excreted_keep_three_decimals_and_say_when_imputed():
    results, refset = _committed()
    table = build.drug_table(refset)
    assert "| meropenem |" in table and "0.625" in table
    assert "0.900 (qualitative)" in table          # ampicillin: protocol default for a qualitative label


def test_the_method_tables_report_every_prespecified_secondary_endpoint():
    results, refset = _committed()
    head = build.method_table(results, "newborn").splitlines()[0]
    assert "Within labeled range" in head and "Pair-weighted AAFE" in head


def test_a_sensitivity_analysis_without_a_label_stops_the_build():
    import copy
    import pytest
    results, refset = _committed()
    r = copy.deepcopy(results)
    r["sensitivity"]["S11_new"] = r["sensitivity"]["S1_exclude_mgkg_shared"]
    with pytest.raises(KeyError, match="S11_new"):
        build.sensitivity_table(r, _ext())


def _ext():
    import json
    import os
    with open(os.path.join(build.EXT_OUTPUT, "results.json")) as f:
        return json.load(f)


def test_the_external_flow_counts_come_from_the_snapshot_and_the_final_record():
    flow = build.external_flow(build.EXT)
    assert flow["drugs"] == 20
    assert flow["ped_screened"] <= flow["ped_prefilter"] <= flow["ped_hits"]
    assert flow["ped_included"] == 69 and flow["adult_included"] == 34
    assert sum(flow["ped_reasons"].values()) == flow["ped_screened"] - flow["ped_included"]


def test_the_hypothesis_table_holds_both_studies():
    results, _ = _committed()
    table = build.hypothesis_table(results, _ext())
    assert table.count("\n") == 6                       # header, rule, H1–H3, HE1–HE2
    assert "| HE1 |" in table and "Children under 2 years" in table


def test_the_external_method_table_lists_four_methods_for_two_populations():
    table = build.external_method_table(_ext())
    assert table.count("\n") == 5 and "| PaedScale |" in table and "Allometry" in table


def test_the_sensitivity_table_has_a_row_for_every_analysis_of_both_studies():
    results, _ = _committed()
    table = build.sensitivity_table(results, _ext())
    for k in ("E1", "E6", "E9", "S1", "S10"):
        assert f"| {k} " in table


def test_the_word_count_skips_tables_figures_and_captions():
    md = "# Abstract\nx y\n# Introduction\none two\n| a | b |\n![cap](f.png)\nTable: **T1.** c\n# Declarations\nz"
    assert build.word_count(md) == 4          # "#", "Introduction", "one", "two"


def test_the_clearance_validation_read_every_prefiltered_pediatric_abstract():
    flow = build.external_flow(build.EXT)
    assert flow["ped_screened"] == flow["ped_prefilter"]     # the manuscript says no list stopped early


def test_exclusion_reasons_are_grouped_by_what_failed():
    g = build._reason_group
    assert g("CL/F: oral apparent clearance only") == g("P1: intramuscular administration")
    assert g("P1: pregnant women, not patients under 18") != g("CL/F: oral")
    assert g("not total IV CL: per 70 kg without age") != g("range only: CL 0.1-0.3")
    assert g("P4/P2: single child with stated renal impairment") == g("P4: ECMO")
    assert g("no age: GA only") != g("P2: no numeric clearance")


def test_lists_end_with_and():
    assert build._and(["a", "b", "c"]) == "a, b and c"
    assert build._and(["a"]) == "a" and build._and([]) == "none"


def test_the_bjcp_limits_are_checked_on_the_rendered_manuscript():
    import os
    results, refset = _committed()
    with open(os.path.join(build.HERE, "manuscript.md")) as f:
        text = build.render_manuscript(f.read(), build.all_values(results, refset, *build.load_external()))
    assert build.bjcp_problems(text) == []
    assert build.bjcp_problems(text.replace("**Aim.**", "**Aims.**"))         # a missing heading is caught


def test_outputs_from_a_dirty_tree_stop_the_build():
    with pytest.raises(ValueError, match="dirty"):
        build.check_provenance({"working_tree_dirty": True, "engine_commit": "x"})


def test_the_clearance_strata_use_the_clearance_protocol_ages():
    assert "12–17" in build.external_stratum_table(_ext())


def test_table_s1_uses_words_not_code_names():
    results, refset = _committed()
    t = build.drug_table(refset)
    assert "css" not in t and "cyp3a4" not in t and "Average concentration" in t


def test_a_recorded_value_without_a_display_name_is_shown_as_recorded():
    refset = {"drugs": {"x": {"included": True, "class": "other", "target_metric": "auc",
                              "fe": {"value": 0.5}, "nonrenal_enzyme": "cyp2d6", "bands": []}}}
    t = build.drug_table(refset)
    assert "| cyp2d6 |" in t and "auc" in t.lower()


def test_a_drug_with_no_non_renal_enzyme_shows_a_dash():
    refset = {"drugs": {"x": {"included": True, "class": "other", "target_metric": "css",
                              "fe": {"value": 0.9}, "bands": []}}}
    assert "| — |" in build.drug_table(refset)


def test_label_criteria_are_renamed_l_without_touching_other_letters():
    t = build.exclusion_table({"excluded": {"x": {"criterion": "E2 and E1", "reason": "Every E1 dose"}}})
    assert "| L2 and L1 | Every E1 dose |" in t


def test_a_hypothesis_verdict_is_read_from_the_results():
    he = {"confirmatory": True, "success": False, "tested": None}
    assert build._status(he) == "confirmatory" and build._status({}) == "descriptive"
    assert build._verdict(he) == "did not succeed" and build._verdict({"success": True}) == "succeeded"


def test_he2_is_reported_as_untested_when_he1_failed():
    assert "not tested" in build._he2_sentence({"tested": False, "success": None}, "0.9")
    assert "also succeeded" in build._he2_sentence({"tested": True, "success": True}, "0.7")
    assert "did not succeed" in build._he2_sentence({"tested": True, "success": False}, "0.9")


def test_a_reason_outside_every_group_stops_the_build():
    with pytest.raises(ValueError, match="no group"):
        build._reason_group("Q9: something new")
    assert build._reason_group("P1/P2: review") == build._reason_group("P1: review")


def test_outputs_made_with_different_software_versions_stop_the_build():
    results, refset = _committed()
    ext, agreement, flow = build.load_external()
    ext = {**ext, "provenance": {**ext["provenance"], "versions": {"python": "0"}}}
    with pytest.raises(ValueError, match="software versions"):
        build.all_values(results, refset, ext, agreement, flow)


def test_a_missing_title_is_a_problem_not_a_crash():
    assert "title" in " ".join(build.bjcp_problems("---\n---\n# Abstract\n# Introduction\n# Declarations\n"
                                                    "# Supporting information\n"))


def test_supporting_figures_take_the_right_plural():
    assert build._n_of(1, "figure") == "1 figure" and build._n_of(2, "figure") == "2 figures"


def test_the_external_method_table_reports_the_share_within_1_5_fold():
    assert "0.67–1.5" in build.external_method_table(_ext()).splitlines()[0]


def test_drugs_take_their_international_nonproprietary_names():
    assert build.drug_name("acyclovir") == "aciclovir" and build.drug_name("penicillin_g") == "benzylpenicillin"


def test_an_afe_interval_that_barely_crosses_one_is_not_rounded_onto_it():
    assert build._fold(0.83, [0.643, 1.0019]) == "0.83 (0.64–1.0019)"


def test_the_extension_flow_counts_without_grouping_reasons():
    flow = build.external_flow(build.EXTENSION, group_reasons=False)
    assert flow["drugs"] == 10 and flow["ped_hits"] == 197 and flow["ped_prefilter"] == 103
    assert "ped_reasons" not in flow


def test_extension_values_come_from_the_extension_outputs():
    v = build.extension_values(build.load_extension())
    assert v["xt_n_candidates"] == 12 and v["xt_n_included"] == 10 and v["xt_n_e3"] == 7
    assert v["xt_excluded"] == "alfentanil and linezolid"
    assert v["xt_e3_fail"] == "cefotaxime, ceftriaxone and metronidazole"
    assert v["xt_no_adult"] == "cefazolin, ganciclovir, levofloxacin and sufentanil"
    assert v["xt_no_ped"] == "digoxin" and v["xt_scored"] == "fentanyl and milrinone"
    assert v["xt_kappa"] == "0.95" and v["xt_both_read"] == 276
    assert v["xt_xe1_ratio"].startswith("0.82") and v["xt_xs1_ratio"].startswith("0.90")
    assert v["xt_pe1_ratio"].startswith("0.64") and v["xt_r1_he1_ratio"].startswith("0.61")
    assert v["xt_fentanyl_newborn_fe"] == "0.19 and 0.29"


def test_a_two_drug_percentile_interval_is_marked_as_spanning_the_drugs():
    h = {"mean_abs_log10_diff": -0.087, "ci95": [-0.39, 0.22], "ci_method": "percentile", "n_drugs": 2}
    assert "spans the two drugs" in build.extension_cell(h)


def test_the_extension_table_has_a_row_per_analysis_set():
    t = build.extension_table(build.load_extension(), _ext())
    for row in ("Primary", "Extension (main)", "Extension, all screened", "Pooled", "Re-check (R1)"):
        assert f"| {row} " in t, row


def test_dirty_extension_outputs_stop_the_build():
    x = build.load_extension()
    x["pooled"] = {**x["pooled"], "provenance": {**x["pooled"]["provenance"], "working_tree_dirty": True}}
    results, refset = _committed()
    with pytest.raises(ValueError, match="dirty"):
        build.all_values(results, refset, *build.load_external(), x)


def test_the_extension_observation_count_reads_naturally():
    assert build._obs_under2(4, 4) == "all 4 observations under 2 years"
    assert build._obs_under2(13, 14) == "14 observations, 13 under 2 years"


def test_small_counts_are_words():
    assert build._word(2) == "two" and build._word(10) == "ten" and build._word(12) == "12"


def test_exclusions_carry_their_reason_and_an_unknown_one_stops_the_build():
    inputs = {"a": {"included": False, "excluded_by": "label"}, "b": {"included": False, "excluded_by": "E4"}}
    assert build._excluded_with_reasons(inputs) == "a (no intravenous label) and b (nonlinear clearance)"
    with pytest.raises(KeyError):
        build._excluded_with_reasons({"c": {"included": False, "excluded_by": "E9"}})


def test_the_recheck_counts_come_from_its_findings():
    v = build.extension_values(build.load_extension())
    assert v["xt_r1_missing_flags"] == "three" and v["xt_r1_duplicates"] == "one"
    assert v["xt_excluded_reasons"] == "alfentanil (no intravenous label) and linezolid (nonlinear clearance)"
    assert v["xt_n_scored_word"] == "two"


def test_the_two_drug_interval_is_daggered_in_a_table():
    h = {"mean_abs_log10_diff": -0.087, "ci95": [-0.39, 0.22], "ci_method": "percentile", "n_drugs": 2}
    assert build.extension_cell(h, note=False).endswith("†")


def test_extension_outputs_with_other_software_versions_stop_the_build():
    x = build.load_extension()
    x["recheck"] = {**x["recheck"], "provenance": {**x["recheck"]["provenance"], "versions": {"python": "0"}}}
    results, refset = _committed()
    with pytest.raises(ValueError, match="software versions"):
        build.all_values(results, refset, *build.load_external(), x)


GTOP = {"ligand_url": "L{id}", "target_url": "T{id}", "targets": {"CYP3A4": 1},
        "ligands": {"vancomycin": 2, "morphine": 3}, "no_entry": ["UGT2B7"]}


def test_the_first_mention_in_running_text_links_to_the_guide_to_pharmacology():
    md = ("# Abstract\n\nvancomycin\n\n# Introduction\n\n## Vancomycin heading\n\n"
          "| vancomycin |\n\nTable: **Table 1.** vancomycin\n\n"
          "Vancomycin and CYP3A4; vancomycin again; morphine-6-glucuronide, then morphine.\n\n"
          "# Declarations\n\nmorphine\n")
    out, linked = build.link_gtop(md, GTOP)
    assert "[Vancomycin](L2) and [CYP3A4](T1); vancomycin again; morphine-6-glucuronide, then [morphine](L3)." in out
    assert out.count("](L2)") == 1 and out.startswith("# Abstract\n\nvancomycin\n")
    assert linked == ["CYP3A4", "morphine", "vancomycin"]


def test_the_nomenclature_statement_lists_the_linked_terms_and_those_without_an_entry():
    s = build.nomenclature_statement(["CYP3A4", "vancomycin"], GTOP, "no UGT2B7 curve")
    assert "[CYP3A4](T1)" in s and "[vancomycin](L2)" in s and "UGT2B7 has no entry" in s
    assert "Fluconazole has no entry" in build.nomenclature_statement(
        [], {**GTOP, "no_entry": ["fluconazole"]}, "fluconazole")
    assert "has no entry" not in build.nomenclature_statement([], GTOP, "nothing else")


def test_links_are_not_put_inside_code_math_urls_or_other_links():
    md = ("# Introduction\n\n`cyp3a4` key, $vancomycin$, https://x.org/vancomycin and "
          "[the vancomycin label](u).\n\n$$\nmorphine\n$$\n\nThen vancomycin, morphine and CYP3A4.\n\n"
          "# Declarations\n")
    out, _ = build.link_gtop(md, GTOP)
    assert "`cyp3a4`" in out and "$vancomycin$" in out and "https://x.org/vancomycin " in out
    assert "[the vancomycin label](u)" in out and "\nmorphine\n" in out
    assert "Then [vancomycin](L2), [morphine](L3) and [CYP3A4](T1)." in out


def test_a_term_the_guide_names_differently_is_said_so():
    s = build.nomenclature_statement(["morphine"], {**GTOP, "guide_names": {"morphine": "morphia"}}, "")
    assert "Morphine is listed in the Guide as morphia." in s


# ---------------------------------------------------------------- peer-review fixes (Amendments 4 and 27)

def test_the_screening_flow_reconciles_included_observations_with_scored_ones():
    """92 included observations -> no adult reference -> beyond the stratum cap -> 54 scored."""
    ext, _, flow = build.load_external()
    f = build.observation_flow(flow, ext, build.load_posthoc(), build.EXT)
    assert f["included"] == flow["ped_obs"]
    assert f["included"] - f["no_adult"] - f["no_age"] - f["beyond_cap"] == f["scored"] == ext["n_obs"]
    assert f["beyond_cap"] == 20
    table = build.flow_table(f, flow)
    assert "| Scored observations |" in table and "| 54 |" in table


def test_the_observation_table_lists_every_scored_observation_with_its_pmid():
    ext = _ext()
    table = build.observation_table(build.EXT, build.EXT_OUTPUT)
    rows = [r for r in table.splitlines()[2:] if r.startswith("|")]
    assert len(rows) == ext["n_obs"]
    assert "| 20385872 |" in table                      # vancomycin, PMA 30 wk typical value


def test_the_label_sources_table_gives_every_included_label_its_set_id():
    results, refset = _committed()
    table = build.label_sources_table(refset, build.LABELS)
    assert table.count("\n") == 1 + results["n_included_drugs"]
    assert "84f6eb1c-a287-489a-8c3e-aa5954cf1992" in table          # gentamicin


def test_the_hypothesis_table_shows_ties_and_the_post_hoc_label_sign_flip():
    results, _ = _committed()
    table = build.hypothesis_table(results, _ext(), build.load_posthoc())
    h1 = next(r for r in table.splitlines() if "| H1 |" in r)
    assert "9 (3 tied)" in h1 and "13 (3 tied)" in h1 and "0.125†" in h1


def test_the_posthoc_table_has_a_row_for_each_post_hoc_analysis():
    table = build.posthoc_table(build.load_posthoc())
    for row in ("H1", "H2", "H3", "HE1", "HE2", "weight-linear", "fe = 1", "No stratum cap", "Original co-primary"):
        assert row in table, row


def test_stratum_tables_print_their_prespecified_intervals():
    results, _ = _committed()
    rows = {r.split(" | ")[0][2:]: r for r in build.stratum_table(results).splitlines()[2:]}
    assert "(" in rows["Term newborn"]                   # 8 drugs: interval shown
    assert "(" not in rows["Preterm newborn"]            # 2 drugs: too few for a cluster bootstrap
    ext_rows = build.external_stratum_table(_ext()).splitlines()
    preterm = next(r for r in ext_rows if r.startswith("| Preterm newborn"))
    assert preterm.count("(") >= 4                       # AAFE intervals, not just point estimates


def test_one_adolescent_label_is_used_in_both_evaluations():
    assert build.STRATUM_LABEL["adolescent"] == "Adolescent 12–17 y"     # one map serves both evaluations


def test_dirty_posthoc_outputs_stop_the_build():
    results, refset = _committed()
    ph = build.load_posthoc()
    ph = {**ph, "provenance": {**ph["provenance"], "working_tree_dirty": True}}
    with pytest.raises(ValueError, match="dirty"):
        build.all_values(results, refset, *build.load_external(), ph=ph)


def test_a_circularity_analysis_that_removes_nothing_is_said_to_test_nothing():
    ext = _ext()
    sentence = build.circularity_sentence(ext)
    assert "E3" in sentence and "E7" in sentence
    same = {**ext, "sensitivity": {**ext["sensitivity"],
                                   "E3_exclude_standardized_or_fixed": ext["hypotheses"] | {},
                                   "E7_exclude_curve_source_authors": ext["hypotheses"] | {}}}
    assert build.circularity_sentence(same).endswith("so they do not test circularity.")


def test_posthoc_newborn_bias_table_compares_illness_like_for_like():
    t = build.posthoc_newborn_table(build.load_posthoc())
    assert "same drugs" in t and "critically ill" in t
    assert "Gentamicin" in t or "gentamicin" in t


def test_original_coprimary_rows_carry_the_pair_level_wilcoxon_as_first_written():
    t = build.posthoc_table(build.load_posthoc())
    row = next(r for r in t.splitlines() if r.startswith("| Original co-primary") and "weight-linear" in r)
    assert row.rstrip(" |").endswith("‡")
