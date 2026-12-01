"""AIIMS prospective validation (issue #19): analysis sets and endpoints on a tiny fixed cohort.

The predictor is a stub (a seam of analyse) so every number here is worked by hand from the
analysis plan (docs/prospective/sap.md); the engine's own predictions are tested in
test_prospective_model.py.
"""

import copy
import math

import pytest

from prospective.analysis import analyse


def record(sid, *, levels, doses=None, **extra):
    base = {"study_id": sid, "drug": "vancomycin", "unit": "PICU", "sex": "F", "age_years": 3.4,
            "weight_kg": 10.0, "comedications": [], "ecmo": False,
            "therapeutic_hypothermia": False, "dialysis_or_crrt": False,
            "doses": doses or [{"time_h": 0.0, "dose_mg": 100.0, "infusion_h": 1.0,
                                "time_exact": True}],
            "levels": [{"time_h": t, "conc_mg_l": c, "blq": c is None,
                        "time_exact": exact} for t, c, exact in levels],
            "assay": {"method": "CMIA", "lloq_mg_l": 1.0}}
    base.update(extra)
    return base


COHORT = [
    # P1: the first level is drawn during the infusion, so the second is the primary level.
    record("PS-0001", levels=[(0.5, 10.0, True), (3.0, 8.0, True), (7.0, 4.0, True)]),
    # P2: the first level's time was estimated, so the second is the primary level.
    record("PS-0002", levels=[(3.0, 5.0, False), (5.0, 5.0, True)]),
    record("PS-0003", levels=[(3.0, 5.0, True)], dialysis_or_crrt=True),     # excluded
    record("PS-0004", levels=[(3.0, None, True)]),                           # BLQ only
    record("PS-0005", levels=[(3.0, 5.0, True)]),                            # abstains
    record("PS-0006", levels=[(3.0, 6.0, True)]),
    # P7: cooling started at 10 h; the level after it is outside the primary set.
    record("PS-0007", levels=[(5.0, 4.0, True), (20.0, 2.0, True)],
           critical_illness_change_h=10.0),
    record("PS-0008", levels=[(3.0, 5.0, True)], weight_kg=-1.0),            # invalid record
]
PREDICTED = {"PS-0001": [9.0, 16.0, 4.0], "PS-0002": [5.0, 2.5], "PS-0003": [5.0],
             "PS-0004": [1.0], "PS-0006": [6.0], "PS-0007": [5.0, 6.0]}


def stub_predict(rec):
    sid = rec["study_id"]
    if sid == "PS-0005":
        return {"status": "abstained", "reason": "SAFETY STOP — test", "predicted_mg_l": None,
                "cl_l_h": None, "vd_l": None, "dose_mg_per_kg_per_day": None,
                "grade_cap": None, "regimen": None, "renal": None, "pma_weeks": None}
    return {"status": "predicted", "reason": None, "predicted_mg_l": PREDICTED[sid],
            "cl_l_h": 1.0, "vd_l": 10.0, "dose_mg_per_kg_per_day": 10.0,
            "grade_cap": "C" if sid == "PS-0007" else None, "regimen": None, "renal": None,
            "pma_weeks": 220.0}


@pytest.fixture(scope="module")
def results():
    return analyse(COHORT, predict=stub_predict, n_boot=200, seed=3)


def test_exclusions_are_counted_with_their_reasons(results):
    reasons = {e["study_id"]: e["reason"] for e in results["excluded"]}
    assert set(reasons) == {"PS-0003", "PS-0004"}
    assert "dialysis" in reasons["PS-0003"]
    assert "quantifiable" in reasons["PS-0004"]


def test_an_invalid_record_is_a_data_quality_failure_not_an_exclusion(results):
    failures = results["data_quality_failures"]
    assert [f["study_id"] for f in failures] == ["PS-0008"]
    assert any("weight_kg" in p for p in failures[0]["problems"])


