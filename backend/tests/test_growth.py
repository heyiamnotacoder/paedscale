"""Median weight-for-age reference (engine/growth.py) is product code. Its values are guarded
by tests/test_benchmark.py; this pins that the harness imports it from the engine, never the
reverse (tests/test_benchmark.py also checks product code never imports benchmark)."""

from engine.growth import median_weight_kg


def test_benchmark_uses_the_product_growth_reference():
    import benchmark.growth
    assert benchmark.growth.median_weight_kg is median_weight_kg
