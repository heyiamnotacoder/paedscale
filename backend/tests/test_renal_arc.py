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


def test_measured_clearance_at_or_below_threshold_changes_nothing():
    plain = assess_renal_function(serum_creatinine_mg_dl=0.6, **CHILD)
    r = assess_renal_function(serum_creatinine_mg_dl=0.6, measured_crcl_ml_min_1_73m2=125.0,
                              **CHILD)
    assert r.status == plain.status
    assert r.renal_function_fraction == plain.renal_function_fraction
    assert any("125" in n and "not" in n for n in r.notes)


def test_measured_clearance_needs_height_to_compare_with_expected():
    r = assess_renal_function(weight_kg=30.0, height_cm=None, age_years=10.0,
                              serum_creatinine_mg_dl=None, measured_crcl_ml_min_1_73m2=180.0)
    assert r.status == "abstained" and r.renal_function_fraction == 1.0
    assert any("height" in n.lower() for n in r.notes)


def test_creatinine_safety_stop_still_wins():
    r = assess_renal_function(serum_creatinine_mg_dl=60.0, measured_crcl_ml_min_1_73m2=180.0,
                              **CHILD)
    assert r.safety_stop and r.renal_function_fraction == 1.0
