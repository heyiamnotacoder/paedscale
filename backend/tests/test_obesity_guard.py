"""Benchmark guard for the obesity size descriptor (#14).

With no descriptor chosen, /pk must return exactly what the base branch returned. The
fixture was captured from claude/project-thread-7cgfis before the feature existed; height and
sex are included in some cases to show they change nothing on their own.
"""

import json
import math
import os

from fastapi.testclient import TestClient

from api.main import app
from engine.pk_engine import compute_pediatric_dose

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "pk_tbw_baseline.json")


def same(a, b, path="body"):
    """Equal structure and keys; floats equal to 1e-9 relative (Python 3.12 changed float sum())."""
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), (path, set(a) ^ set(b))
        for k in a:
            same(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert isinstance(a, (int, float)) and isinstance(b, (int, float)), (path, a, b)
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12), (path, a, b)
    else:
        assert a == b, (path, a, b)


def test_pk_without_a_descriptor_is_unchanged_from_the_base_branch():
    client = TestClient(app)
    with open(FIXTURE) as f:
        rows = json.load(f)
    for row in rows:
        r = client.post("/pk", json=row["case"])
        assert r.status_code == row["status"], (row["case"], r.text)
        same(r.json(), row["body"], f"{row['case']}")


def test_engine_default_is_total_body_weight():
    r = compute_pediatric_dose(
        drug="vancomycin", weight_kg=55, cl_adult_l_h=4.6, vd_adult_l=49, fm={"renal_gfr": 0.9},
        target_metric="auc", age_years=10, adult_dose_mg_per_day=2000)
    assert r.body_size.descriptor == "tbw"
    assert r.body_size.weight_kg == r.weight_kg == 55
