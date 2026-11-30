"""Drug-interaction clearance adjustment (issue #15): engine modifiers, the cited
perpetrator table and the resolver report. Deterministic; no API key, no network."""

import math
import re

import pytest

from engine.interactions import assess_interactions
from engine.pk_engine import compute_pediatric_dose, result_to_dict

ADULT = dict(drug="testdrug", weight_kg=70.0, age_years=40.0, cl_adult_l_h=10.0,
             vd_adult_l=50.0, target_metric="css", adult_dose_mg_per_day=1000.0)


# ---------------------------------------------------------------------------
# Slice 1: pathway_modifiers in the engine
# ---------------------------------------------------------------------------
def test_no_modifiers_leaves_every_output_unchanged():
    base = result_to_dict(compute_pediatric_dose(fm={"cyp3a4": 0.6, "renal_gfr": 0.4}, **ADULT))
    same = result_to_dict(compute_pediatric_dose(fm={"cyp3a4": 0.6, "renal_gfr": 0.4},
                                                 pathway_modifiers=None, **ADULT))
    assert same == base


def test_a_modifier_scales_only_its_own_pathway():
    fm = {"cyp3a4": 0.6, "renal_gfr": 0.4}
    base = compute_pediatric_dose(fm=fm, **ADULT)
    half = compute_pediatric_dose(fm=fm, pathway_modifiers={"cyp3a4": 0.5}, **ADULT)
    by = {p.pathway: p for p in half.pathways}
    was = {p.pathway: p for p in base.pathways}
    assert by["cyp3a4"].cl_child_l_h == pytest.approx(0.5 * was["cyp3a4"].cl_child_l_h)
    assert by["renal_gfr"].cl_child_l_h == pytest.approx(was["renal_gfr"].cl_child_l_h)
    # css dose follows clearance: the dose falls with the clearance.
    assert half.recommended_dose_mg_per_day < base.recommended_dose_mg_per_day


@pytest.mark.parametrize("mods", [{"ugt2b7": 0.5}, {"cyp3a4": 0.0}, {"cyp3a4": -1.0},
                                  {"cyp3a4": math.nan}, {"cyp3a4": math.inf}])
def test_a_modifier_for_a_pathway_the_drug_lacks_or_a_bad_multiplier_is_refused(mods):
    with pytest.raises(ValueError):
        compute_pediatric_dose(fm={"cyp3a4": 1.0}, pathway_modifiers=mods, **ADULT)


# ---------------------------------------------------------------------------
# Slice 2: one perpetrator end to end (cited table -> resolver -> report)
# ---------------------------------------------------------------------------
# Midazolam CR(CYP3A4) 0.91 and clarithromycin IR(CYP3A4) 0.94 are the final estimates in
# Loue & Tod 2014 (PMID 25274605), Tables IV and V. Ohno's AUC ratio 1/(1 - CR x IR):
# 1 / (1 - 0.91 x 0.94) = 1 / 0.1446 = 6.9156
MIDAZOLAM_ADULT = dict(ADULT, drug="midazolam", fm={"cyp3a4": 0.91})


def test_no_comedications_gives_no_report():
    assert assess_interactions(None, **MIDAZOLAM_ADULT) is None
    assert assess_interactions([], **MIDAZOLAM_ADULT) is None


def test_adult_auc_ratio_for_a_seeded_pair_matches_the_paper():
    rep = assess_interactions(["clarithromycin"], **MIDAZOLAM_ADULT)
    assert rep["auc_ratio"] == pytest.approx(6.92, abs=0.01)
    assert rep["pathway_modifiers"] == {"cyp3a4": pytest.approx(0.06)}
    (entry,) = rep["comedications"]
    assert entry["status"] == "applied"
    (effect,) = [e for e in entry["effects"] if e["status"] == "applied"]
    assert effect["enzyme"] == "CYP3A4" and effect["effect"] == "inhibitor"
    assert effect["value"] == 0.94 and "25274605" in effect["source"]
    assert effect["population"] == "adult"


def test_the_report_gives_adjusted_and_unadjusted_doses_side_by_side():
    rep = assess_interactions(["Clarithromycin"], **MIDAZOLAM_ADULT)
    plain = compute_pediatric_dose(**MIDAZOLAM_ADULT)
    assert rep["unadjusted_dose_mg_per_day"] == pytest.approx(plain.recommended_dose_mg_per_day)
    assert rep["adjusted_dose_mg_per_day"] == pytest.approx(
        plain.recommended_dose_mg_per_day / rep["auc_ratio"])
    adjusted = compute_pediatric_dose(pathway_modifiers=rep["pathway_modifiers"], **MIDAZOLAM_ADULT)
    assert rep["adjusted_dose_mg_per_day"] == pytest.approx(adjusted.recommended_dose_mg_per_day)


