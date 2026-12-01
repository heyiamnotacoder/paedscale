"""Augmented renal clearance (ARC) from a MEASURED creatinine clearance (issue #17).

Only a measured (timed urine) clearance above the threshold can raise renal clearance above
normal; bedside Schwartz eGFR never does. Expected values are worked by hand.
"""

import pytest

from engine.renal import assess_renal_function

# 10-year-old, 30 kg, 135 cm. Mosteller BSA = sqrt(135 * 30 / 3600) = 1.0607 m^2.
# Rhodin 2009 expected GFR: 121.2 * (30/70)^0.75 * MF(~adult) = 64.2 mL/min.
CHILD = dict(weight_kg=30.0, height_cm=135.0, age_years=10.0)


def test_measured_clearance_above_threshold_raises_renal_clearance():
    # 180 mL/min/1.73 m^2 -> 180 * 1.0607 / 1.73 = 110.4 mL/min -> 110.4 / 64.2 = 1.72x.
    r = assess_renal_function(serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=180.0,
                              **CHILD)
    assert r.status == "augmented"
    assert r.renal_function_fraction == pytest.approx(1.72, abs=0.02)
    assert r.measured_crcl_ml_min_1_73m2 == 180.0
    assert any("TDM" in n for n in r.notes)


def test_measured_clearance_wins_over_bedside_schwartz_for_arc():
    # Schwartz: 0.413 * 135 / 0.4 = 139 -> today: ARC warning only, fraction stays 1.
    plain = assess_renal_function(serum_creatinine_mg_dl=0.4, **CHILD)
    assert plain.renal_function_fraction <= 1.0
    r = assess_renal_function(serum_creatinine_mg_dl=0.4, measured_crcl_ml_min_1_73m2=180.0,
                              **CHILD)
    assert r.status == "augmented" and r.renal_function_fraction == pytest.approx(1.72, abs=0.02)


def test_measured_clearance_below_threshold_changes_nothing():
    plain = assess_renal_function(serum_creatinine_mg_dl=0.6, **CHILD)
    r = assess_renal_function(serum_creatinine_mg_dl=0.6, measured_crcl_ml_min_1_73m2=125.0,
                              **CHILD)
    assert r.status == plain.status
    assert r.renal_function_fraction == plain.renal_function_fraction
    assert any("125" in n and "below the ARC threshold" in n for n in r.notes)


def test_measured_clearance_needs_height_to_compare_with_expected():
    r = assess_renal_function(weight_kg=30.0, height_cm=None, age_years=10.0,
                              serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=180.0)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("height" in n.lower() for n in r.notes)


def test_creatinine_safety_stop_still_wins():
    r = assess_renal_function(serum_creatinine_mg_dl=60.0, measured_crcl_ml_min_1_73m2=180.0,
                              **CHILD)
    assert r.safety_stop and r.renal_function_fraction == 1.0


def test_the_threshold_is_inclusive():
    # 130 -> 130 * 1.0607 / 1.73 = 79.7 mL/min -> 79.7 / 64.2 = 1.24x.
    r = assess_renal_function(serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=130.0,
                              **CHILD)
    assert r.status == "augmented" and r.renal_function_fraction == pytest.approx(1.24, abs=0.02)


@pytest.mark.parametrize("child", [
    dict(weight_kg=4.0, height_cm=53.0, gestational_age_weeks=40.0, postnatal_age_weeks=2.0),
    dict(weight_kg=70.0, height_cm=175.0, age_years=25.0),
])
def test_arc_is_not_applied_outside_the_ages_studied(child):
    # Van der Heggen 2019: 1 month-15 y; Avedissian 2017: 1-21 y.
    r = assess_renal_function(serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=200.0,
                              **child)
    assert r.status != "augmented" and r.renal_function_fraction <= 1.0
    assert any("age" in n.lower() for n in r.notes)


@pytest.mark.parametrize("measured, height", [(1800.0, 135.0), (180.0, 60.0)])
def test_implausible_measured_clearance_or_height_is_not_used(measured, height):
    r = assess_renal_function(weight_kg=30.0, height_cm=height, age_years=10.0,
                              serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=measured)
    assert r.status != "augmented" and r.renal_function_fraction <= 1.0
    assert any("check the entry" in n for n in r.notes)


def test_creatinine_showing_impairment_blocks_the_raise_and_says_why():
    # Schwartz: 0.413 * 135 / 1.2 = 46.5 -> 46.5 / 90 = 0.52x (impaired).
    r = assess_renal_function(serum_creatinine_mg_dl=1.2, measured_crcl_ml_min_1_73m2=180.0,
                              **CHILD)
    assert r.status == "estimated" and r.renal_function_fraction == pytest.approx(0.52, abs=0.01)
    assert any("DISAGREE" in n for n in r.notes)


def test_no_contradictory_notes_when_arc_is_applied():
    r = assess_renal_function(serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=180.0,
                              **CHILD)
    assert not any("NOT used to adjust" in n or "NOT increased" in n for n in r.notes)