def test_every_record_is_accounted_for_in_the_patient_flow(results):
    flow = results["flow"]
    counts = {k: v for k, v in flow.items() if isinstance(v, int)}
    assert counts == {"records": 8, "data_quality_failures": 1, "excluded": 2, "eligible": 5,
                      "abstained": 1, "predicted": 4, "no_primary_level": 0, "primary": 4}


def test_a_rerun_gives_identical_results():
    again = analyse(COHORT, predict=stub_predict, n_boot=200, seed=3)
    assert again == analyse(COHORT, predict=stub_predict, n_boot=200, seed=3)


def test_the_primary_set_is_the_first_eligible_level_per_patient(results):
    rows = {r["study_id"]: r for r in results["primary"]["rows"]}
    assert set(rows) == {"PS-0001", "PS-0002", "PS-0006", "PS-0007"}
    assert rows["PS-0001"]["level_index"] == 1 and rows["PS-0001"]["fold_error"] == 2.0
    assert rows["PS-0002"]["level_index"] == 1 and rows["PS-0002"]["fold_error"] == 0.5
    assert rows["PS-0007"]["level_index"] == 0 and rows["PS-0007"]["fold_error"] == 1.25


def test_primary_endpoint_by_hand(results):
    pooled = results["primary"]["pooled"]
    assert pooled["n"] == 4
    assert pooled["afe"] == pytest.approx(1.05737, abs=1e-5)
    assert pooled["aafe"] == pytest.approx(1.49535, abs=1e-5)
    assert pooled["within_0_67_1_5"] == 0.5 and pooled["within_0_8_1_25"] == 0.5
    lo, hi = pooled["ci95"]["within_0_67_1_5"]
    assert lo <= 0.5 <= hi
    assert results["primary"]["by_drug"]["vancomycin"]["n"] == 4


def test_abstention_is_an_outcome_over_the_eligible_patients(results):
    ab = results["abstention"]
    assert ab["n_eligible"] == 5 and ab["n_abstained"] == 1 and ab["rate"] == 0.2
    assert ab["reasons"] == [{"study_id": "PS-0005", "reason": "SAFETY STOP — test"}]


def test_duplicate_study_ids_are_data_quality_failures_not_two_children():
    a = record("PS-0011", levels=[(3.0, 5.0, True)])
    out = analyse([a, copy.deepcopy(a), record("PS-0012", levels=[(3.0, 6.0, True)])],
                  predict=lambda r: dict(stub_predict(dict(r, study_id="PS-0006")),
                                         predicted_mg_l=[5.0]), n_boot=20, seed=1)
    assert [f["study_id"] for f in out["data_quality_failures"]] == ["PS-0011", "PS-0011"]
    assert [r["study_id"] for r in out["primary"]["rows"]] == ["PS-0012"]


def test_a_level_drawn_before_any_dose_has_no_fold_error_and_does_not_stop_the_run():
    rec = record("PS-0013", levels=[(0.0, 3.0, True), (3.0, 5.0, True)])
    out = analyse([rec], predict=lambda r: dict(stub_predict(dict(r, study_id="PS-0006")),
                                                predicted_mg_l=[0.0, 5.0]), n_boot=20, seed=1)
    assert out["flow"]["levels"]["before_first_dose"] == 1
    assert [r["time_h"] for r in out["primary"]["rows"]] == [3.0]
    assert [r["time_h"] for r in out["sensitivity_all_levels"]["rows"]] == [3.0]


def test_children_assumed_term_are_reported():
    rec = record("PS-0014", levels=[(3.0, 5.0, True)], age_years=0.1, postnatal_age_days=37)
    pred = dict(stub_predict(dict(rec, study_id="PS-0006")),
                warnings=["PMA not supplied for a child < 2 yr — assumed TERM gestation (40 wk)."])
    out = analyse([rec], predict=lambda r: pred, n_boot=20, seed=1)
    assert out["assumed_term"] == ["PS-0014"]