def test_a_strong_interaction_raises_an_alert_and_caps_the_grade():
    rep = assess_interactions(["clarithromycin"], **MIDAZOLAM_ADULT)
    assert rep["grade_cap"] == "B"
    assert any("STRONG INTERACTION" in a for a in rep["alerts"])
    assert any("ADULT INHIBITION/INDUCTION VALUE ASSUMED" in f for f in rep["flags"])


def test_a_weak_interaction_has_no_alert_but_still_caps_the_grade():
    rep = assess_interactions(["azithromycin"], **MIDAZOLAM_ADULT)  # IR 0.11
    assert 1.0 < rep["auc_ratio"] < 5
    assert rep["alerts"] == []
    assert rep["grade_cap"] == "B"


def test_age_effect_a_neonate_gets_a_smaller_auc_ratio_than_an_adolescent():
    # Two-pathway drug: half CYP3A4 (matures late), half GFR (matures earlier). The same strong
    # inhibitor hits a smaller share of a neonate's clearance (Salem 2013, PMID 23720017).
    two = dict(drug="testdrug", cl_adult_l_h=10.0, vd_adult_l=50.0, target_metric="css",
               adult_dose_mg_per_day=1000.0, fm={"cyp3a4": 0.5, "renal_gfr": 0.5})
    neonate = assess_interactions(["ritonavir"], weight_kg=3.5, pma_weeks=40.0, **two)
    teen = assess_interactions(["ritonavir"], weight_kg=50.0, age_years=14.0, **two)
    assert neonate["auc_ratio"] < teen["auc_ratio"]
    # Adolescent CYP3A4 is near adult, so the ratio approaches 1/(1 - 0.5 x 0.99) = 1.98.
    assert teen["auc_ratio"] == pytest.approx(1.98, abs=0.05)
    assert neonate["auc_ratio"] < 1.6


def test_an_interaction_on_a_pathway_the_drug_does_not_use_changes_nothing():
    rep = assess_interactions(["clarithromycin"], **dict(ADULT, drug="vancomycin",
                                                          fm={"renal_gfr": 0.95}))
    assert rep["pathway_modifiers"] == {}
    assert rep["auc_ratio"] == pytest.approx(1.0)
    assert rep["grade_cap"] is None
    assert rep["comedications"][0]["status"] == "no_shared_pathway"


# ---------------------------------------------------------------------------
# Slice 3: inducers and their time course
# ---------------------------------------------------------------------------
def test_inducer_auc_ratio_follows_ohno_2008():
    # Ohno 2008 abstract: rifampicin (IC 7.7) halves the AUC of a substrate with CR 0.13;
    # 1 / (1 + 0.13 x 7.7) = 0.4997.
    rep = assess_interactions(["rifampin"], **dict(ADULT, fm={"cyp3a4": 0.13}))
    assert rep["auc_ratio"] == pytest.approx(0.50, abs=0.01)
    assert rep["pathway_modifiers"] == {"cyp3a4": pytest.approx(8.7)}
    assert rep["comedications"][0]["matched"] == "rifampicin"
    assert rep["adjusted_dose_mg_per_day"] > rep["unadjusted_dose_mg_per_day"]


def test_an_inducer_carries_the_steady_state_time_course_flag():
    rep = assess_interactions(["carbamazepine"], **dict(ADULT, fm={"cyp3a4": 0.5}))
    flag = next(f for f in rep["flags"] if "STEADY-STATE INDUCTION ASSUMED" in f)
    assert "about 1 week" in flag and "2 weeks" in flag and "12882588" in flag
    assert rep["grade_cap"] == "B"
    inhibitor = assess_interactions(["clarithromycin"], **dict(ADULT, fm={"cyp3a4": 0.5}))
    assert not any("STEADY-STATE INDUCTION" in f for f in inhibitor["flags"])


def test_strong_induction_raises_an_alert():
    rep = assess_interactions(["rifampicin"], **MIDAZOLAM_ADULT)  # 1/(1+0.91x7.7) = 0.125
    assert rep["auc_ratio"] == pytest.approx(0.125, abs=0.005)
    assert any("STRONG INDUCTION" in a for a in rep["alerts"])


# ---------------------------------------------------------------------------
# Slice 4: several perpetrators, refusals and "not assessed" reporting
# ---------------------------------------------------------------------------
def test_an_unknown_comedication_is_listed_as_not_assessed_never_as_safe():
    rep = assess_interactions(["paracetamol", "Phenobarbital 5 mg/kg"], **MIDAZOLAM_ADULT)
    assert [c["status"] for c in rep["comedications"]] == ["not_assessed", "not_assessed"]
    assert all("not evidence" in c["reason"] for c in rep["comedications"])
    assert any("INTERACTION NOT ASSESSED" in f and "Phenobarbital" in f for f in rep["flags"])
    assert rep["pathway_modifiers"] == {} and rep["grade_cap"] is None


