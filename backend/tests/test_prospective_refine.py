"""AIIMS prospective validation (issue #19): the adapter over the Bayesian TDM feature (#18)."""

import pytest

from engine.tdm import map_fit, prior_variability
from prospective.model import a_priori, engine_child
from prospective.refine import tdm_refine

DOSES = [{"time_h": t, "dose_mg": 210.0, "infusion_h": 1.0, "time_exact": True}
         for t in (0.0, 6.0, 12.0, 18.0)]
CHILD = {"study_id": "PS-0001", "drug": "vancomycin", "unit": "PICU", "sex": "F",
         "age_years": 3.4, "weight_kg": 14.2, "comedications": [], "ecmo": False,
         "therapeutic_hypothermia": False, "dialysis_or_crrt": False, "doses": DOSES,
         "levels": [], "assay": {"method": "CMIA", "lloq_mg_l": 2.0}}
LEVELS = [{"time_h": 17.75, "conc_mg_l": 9.0}, {"time_h": 20.0, "conc_mg_l": 24.0}]


def test_the_refiner_is_tdm_map_fit_with_the_index_test_as_prior():
    prior = a_priori(CHILD)
    out = tdm_refine(CHILD, prior, LEVELS)
    direct = map_fit(prior["cl_l_h"], prior["vd_l"],
                     prior_variability("vancomycin", engine_child(CHILD)), DOSES, LEVELS)
    assert out == {"cl_l_h": pytest.approx(direct["cl_l_h"]), "vd_l": pytest.approx(direct["vd_l"])}


def test_a_drug_without_cited_variability_is_not_fitted():
    rec = dict(CHILD, drug="amikacin")
    assert tdm_refine(rec, a_priori(rec), LEVELS) is None
