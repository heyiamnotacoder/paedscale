"""Obesity by BMI-for-age percentile (CDC 2000, >= 95th; Barlow 2007) when height and sex are
known; the rough weight-for-age flag stays only as the fallback (#14 slice 4).

CDC bmiagerev.csv, boys 120.5 months: L -2.765648008, M 16.64613844, S 0.120112464,
P95 column 22.15409238 kg/m^2. Hand-worked: 55 kg, 140 cm -> BMI 28.06, z 2.30, ~98.9th.
Run: python3 -m pytest -q tests/test_obesity_classification.py
"""

import pytest

from engine.body_size import weight_status
from engine.edge_cases import assess_edge_cases

BOY = {"drug": "vancomycin", "age_years": 10, "height_cm": 140, "sex": "male"}


def test_the_cdc_95th_percentile_bmi_reads_as_the_95th_percentile():
    p95_weight = 22.15409238 * 1.4 ** 2
    status = weight_status(weight_kg=p95_weight, height_cm=140, sex="male", age_years=10)
    assert status["percentile"] == pytest.approx(95.0, abs=0.05)


def test_a_ten_year_old_above_the_95th_percentile_is_obese_with_the_percentile_shown():
    status = weight_status(weight_kg=55, height_cm=140, sex="male", age_years=10)
    assert status["obese"] is True
    assert status["bmi"] == pytest.approx(28.06, abs=0.01)
    assert status["percentile"] == pytest.approx(98.9, abs=0.1)
    flags = assess_edge_cases({**BOY, "weight_kg": 55})["flags"]
    obesity = [f for f in flags if f.startswith("OBESITY")]
    assert obesity and "98.9th percentile" in obesity[0], flags
    assert "total body weight" in obesity[0]        # names the descriptor in use (default TBW)


def test_the_flag_names_the_descriptor_the_clinician_chose():
    flags = assess_edge_cases({**BOY, "weight_kg": 55, "size_descriptor": "lbw"})["flags"]
    assert any(f.startswith("OBESITY") and "lean body weight" in f for f in flags), flags


def test_percentile_overrides_the_rough_weight_for_age_guess():
    # Tall, not obese: rough APLS ideal for 10 y is 37 kg, so 50 kg looks "obese" by weight,
    # but BMI 19.5 is below the 95th percentile (22.15).
    tall = {**BOY, "weight_kg": 50, "height_cm": 160}
    assert not any(f.startswith("OBESITY") for f in assess_edge_cases(tall)["flags"])
    no_height = {"drug": "vancomycin", "age_years": 10, "weight_kg": 50}
    assert any(f.startswith("OBESITY") for f in assess_edge_cases(no_height)["flags"])


def test_no_percentile_outside_the_cdc_age_range_or_without_sex():
    assert weight_status(weight_kg=12, height_cm=80, sex="male", age_years=1.5) is None
    assert weight_status(weight_kg=55, height_cm=140, sex=None, age_years=10) is None


def test_a_child_exactly_at_the_95th_percentile_counts_as_obese():
    p95_weight = 22.15409238 * 1.4 ** 2
    assert weight_status(weight_kg=p95_weight, height_cm=140, sex="male", age_years=10)["obese"]


def test_age_from_postnatal_weeks_alone_is_enough_to_classify():
    case = {"drug": "vancomycin", "postnatal_age_weeks": 521.8, "weight_kg": 55,
            "height_cm": 140, "sex": "male"}
    assert any("percentile" in f for f in assess_edge_cases(case)["flags"])


def test_a_malformed_descriptor_never_breaks_the_edge_case_step():
    flags = assess_edge_cases({**BOY, "weight_kg": 55, "size_descriptor": 3})["flags"]
    assert any(f.startswith("OBESITY") for f in flags)
