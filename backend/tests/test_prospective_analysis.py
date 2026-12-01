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
    assert set(reasons) == {"PS-0003", "PS-0004", "PS-0008"}
    assert "dialysis" in reasons["PS-0003"]
    assert "quantifiable" in reasons["PS-0004"]
    assert "invalid" in reasons["PS-0008"]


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


def test_the_sensitivity_set_keeps_every_quantified_level_outside_an_infusion(results):
    sens = results["sensitivity_all_levels"]["pooled"]
    # FE: P1 2, 1; P2 1, 0.5; P6 1; P7 1.25, 3 -> 4 of 7 within 0.67-1.5
    assert sens["n"] == 7
    assert sens["within_0_67_1_5"] == pytest.approx(4 / 7)
