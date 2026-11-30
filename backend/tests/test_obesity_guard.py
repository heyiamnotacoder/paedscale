"""Benchmark guard for the obesity size descriptor (#14).

With no descriptor chosen, /pk must return exactly what the base branch returned. The
fixture was captured from claude/project-thread-7cgfis before the feature existed; height and
sex are included in some cases to show they change nothing on their own.
"""

import json
import os

from fastapi.testclient import TestClient

from api.main import app
from engine.pk_engine import compute_pediatric_dose

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "pk_tbw_baseline.json")


def test_pk_without_a_descriptor_is_unchanged_from_the_base_branch():
    client = TestClient(app)
    for row in json.load(open(FIXTURE)):
        r = client.post("/pk", json=row["case"])
        assert r.status_code == row["status"], (row["case"], r.text)
        body = r.json()
        for key, expected in row["body"].items():
            assert body[key] == expected, (row["case"], key)


def test_engine_default_is_total_body_weight():
    r = compute_pediatric_dose(
        drug="vancomycin", weight_kg=55, cl_adult_l_h=4.6, vd_adult_l=49, fm={"renal_gfr": 0.9},
        target_metric="auc", age_years=10, adult_dose_mg_per_day=2000)
    assert r.size_descriptor == "tbw"
    assert r.dosing_weight_kg == 55
    assert r.total_body_weight_kg == 55
    assert r.dose_mg_per_kg_dosing_weight_per_day == r.recommended_dose_mg_per_kg_per_day
