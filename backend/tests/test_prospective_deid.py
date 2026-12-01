"""AIIMS prospective validation (issue #19): the de-identification validator.

Only de-identified records may leave the hospital. The validator is the gate: it must reject
names, MRN/UHID-like numbers, exact dates (of birth or anything else), phone numbers, email and
postal addresses, wherever they appear in a record. Every example here is synthetic.
"""

import copy

import pytest

from prospective.deid import identifier_problems

CLEAN = {
    "study_id": "PS-0001",
    "drug": "vancomycin",
    "unit": "PICU",
    "sex": "F",
    "age_years": 3.4,
    "weight_kg": 14.2,
    "height_cm": 96.0,
    "serum_creatinine_mg_dl": 0.3,
    "comedications": ["meropenem", "furosemide"],
    "doses": [{"time_h": 0.0, "dose_mg": 210.0, "infusion_h": 1.0}],
    "levels": [{"time_h": 5.5, "conc_mg_l": 11.2, "blq": False, "time_exact": True}],
    "assay": {"method": "CMIA", "lloq_mg_l": 2.0},
}


def with_(path, value):
    r = copy.deepcopy(CLEAN)
    target = r
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return r


def test_a_clean_synthetic_record_passes():
    assert identifier_problems(CLEAN) == []


@pytest.mark.parametrize("key", ["name", "patient_name", "Mother Name", "mrn", "UHID",
                                 "cr_number", "date_of_birth", "dob", "phone", "mobile",
                                 "email", "address", "pincode", "aadhaar"])
def test_an_identifier_field_is_rejected_by_its_name(key):
    problems = identifier_problems(with_([key], "x"))
    assert problems and key in problems[0]


@pytest.mark.parametrize("text, kind", [
    ("Priya Sharma", "name"),                       # a name typed into a free-text field
    ("UHID 104523987", "MRN"),
    ("104523987", "MRN"),
    ("12/03/2024", "date"),
    ("2024-03-12", "date"),
    ("12 March 2024", "date"),
    ("+91 98765 43210", "phone"),
    ("9876543210", "phone"),
    ("parent@example.com", "email"),
    ("H.No. 12, Sector 4, Rohtak 124001", "address"),
    ("PRIYA SHARMA", "name"),                       # capitals, as hospital systems export
    ("Baby of Sunita", "name"),                     # how newborns are named on the ward
    ("B/O Sunita", "name"),
    ("Rohtak, Haryana", "name"),
    ("12-Mar-2024", "date"),
    ("March 2024", "date"),
    ("12/03", "date"),
    ("1234 5678 9012", "national ID"),              # Aadhaar, spaced
    ("12-3456-7890-1234", "national ID"),           # ABHA
    ("98 76 54 32 10", "phone"),
    ("IPD 12345", "MRN"),
])
def test_identifiers_inside_a_value_are_rejected_wherever_they_are(text, kind):
    # Put the text in a nested free-text slot: a co-medication name.
    problems = identifier_problems(with_(["comedications"], ["meropenem", text]))
    assert any(kind in p for p in problems), (text, problems)
    assert any("comedications[1]" in p for p in problems)


def test_a_hospital_number_typed_as_a_number_is_rejected():
    assert any("MRN" in p for p in identifier_problems(with_(["assay", "lloq_mg_l"], 104523987)))


@pytest.mark.parametrize("text", ["colony stimulating factor", "nerve block", "dobutamine",
                                  "LC-MS/MS", "PICU", "co-trimoxazole"])
def test_clinical_words_are_not_mistaken_for_identifiers(text):
    assert identifier_problems(with_(["comedications"], [text])) == []


@pytest.mark.parametrize("key", ["birth_weight_kg", "dobutamine_dose", "contact_isolation"])
def test_clinical_field_names_are_not_mistaken_for_identifiers(key):
    # (The schema refuses them as unknown fields; the de-identification gate must not call
    # them identifiers.)
    assert identifier_problems(with_([key], 1.0)) == []


def test_the_study_id_must_be_the_study_format_not_a_hospital_number():
    assert any("study_id" in p for p in identifier_problems(with_(["study_id"], "AIIMS-104523")))


def test_lower_case_drug_names_and_coded_assays_pass_as_the_dictionary_asks():
    # The data dictionary asks for co-medications as lower-case generic names and the assay
    # as a code, so capitalised words can be refused as a possible name (false positives are
    # the safe side for data protection).
    r = with_(["assay"], {"method": "LC-MS/MS", "lloq_mg_l": 0.5})
    r["comedications"] = ["piperacillin-tazobactam", "amphotericin b", "co-trimoxazole"]
    assert identifier_problems(r) == []
    capitalised = with_(["comedications"], ["Piperacillin Tazobactam"])
    assert any("name" in p for p in identifier_problems(capitalised))
