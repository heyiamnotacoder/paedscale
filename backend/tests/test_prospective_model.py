"""AIIMS prospective validation (issue #19): the index test's predicted levels.

Concentrations follow a one-compartment model with zero-order infusions, superposed over the
child's actual doses. Expected values are worked by hand from the closed-form equations.
"""

import json
import math
from pathlib import Path

import pytest

from prospective.model import INDEX_TEST, a_priori, concentrations

BOLUS = {"time_h": 0.0, "dose_mg": 100.0, "infusion_h": 0.0}


def test_a_bolus_decays_from_dose_over_volume():
    # CL 1 L/h, V 10 L: k = 0.1/h; C(5) = 100/10 · e^-0.5 = 6.0653
    assert concentrations([BOLUS], [5.0], cl_l_h=1.0, vd_l=10.0)[0] == pytest.approx(6.0653, abs=1e-4)


def test_an_infusion_rises_then_decays():
    dose = {"time_h": 0.0, "dose_mg": 100.0, "infusion_h": 1.0}
    end, later = concentrations([dose], [1.0, 3.0], cl_l_h=1.0, vd_l=10.0)
    assert end == pytest.approx(9.5163, abs=1e-4)      # 100/1 · (1 − e^-0.1)
    assert later == pytest.approx(7.7913, abs=1e-4)    # 9.5163 · e^-0.2


def test_doses_superpose_and_later_doses_do_not_count_yet():
    second = {"time_h": 12.0, "dose_mg": 100.0, "infusion_h": 0.0}
    c13, c11 = concentrations([BOLUS, second], [13.0, 11.0], cl_l_h=1.0, vd_l=10.0)
    assert c13 == pytest.approx(11.7737, abs=1e-4)     # 10 · (e^-1.3 + e^-0.1)
    assert c11 == pytest.approx(3.3287, abs=1e-4)      # 10 · e^-1.1


def test_every_index_test_value_is_sourced_and_quoted():
    for drug, pk in INDEX_TEST["drugs"].items():
        values = [pk[k] for k in ("cl_adult_l_h", "vd_adult_l", "adult_dose_mg_per_day")]
        values += list(pk["fm"].values())
        for v in values:
            assert v["source"] and v["quote"], (drug, v)


def test_label_quotes_are_verbatim_in_the_label_snapshots():
    labels = Path(__file__).resolve().parents[1] / "benchmark" / "labels"
    for drug, pk in INDEX_TEST["drugs"].items():
        text = " ".join(json.dumps(json.loads((labels / f"{drug}.json").read_text())).split())
        for v in [pk[k] for k in ("cl_adult_l_h", "vd_adult_l", "adult_dose_mg_per_day")] + \
                list(pk["fm"].values()):
            if v["source"].startswith("setid"):
                assert v["quote"] in text, (drug, v["quote"])


CHILD = {"study_id": "PS-0001", "drug": "vancomycin", "unit": "PICU", "sex": "F",
         "age_years": 3.4, "weight_kg": 14.2, "comedications": [], "ecmo": False,
         "therapeutic_hypothermia": False, "dialysis_or_crrt": False,
         "doses": [{"time_h": 0.0, "dose_mg": 210.0, "infusion_h": 1.0, "time_exact": True}],
         "levels": [{"time_h": 5.5, "conc_mg_l": 11.2, "blq": False, "time_exact": True}],
         "assay": {"method": "CMIA", "lloq_mg_l": 2.0}}


def test_a_priori_uses_the_calculator_clearance_and_volume_for_each_level():
    from engine.calculator import calculator_dose
    out = a_priori(CHILD)
    calc = calculator_dose(INDEX_TEST["drugs"]["vancomycin"],
                           {"weight_kg": 14.2, "age_years": 3.4, "sex": "F"})
    assert out["status"] == "predicted"
    assert out["cl_l_h"] == calc["cl_child_l_h"] and out["vd_l"] == calc["vd_child_l"]
    k = out["cl_l_h"] / out["vd_l"]
    by_hand = 210.0 / out["cl_l_h"] * (1 - math.exp(-k)) * math.exp(-k * 4.5)
    assert out["predicted_mg_l"] == [pytest.approx(by_hand, rel=1e-9)]


def test_a_refusal_by_the_engine_is_an_abstention_with_its_reason():
    toxic = dict(CHILD, serum_creatinine_mg_dl=12.0, height_cm=96.0)   # > 10 mg/dL safety stop
    out = a_priori(toxic)
    assert out["status"] == "abstained" and out["reason"]
    assert out["predicted_mg_l"] is None
