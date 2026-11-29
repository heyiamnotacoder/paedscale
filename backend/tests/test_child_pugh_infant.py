"""
Child-Pugh from labs is not computed for young infants.

Total bilirubin is physiologically raised in newborns (Kemper 2022 AAP guideline) and the
prothrombin time / INR is longer than adult values until about 6 months (Andrew 1987), so
adult Child-Pugh points would inflate the class of a healthy baby's liver. Under 26 weeks
postnatal the calculator abstains and a clinician-entered class is required.
"""

from engine.child_pugh import (
    INFANT_CHILD_PUGH_FLAG,
    hi_gate_error,
    resolve_child_pugh,
)

# A healthy 1-week-old: bilirubin 9 mg/dL (3 points), albumin 3.0 (2), INR 1.6 (1),
# no ascites, no encephalopathy -> adult scoring would say 8 = class B. Bilirubin drives it here;
# an INR of 1.7-2.3 (2 points) is the coagulation route to the same over-scoring.
NEWBORN_LABS = dict(bilirubin_mg_dl=9.0, albumin_g_dl=3.0, inr=1.6,
                    ascites="none", encephalopathy="none")


def _case(**kw):
    c = {"drug": "midazolam", "calculator_mode": "pediatric", "hepatic_impairment": True,
         "weight_kg": 3.4}
    c.update(kw)
    return c


def test_newborn_labs_are_not_turned_into_a_child_pugh_class():
    patch = resolve_child_pugh(_case(age_years=0.02, postnatal_age_weeks=1, **NEWBORN_LABS))
    assert "child_pugh" not in patch
    assert patch["child_pugh_calc_skipped"] == INFANT_CHILD_PUGH_FLAG


def test_newborn_with_only_labs_is_asked_for_an_entered_class():
    err = hi_gate_error(_case(age_years=0.02, postnatal_age_weeks=1, **NEWBORN_LABS))
    assert err and "class" in err.lower() and "6 months" in err


def test_entered_class_still_works_for_a_newborn():
    case = _case(age_years=0.02, postnatal_age_weeks=1, child_pugh="B", **NEWBORN_LABS)
    assert hi_gate_error(case) is None
    patch = resolve_child_pugh(case)
    assert patch["child_pugh"] == "B" and patch["child_pugh_source"] == "entered"
    assert patch["child_pugh_calc_skipped"] == INFANT_CHILD_PUGH_FLAG


def test_age_in_days_or_years_also_counts():
    assert "child_pugh" not in resolve_child_pugh(_case(postnatal_age_days=10, **NEWBORN_LABS))
    assert "child_pugh" not in resolve_child_pugh(_case(age_years=0.3, **NEWBORN_LABS))


def test_older_child_is_still_calculated():
    patch = resolve_child_pugh(_case(age_years=8, **NEWBORN_LABS))
    assert patch["child_pugh"] == "B" and patch["child_pugh_source"] == "calculated"


def test_agent_flag_explains_why_the_labs_were_not_scored():
    from agents.agent import _normalize_case, _organ_function_flags

    n = _normalize_case(_case(age_years=0.02, postnatal_age_weeks=1, child_pugh="B",
                              **NEWBORN_LABS))
    assert any(INFANT_CHILD_PUGH_FLAG in f for f in _organ_function_flags(n))


# --- Review of the first commit: corrected age, signs-missing gate, entered-class wording ----

def test_preterm_infant_uses_corrected_age():
    # GA 28 wk, 30 wk postnatal -> PMA 58 wk, corrected age ~18 wk: still under 6 months.
    patch = resolve_child_pugh(_case(age_years=30 / 52, gestational_age_weeks=28,
                                     postnatal_age_weeks=30, **NEWBORN_LABS))
    assert "child_pugh" not in patch


def test_term_infant_past_six_months_is_calculated():
    patch = resolve_child_pugh(_case(age_years=30 / 52, gestational_age_weeks=40,
                                     postnatal_age_weeks=30, **NEWBORN_LABS))
    assert patch["child_pugh_source"] == "calculated"


def test_infant_with_labs_but_no_signs_gets_the_infant_message():
    labs = dict(NEWBORN_LABS)
    labs.pop("ascites")
    err = hi_gate_error(_case(age_years=0.02, postnatal_age_weeks=1, **labs))
    assert "6 months" in err


def test_flag_wording_when_a_class_was_entered():
    from agents.agent import _normalize_case, _organ_function_flags

    n = _normalize_case(_case(age_years=0.02, postnatal_age_weeks=1, child_pugh="B",
                              **NEWBORN_LABS))
    text = " ".join(_organ_function_flags(n))
    assert "entered class" in text and "is required" not in text



def test_unusable_or_conflicting_ages_refuse_to_score_rather_than_fail_open():
    # Older children, so only the age check (not the under-6-months rule) can stop the score.
    for ages in (dict(age_years=3, gestational_age_weeks=19),
                 dict(age_years=3, postnatal_age_weeks=-2),
                 dict(age_years=0.2, postnatal_age_weeks=40),
                 dict(age_years=3, pma_weeks=80, postnatal_age_weeks=40)):
        patch = resolve_child_pugh(_case(**ages, **NEWBORN_LABS))
        assert "child_pugh" not in patch, ages
        assert "age" in patch["child_pugh_calc_skipped"].lower(), ages
        assert patch["child_pugh_calc_skipped"] != INFANT_CHILD_PUGH_FLAG, ages


def test_gate_names_the_age_problem_not_the_newborn_rule():
    msg = hi_gate_error(_case(age_years=3, gestational_age_weeks=19, **NEWBORN_LABS))
    assert msg and "gestational age" in msg and "newborn" not in msg


def test_flag_does_not_overstate_the_infant_inr():
    assert "INR would inflate" not in INFANT_CHILD_PUGH_FLAG