def test_an_enzyme_without_a_maturation_curve_is_not_assessed():
    rep = assess_interactions(["omeprazole"], **MIDAZOLAM_ADULT)  # CYP2C19 only
    (entry,) = rep["comedications"]
    assert entry["status"] == "not_assessed"
    assert "no maturation curve" in entry["reason"]
    assert entry["effects"][0]["status"] == "not_assessed_no_curve"
    assert any("CYP2C19" in f and "no maturation curve" in f for f in rep["flags"])


def test_a_perpetrator_with_one_assessable_and_one_unassessable_enzyme():
    rep = assess_interactions(["fluconazole"], **MIDAZOLAM_ADULT)
    (entry,) = rep["comedications"]
    assert entry["status"] == "applied"
    by = {e["enzyme"]: e["status"] for e in entry["effects"]}
    assert by == {"CYP3A4": "applied", "CYP2C19": "not_assessed_no_curve"}


def test_two_inhibitors_on_one_pathway_multiply():
    rep = assess_interactions(["erythromycin", "diltiazem"], **MIDAZOLAM_ADULT)
    # (1 - 0.81)(1 - 0.80) = 0.038
    assert rep["pathway_modifiers"] == {"cyp3a4": pytest.approx(0.038)}


def test_an_inhibitor_with_an_inducer_on_one_pathway_is_refused():
    rep = assess_interactions(["clarithromycin", "rifampicin"], **MIDAZOLAM_ADULT)
    assert rep["pathway_modifiers"] == {}
    assert rep["adjusted_dose_mg_per_day"] == pytest.approx(rep["unadjusted_dose_mg_per_day"])
    assert all(c["status"] == "not_assessed" and "mixed interaction" in c["reason"]
               for c in rep["comedications"])
    assert any("MIXED INTERACTION" in a for a in rep["alerts"])
    assert rep["grade_cap"] == "B"


def test_a_no_curve_effect_is_still_reported_when_the_other_enzyme_is_mixed():
    rep = assess_interactions(["fluconazole", "rifampicin"],
                              **dict(ADULT, drug="testdrug", fm={"cyp3a4": 0.91}))
    assert rep["pathway_modifiers"] == {}  # CYP3A4 is mixed, so nothing is applied
    by = {e["enzyme"]: e["status"] for e in rep["comedications"][0]["effects"]}
    assert by == {"CYP3A4": "not_assessed_mixed", "CYP2C19": "not_assessed_no_curve"}
    assert any("CYP2C19" in f for f in rep["flags"])


def test_the_caller_cannot_hand_in_its_own_modifiers():
    with pytest.raises(TypeError):
        assess_interactions(["clarithromycin"], pathway_modifiers={"cyp3a4": 0.5},
                            **MIDAZOLAM_ADULT)


def test_two_inducers_on_one_pathway_are_not_combined():
    rep = assess_interactions(["rifampicin", "carbamazepine"], **MIDAZOLAM_ADULT)
    assert rep["pathway_modifiers"] == {}
    assert any("MORE THAN ONE INDUCER" in a for a in rep["alerts"])


def test_the_same_comedication_twice_counts_once():
    once = assess_interactions(["clarithromycin"], **MIDAZOLAM_ADULT)
    twice = assess_interactions(["clarithromycin", "Clarithromycin 250 mg"], **MIDAZOLAM_ADULT)
    assert twice["pathway_modifiers"] == once["pathway_modifiers"]
    assert twice["comedications"][1]["status"] == "duplicate"


def test_the_drug_being_dosed_is_not_its_own_perpetrator():
    rep = assess_interactions(["fluconazole"], **dict(ADULT, drug="fluconazole",
                                                      fm={"renal_gfr": 0.8}))
    assert rep["comedications"][0]["status"] == "not_assessed"
    assert "drug being dosed" in rep["comedications"][0]["reason"]


def test_unattributed_clearance_is_named_as_not_assessed_for_interactions():
    rep = assess_interactions(["clarithromycin"], **MIDAZOLAM_ADULT)  # 9% unattributed
    assert any("9% of clearance is unattributed" in f for f in rep["flags"])


def test_a_drug_specific_curve_that_covers_the_enzyme_takes_the_interaction():
    rep = assess_interactions(["clarithromycin"], **dict(ADULT, drug="clindamycin",
                                                         fm={"clindamycin": 0.8}))
    assert set(rep["pathway_modifiers"]) == {"clindamycin"}


