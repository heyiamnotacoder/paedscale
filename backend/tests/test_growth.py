"""Median weight-for-age reference (engine/growth.py): product code, used by the web
calculator's age sweep. The benchmark harness imports it from here, never the reverse."""

from engine.growth import median_weight_kg


def test_term_weights_come_from_who_under_five_and_cdc_after():
    # WHO 2006 day-0 medians: boys 3.3464, girls 3.2322 kg -> sex average 3.2893
    assert abs(median_weight_kg(age_days=0) - 3.2893) < 1e-3
    # CDC 2000 at 120.5 months: boys 32.088, girls 33.064 -> 32.576
    assert abs(median_weight_kg(age_days=120.5 * 30.4375) - 32.576) < 1e-2


def test_preterm_weight_comes_from_the_fenton_reference():
    # Fenton 2013 sex-averaged 50th centile at 28 wk PMA, read from the chart: about 1.13 kg
    assert abs(median_weight_kg(age_days=0, gestational_age_weeks=28) - 1.13) < 1e-9


def test_benchmark_uses_the_product_growth_reference():
    import benchmark.growth
    assert benchmark.growth.median_weight_kg is median_weight_kg
