"""The benchmark's growth reference lives in the product engine (engine/growth.py).

Moved there unchanged so the web calculator can use it; this module keeps the harness's
existing import path. The harness may import product code, never the reverse.
"""

from engine.growth import FENTON_2013_P50_APPROX, median_weight_kg  # noqa: F401
