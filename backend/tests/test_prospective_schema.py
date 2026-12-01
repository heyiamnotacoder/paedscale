"""AIIMS prospective validation (issue #19): the case report form as a schema.

validate_record is the one check a record passes before analysis: the de-identification gate
plus the data dictionary (required fields, units, plausible ranges, no unknown fields). The
data dictionary document is generated from the same schema, so the two cannot drift.
"""

import copy
from pathlib import Path

import pytest

from prospective.schema import FIELDS, data_dictionary_markdown, validate_record
from tests.test_prospective_deid import CLEAN

RECORD = dict(copy.deepcopy(CLEAN), creatinine_method="enzymatic", ecmo=False,
              therapeutic_hypothermia=False, dialysis_or_crrt=False,
              doses=[{"time_h": 0.0, "dose_mg": 210.0, "infusion_h": 1.0, "time_exact": True},
                     {"time_h": 6.0, "dose_mg": 210.0, "infusion_h": 1.0, "time_exact": True}])
NEONATE = dict(copy.deepcopy(RECORD), study_id="PS-0002", unit="NICU", age_years=0.03,
               gestational_age_weeks=31.0, postnatal_age_days=11, weight_kg=1.4, height_cm=40.0)


def changed(**kv):
    r = copy.deepcopy(RECORD)
    for k, v in kv.items():
        if v is None:
            r.pop(k, None)
        else:
            r[k] = v
    return r


def test_complete_records_for_a_child_and_a_preterm_neonate_pass():
    assert validate_record(RECORD) == []
    assert validate_record(NEONATE) == []


@pytest.mark.parametrize("field", ["drug", "sex", "weight_kg", "age_years", "doses", "levels",
                                   "ecmo", "assay"])
def test_a_missing_required_field_is_named(field):
    assert any(p.startswith(f"{field}:") and "required" in p
               for p in validate_record(changed(**{field: None})))


@pytest.mark.parametrize("field, value", [
    ("drug", "meropenem"), ("weight_kg", 0.1), ("weight_kg", 400), ("age_years", 18.0),
    ("serum_creatinine_mg_dl", -1), ("sex", "X"), ("unit", "OPD"), ("ecmo", "no"),
])
def test_a_value_outside_the_dictionary_is_named_with_its_field(field, value):
    assert any(p.startswith(f"{field}:") for p in validate_record(changed(**{field: value})))


def test_a_field_not_in_the_dictionary_is_refused():
    assert any("bed_number" in p for p in validate_record(changed(bed_number="12")))


def test_identifiers_are_refused_through_the_same_check():
    assert any("date" in p for p in validate_record(changed(comedications=["12/03/2024"])))


def test_an_under_two_needs_postnatal_age_in_days():
    r = copy.deepcopy(NEONATE)
    del r["postnatal_age_days"]
    assert any(p.startswith("postnatal_age_days:") for p in validate_record(r))


def test_postnatal_days_must_agree_with_age_in_years():
    r = dict(copy.deepcopy(NEONATE), postnatal_age_days=200)
    assert any("disagree" in p for p in validate_record(r))


def test_dose_and_level_rows_are_checked_row_by_row():
    bad = changed(doses=[{"time_h": 0.0, "dose_mg": 0.0, "infusion_h": 1.0, "time_exact": True}],
                  levels=[{"time_h": 2.0, "conc_mg_l": 5.0, "blq": False, "time_exact": True,
                           "note": "x"}])
    problems = validate_record(bad)
    assert any(p.startswith("doses[0].dose_mg:") for p in problems)
    assert any(p.startswith("levels[0].note:") for p in problems)


def test_a_below_quantification_level_has_no_number_above_the_limit():
    bad = changed(levels=[{"time_h": 5.0, "conc_mg_l": 9.0, "blq": True, "time_exact": True}])
    assert any("blq" in p for p in validate_record(bad))
    ok = changed(levels=[{"time_h": 5.0, "conc_mg_l": None, "blq": True, "time_exact": True}])
    assert validate_record(ok) == []


def test_a_level_before_the_first_dose_is_refused():
    bad = changed(levels=[{"time_h": -1.0, "conc_mg_l": 3.0, "blq": False, "time_exact": True}])
    assert any(p.startswith("levels[0].time_h:") for p in validate_record(bad))


def test_the_committed_data_dictionary_is_generated_from_the_schema():
    doc = Path(__file__).resolve().parents[2] / "docs" / "prospective" / "data_dictionary.md"
    assert doc.read_text() == data_dictionary_markdown(), (
        "Regenerate with: python -m prospective.schema > ../docs/prospective/data_dictionary.md")


def test_the_data_dictionary_lists_every_field_and_marks_the_open_items():
    doc = data_dictionary_markdown()
    for f in FIELDS:
        assert f"`{f.name}`" in doc
    assert "## Open items" in doc and "limit of quantification" in doc


def test_co_medications_come_from_the_coded_list_only():
    assert any(p.startswith("comedications[0]:")
               for p in validate_record(changed(comedications=["something else"])))
    assert any(p.startswith("comedications[0]:") for p in validate_record(changed(comedications=[""])))
    assert validate_record(changed(comedications=["ibuprofen", "rifampicin", "other"])) == []


def test_an_optional_field_left_blank_as_null_is_accepted_and_a_required_one_is_not():
    assert validate_record(changed(serum_creatinine_mg_dl=None)) == []
    blank = copy.deepcopy(RECORD)
    blank["weight_kg"] = None
    assert any(p == "weight_kg: required" for p in validate_record(blank))


def test_doses_must_be_in_time_order_without_duplicates():
    d0 = {"time_h": 0.0, "dose_mg": 210.0, "infusion_h": 1.0, "time_exact": True}
    for doses in ([d0, dict(d0, time_h=12.0), dict(d0, time_h=6.0)], [d0, d0]):
        assert any(p.startswith("doses:") and "order" in p
                   for p in validate_record(changed(doses=doses)))


def test_a_quantified_level_below_the_assay_limit_is_refused():
    low = changed(levels=[{"time_h": 5.0, "conc_mg_l": 0.5, "blq": False, "time_exact": True}])
    assert any("lloq" in p or "limit" in p for p in validate_record(low))


def test_postnatal_days_are_checked_against_age_at_any_age():
    assert any("disagree" in p for p in validate_record(changed(postnatal_age_days=10)))
    # A neonate recorded in completed days with age rounded to two decimals is consistent.
    ok = dict(copy.deepcopy(NEONATE), age_years=0.04, postnatal_age_days=12)
    assert validate_record(ok) == []


def test_a_change_in_ecmo_or_cooling_during_the_course_is_recorded_in_hours():
    assert validate_record(changed(critical_illness_change_h=30.0)) == []
    assert any(p.startswith("critical_illness_change_h:")
               for p in validate_record(changed(critical_illness_change_h=-2)))
