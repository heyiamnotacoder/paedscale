"""AIIMS prospective validation (issue #19): pre-specified subgroup membership."""

import pytest

from prospective.subgroups import age_group, subgroups

BASE = {"weight_kg": 3.0, "ecmo": False, "therapeutic_hypothermia": False, "sex": "F"}


@pytest.mark.parametrize("ages, group", [
    ({"age_years": 0.03, "postnatal_age_days": 11, "gestational_age_weeks": 31}, "preterm neonate"),
    ({"age_years": 0.07, "postnatal_age_days": 27, "gestational_age_weeks": 39}, "term neonate"),
    ({"age_years": 0.03, "postnatal_age_days": 10}, "term neonate"),      # GA unknown: as term
    ({"age_years": 0.08, "postnatal_age_days": 28}, "infant"),
    ({"age_years": 0.99, "postnatal_age_days": 362}, "infant"),
    ({"age_years": 1.0, "postnatal_age_days": 365}, "child"),
    ({"age_years": 11.99}, "child"),
    ({"age_years": 12.0}, "adolescent"),
])
def test_age_groups_at_their_boundaries(ages, group):
    assert age_group(dict(BASE, **ages)) == group


def test_a_preterm_born_infant_is_in_the_neonatal_or_preterm_subgroup():
    rec = dict(BASE, age_years=0.3, postnatal_age_days=110, gestational_age_weeks=30)
    assert subgroups(rec, {})["neonatal_or_preterm"] is True
    assert subgroups(dict(rec, gestational_age_weeks=39), {})["neonatal_or_preterm"] is False


def test_kidney_impairment_follows_the_engine_fraction_and_is_unknown_without_it():
    rec = dict(BASE, age_years=8.0)
    impaired = {"renal": {"status": "estimated", "renal_function_fraction": 0.5}}
    normal = {"renal": {"status": "estimated", "renal_function_fraction": 0.9}}
    assert subgroups(rec, impaired)["renal_impairment"] is True
    assert subgroups(rec, normal)["renal_impairment"] is False
    assert subgroups(rec, {"renal": {"status": "abstained"}})["renal_impairment"] is None
    assert subgroups(rec, {})["renal_impairment"] is None


def test_obesity_is_bmi_for_age_from_two_years_and_unknown_without_height():
    # 8-year-old girl, 130 cm: 45 kg is BMI 26.6 (above the CDC 95th, about 20.6); 26 kg is 15.4.
    child = dict(BASE, age_years=8.0, height_cm=130.0)
    assert subgroups(dict(child, weight_kg=45.0), {})["obesity"] is True
    assert subgroups(dict(child, weight_kg=26.0), {})["obesity"] is False
    assert subgroups(dict(BASE, age_years=8.0, weight_kg=45.0), {})["obesity"] is None


def test_critical_illness_includes_a_change_during_the_course():
    assert subgroups(dict(BASE, age_years=0.01, postnatal_age_days=3, ecmo=True), {})[
        "critical_illness"] is True
    assert subgroups(dict(BASE, age_years=5.0, critical_illness_change_h=12.0), {})[
        "critical_illness"] is True
    assert subgroups(dict(BASE, age_years=5.0), {})["critical_illness"] is False


def test_sex_is_a_subgroup_for_fairness_reporting():
    # TRIPOD+AI 14 and 23a: performance by a sociodemographic group the record holds.
    rec = dict(BASE, age_years=5.0)
    assert subgroups(rec, {})["female"] is True
    assert subgroups(dict(rec, sex="M"), {})["female"] is False


def test_augmented_renal_clearance_counts_as_critical_illness_not_impairment():
    arc = {"renal": {"status": "augmented", "renal_function_fraction": 1.6}}
    out = subgroups(dict(BASE, age_years=9.0), arc)
    assert out["critical_illness"] is True
    assert out["renal_impairment"] is False
