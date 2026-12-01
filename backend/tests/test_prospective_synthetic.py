"""AIIMS prospective validation (issue #19): the synthetic cohort that proves the pipeline in CI.

Synthetic children are drawn around the index test's own prediction with published
between-subject variability, so an unbiased pipeline must recover an average fold error near 1.
"""

import pytest

from prospective.analysis import analyse
from prospective.schema import DRUGS, validate_record
from prospective.subgroups import AGE_GROUPS, age_group
from prospective.synthetic import synthetic_cohort


@pytest.fixture(scope="module")
def cohort():
    return synthetic_cohort()          # the cohort CI reports on (200 children)


def test_every_synthetic_record_is_a_valid_de_identified_record(cohort):
    for rec in cohort:
        assert validate_record(rec) == [], (rec["study_id"], validate_record(rec))


def test_the_cohort_covers_every_drug_and_age_group(cohort):
    assert {r["drug"] for r in cohort} == set(DRUGS)
    assert {age_group(r) for r in cohort} == set(AGE_GROUPS)


def test_the_same_seed_gives_the_same_cohort():
    assert synthetic_cohort(n=15, seed=4) == synthetic_cohort(n=15, seed=4)
    assert synthetic_cohort(n=15, seed=4) != synthetic_cohort(n=15, seed=5)


def test_the_pipeline_plumbing_gives_back_the_unbiased_truth_it_was_built_from(cohort):
    # A plumbing check, not evidence: the synthetic truth IS the prediction plus noise, so a
    # wiring error (wrong level, wrong dose, swapped CL/V) is what would move AFE away from 1.
    pooled = analyse(cohort, n_boot=100)["primary"]["pooled"]
    assert pooled["n"] >= 150
    assert 0.85 <= pooled["afe"] <= 1.18
    assert pooled["within_0_67_1_5"] >= 0.5      # the cited variability is wide


def test_the_synthetic_run_exercises_abstention_end_to_end(cohort):
    ab = analyse(cohort, n_boot=20)["abstention"]
    assert ab["n_abstained"] >= 1
    assert all("SAFETY STOP" in a["reason"] or "creatinine" in a["reason"].lower()
               for a in ab["reasons"])
