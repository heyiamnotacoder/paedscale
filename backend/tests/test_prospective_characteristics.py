"""AIIMS prospective validation (issue #19): the participant characteristics table.

TRIPOD+AI 20b and STROBE 14 ask for the characteristics of the children analysed, by data
source, with the amount of missing data. Hand-worked on four children.
"""

import pytest

from prospective.characteristics import characteristics


def child(sid, drug, age_years, weight_kg, **extra):
    base = {"study_id": sid, "drug": drug, "unit": "PICU", "sex": "F", "age_years": age_years,
            "weight_kg": weight_kg, "comedications": [], "ecmo": False,
            "therapeutic_hypothermia": False, "dialysis_or_crrt": False,
            "doses": [{"time_h": 0.0, "dose_mg": 10.0, "infusion_h": 1.0, "time_exact": True}],
            "levels": [{"time_h": 3.0, "conc_mg_l": 5.0, "blq": False, "time_exact": True}],
            "assay": {"method": "CMIA", "lloq_mg_l": 1.0}}
    base.update(extra)
    return base


CHILDREN = [
    child("PS-0001", "vancomycin", 0.01, 1.2, unit="NICU", postnatal_age_days=3,
          gestational_age_weeks=30.0, therapeutic_hypothermia=True, serum_creatinine_mg_dl=0.9),
    child("PS-0002", "vancomycin", 0.5, 7.0, sex="M", postnatal_age_days=183, height_cm=66.0,
          comedications=["furosemide"],
          levels=[{"time_h": 3.0, "conc_mg_l": 5.0, "blq": False, "time_exact": True},
                  {"time_h": 9.0, "conc_mg_l": None, "blq": True, "time_exact": True}]),
    child("PS-0003", "gentamicin", 5.0, 18.0, height_cm=108.0, serum_creatinine_mg_dl=0.4),
    child("PS-0004", "gentamicin", 15.0, 50.0, sex="M", unit="ward", ecmo=True,
          height_cm=160.0, serum_creatinine_mg_dl=0.7),
]


@pytest.fixture(scope="module")
def table():
    return characteristics(CHILDREN)


def test_counts_by_drug_and_overall(table):
    assert table["all"]["n"] == 4
    assert table["vancomycin"]["n"] == 2
    assert table["gentamicin"]["n"] == 2
    assert table["amikacin"]["n"] == 0


def test_categorical_counts(table):
    t = table["all"]
    assert t["unit"] == {"NICU": 1, "PICU": 2, "ward": 1}
    assert t["sex"] == {"F": 2, "M": 2}
    assert t["age_group"] == {"preterm neonate": 1, "term neonate": 0, "infant": 1,
                              "child": 1, "adolescent": 1}
    assert t["ecmo"] == 1
    assert t["therapeutic_hypothermia"] == 1
    assert t["any_comedication"] == 1


def test_continuous_values_as_median_and_inclusive_quartiles(table):
    w = table["all"]["weight_kg"]                     # 1.2, 7, 18, 50
    assert w == pytest.approx({"median": 12.5, "q1": 5.55, "q3": 26.0})
    one = table["gentamicin"]["levels_per_child"]     # 1 and 1
    assert one == pytest.approx({"median": 1.0, "q1": 1.0, "q3": 1.0})
    assert table["vancomycin"]["levels_per_child"]["median"] == pytest.approx(1.5)
    assert table["all"]["levels"] == {"total": 5, "below_lloq": 1}


def test_missing_data_is_counted_where_it_matters(table):
    missing = table["all"]["missing"]
    assert missing["height_cm"] == 1
    assert missing["serum_creatinine_mg_dl"] == 1
    # Gestational age matters only under 2 years: PS-0002 (6 months) has none.
    assert missing["gestational_age_weeks_under_2y"] == 1


def test_an_empty_group_has_no_summary_numbers(table):
    assert table["amikacin"]["weight_kg"] is None
    assert table["amikacin"]["missing"]["height_cm"] == 0