def test_a_trough_charted_at_the_next_dose_start_is_not_during_the_infusion():
    doses = [{"time_h": t, "dose_mg": 100.0, "infusion_h": 1.0, "time_exact": True}
             for t in (0.0, 12.0)]
    rec = record("PS-0010", doses=doses, levels=[(12.0, 3.0, True), (12.5, 9.0, True)])
    out = analyse([rec], predict=lambda r: dict(stub_predict(dict(r, study_id="PS-0006")),
                                                predicted_mg_l=[3.0, 9.0]), n_boot=20, seed=1)
    rows = out["sensitivity_all_levels"]["rows"]
    assert [r["time_h"] for r in rows] == [12.0]          # 12.5 h is inside the second infusion
    assert out["primary"]["rows"][0]["time_h"] == 12.0


def test_below_quantification_levels_are_counted_with_agreement(results):
    # P4 (BLQ only) is excluded before prediction, so no BLQ level remains in this cohort.
    assert results["blq_levels"] == {"n": 0, "predicted_below_lloq": 0}


def test_the_sensitivity_set_keeps_every_quantified_level_outside_an_infusion(results):
    sens = results["sensitivity_all_levels"]["pooled"]
    # FE: P1 2, 1; P2 1, 0.5; P6 1; P7 1.25, 3 -> 4 of 7 within 0.67-1.5
    assert sens["n"] == 7
    assert sens["within_0_67_1_5"] == pytest.approx(4 / 7)


# ----------------------------------------------------------------- secondary endpoints
P9_DOSES = [{"time_h": t, "dose_mg": 100.0, "infusion_h": 1.0, "time_exact": True}
            for t in (0.0, 12.0, 24.0)]
P9 = record("PS-0009", doses=P9_DOSES, levels=[(3.0, 8.0, True), (11.75, 3.0, True)])
VANCO_TARGET = {"metric": "auc24", "low": 400.0, "high": 600.0, "trough_max": None,
                "target_id": "vancomycin_auc24"}


def stub_predict_9(rec):
    if rec["study_id"] != "PS-0009":
        return stub_predict(rec)
    return dict(stub_predict(dict(rec, study_id="PS-0006")), predicted_mg_l=[8.0, 4.0],
                regimen={"dose_mg": 400.0, "interval_h": 24.0, "infusion_h": 1.0},
                target=VANCO_TARGET)


class StubRefine:
    """Fits nothing: returns CL 1 L/h and V 10 L, and records what it was given."""

    def __init__(self):
        self.calls = []

    def __call__(self, rec, prediction, levels):
        self.calls.append((rec["study_id"], [lv["time_h"] for lv in levels]))
        return {"cl_l_h": 1.0, "vd_l": 10.0}


@pytest.fixture(scope="module")
def secondary():
    refine = StubRefine()
    out = analyse(COHORT + [P9], predict=stub_predict_9, refine=refine, n_boot=200, seed=3)
    return out, refine


def test_bayesian_refinement_predicts_each_next_level_from_the_earlier_ones(secondary):
    out, refine = secondary
    b = out["secondary"]["bayesian_refinement"]
    assert b["status"] == "run"
    # Fitted on earlier eligible levels only: P1's level at 3 h (its 0.5 h level was during the
    # infusion) to predict 7 h; P9's level at 3 h to predict 11.75 h.
    assert ("PS-0001", [3.0]) in refine.calls and ("PS-0009", [3.0]) in refine.calls
    # Refined: 100 mg over 1 h, CL 1, V 10 -> 9.51626·e^(-0.1(t-1)); FE 1.30566 and 1.08263.
    assert b["refined"]["n"] == 2
    assert b["refined"]["aafe"] == pytest.approx(1.18892, abs=1e-5)
    assert b["a_priori_same_levels"]["aafe"] == pytest.approx(1.15470, abs=1e-5)   # FE 1, 4/3
    paired = b["aafe_ratio_refined_vs_a_priori"]
    assert paired["ratio"] == pytest.approx(1.18892 / 1.15470, abs=1e-4)
    assert paired["ci95"][0] <= paired["ratio"] <= paired["ci95"][1]