def test_every_table_entry_carries_a_citation():
    from engine.interactions import PERPETRATORS
    assert PERPETRATORS
    for name, effects in PERPETRATORS.items():
        assert effects, name
        for e in effects:
            assert re.search(r"PMID \d{7,8}|doi:10\.\d{4,}/", e["source"]), (name, e)
            assert e["population"] and e["perpetrator_dose"] and e["citation"], (name, e)
            assert e["effect"] in ("inhibitor", "inducer"), (name, e)
            if e["effect"] == "inhibitor":
                assert 0 < e["value"] < 1, (name, e)
            else:
                assert e["value"] > 0, (name, e)


# ---------------------------------------------------------------------------
# Uncertainty band: interaction values are not sampled
# ---------------------------------------------------------------------------
def test_the_band_names_the_interaction_values_as_without_uncertainty():
    from engine.interactions import interaction_uncertainty
    from engine.uncertainty import dose_uncertainty_interval
    rep = assess_interactions(["clarithromycin", "omeprazole"], **MIDAZOLAM_ADULT)
    pu = dose_uncertainty_interval(n_draws=200, pathway_modifiers=rep["pathway_modifiers"],
                                   **MIDAZOLAM_ADULT)
    plain = dose_uncertainty_interval(n_draws=200, **MIDAZOLAM_ADULT)
    # The band sits around the adjusted dose ...
    assert pu["engine_dose_mg_per_kg_per_day"] == pytest.approx(rep["adjusted_dose_mg_per_kg_per_day"])
    assert pu["dose_mg_per_kg_per_day"]["p50"] < plain["dose_mg_per_kg_per_day"]["p50"]
    # ... and says the interaction value is held fixed. Only applied values are listed.
    out = interaction_uncertainty(pu, rep)
    assert "interaction.clarithromycin.CYP3A4.IR" in out["parameters_without_uncertainty"]
    assert not any("omeprazole" in p for p in out["parameters_without_uncertainty"])
    assert "interaction" in out["method"].lower()


def test_no_band_change_without_an_applied_interaction():
    from engine.interactions import interaction_uncertainty
    pu = {"parameters_without_uncertainty": ["cyp3a4.hill"], "method": "m"}
    assert interaction_uncertainty(pu, None) == pu
    assert interaction_uncertainty(None, {"comedications": []}) is None


# ---------------------------------------------------------------------------
# Review fixes: the alert must fit what the engine did with the dose
# ---------------------------------------------------------------------------
def test_a_peak_matched_drug_is_told_the_dose_does_not_change_but_exposure_does():
    rep = assess_interactions(["clarithromycin"], **dict(MIDAZOLAM_ADULT, target_metric="cmax",
                                                         adult_interval_h=8.0))
    assert rep["adjusted_dose_mg_per_day"] == pytest.approx(rep["unadjusted_dose_mg_per_day"])
    (alert,) = rep["alerts"]
    assert "STRONG INTERACTION" in alert and "give the adjusted dose" not in alert
    assert "peak" in alert and "interval" in alert


def test_no_dose_advice_in_the_alert_when_the_engine_withheld_the_dose():
    rep = assess_interactions(["clarithromycin"], **dict(MIDAZOLAM_ADULT, route="oral",
                                                         oral_bioavailability=None))
    assert rep["adjusted_dose_mg_per_day"] is None
    (alert,) = rep["alerts"]
    assert "give the adjusted dose" not in alert and "no dose" in alert.lower()


def test_each_pathway_shows_its_interaction_multiplier_only_when_one_was_applied():
    plain = result_to_dict(compute_pediatric_dose(**MIDAZOLAM_ADULT))
    assert "interaction_modifier" not in plain["pathways"][0]
    hit = result_to_dict(compute_pediatric_dose(pathway_modifiers={"cyp3a4": 0.06}, **MIDAZOLAM_ADULT))
    assert hit["pathways"][0]["interaction_modifier"] == pytest.approx(0.06)


def test_a_combination_entry_is_split_so_no_medicine_is_dropped_silently():
    rep = assess_interactions(["lopinavir/ritonavir", "clarithromycin and fluconazole"],
                              **MIDAZOLAM_ADULT)
    by = {c["name"]: c["status"] for c in rep["comedications"]}
    assert by == {"lopinavir": "not_assessed", "ritonavir": "applied",
                  "clarithromycin": "applied", "fluconazole": "applied"}
    assert any("INTERACTION NOT ASSESSED: lopinavir" in f for f in rep["flags"])


def test_a_dose_unit_slash_is_not_read_as_a_combination():
    rep = assess_interactions(["clarithromycin 7.5 mg/kg/dose"], **MIDAZOLAM_ADULT)
    assert [c["name"] for c in rep["comedications"]] == ["clarithromycin 7.5 mg/kg/dose"]