def test_without_the_bayesian_feature_the_endpoint_is_reported_pending():
    out = analyse(COHORT, predict=stub_predict, n_boot=50, seed=3)
    assert out["secondary"]["bayesian_refinement"]["status"] == "pending"
    assert out["secondary"]["target_attainment"]["status"] == "pending"


def test_target_attainment_under_paedscale_and_prescribed_regimens(secondary):
    t = secondary[0]["secondary"]["target_attainment"]
    # Individual CL 1 L/h: PaedScale 400 mg q24h -> AUC24 400 (on target, edge counts);
    # prescribed 100 mg q12h -> AUC24 200 (below).
    assert t["n"] == 1 and t["n_not_evaluable"] == 4    # P1, P2, P6, P7 had a single dose
    assert t["paedscale_on_target"] == 1.0 and t["prescribed_on_target"] == 0.0


def test_starting_dose_concordance_with_the_prescribed_dose(secondary):
    c = secondary[0]["secondary"]["dose_concordance"]
    # P9: PaedScale 10 mg/kg/day vs prescribed 100 mg q12h / 10 kg = 20 mg/kg/day -> 0.5x.
    # Single-dose courses have no interval, so they are not evaluable.
    assert c["n"] == 1 and c["ratios"][0]["ratio"] == pytest.approx(0.5)
    assert c["within_0_67_1_5"] == 0.0


def test_primary_endpoint_by_pre_specified_subgroup_and_grade_cap(secondary):
    out = secondary[0]
    # Primary FE: P1 2, P2 0.5, P6 1, P9 1 (no critical illness, uncapped); P7 1.25 (both).
    crit = out["subgroups"]["critical_illness"]
    assert crit["yes"]["n"] == 1 and crit["yes"]["aafe"] == pytest.approx(1.25)
    assert crit["no"]["n"] == 4 and crit["no"]["aafe"] == pytest.approx(1.41421, abs=1e-5)
    assert out["subgroups"]["age_group"]["child"]["n"] == 5
    caps = out["by_grade_cap"]
    assert caps["C"]["n"] == 1 and caps["uncapped"]["n"] == 4 and caps["B"]["n"] == 0
    assert caps["aafe_ratio_c_vs_uncapped_or_b"]["ratio"] == pytest.approx(1.25 / 1.41421, abs=1e-4)


def test_the_flow_counts_exclusions_by_reason_and_what_happened_to_each_level(results):
    flow = results["flow"]
    assert flow["excluded_by_reason"] == {
        "dialysis or CRRT during the course": 1,
        "no quantifiable level (all below the limit of quantification)": 1}
    # Predicted: P1 3 levels (1 during infusion), P2 2 (1 estimated), P6 1, P7 2 (1 after change)
    assert flow["levels"] == {"total": 8, "below_lloq": 0, "before_first_dose": 0,
                              "during_infusion": 1,
                              "estimated_time": 1, "after_ecmo_or_cooling_change": 1,
                              "primary_eligible": 5}


def test_characteristics_describe_every_eligible_child(results):
    # Eligible = predicted or abstained (P1, P2, P5, P6, P7): the children the index test met.
    table = results["characteristics"]
    assert table["all"]["n"] == 5
    assert table["vancomycin"]["n"] == 5
    assert table["all"]["unit"]["PICU"] == 5
    assert table["all"]["levels"] == {"total": 9, "below_lloq": 0}   # P1 3, P2 2, P5-P6 1, P7 2


def test_a_grade_cap_outside_the_plan_stops_the_analysis():
    # SAP 7f pre-specifies caps none, B and C; any other cap is a change in the engine that
    # needs an amendment, so it fails loudly instead of landing in an unlabelled arm.
    rec = record("PS-0006", levels=[(3.0, 6.0, True)])
    with pytest.raises(ValueError, match="grade cap"):
        analyse([rec], predict=lambda r: dict(stub_predict(r), grade_cap="A"), n_boot=20,
                seed=1)
