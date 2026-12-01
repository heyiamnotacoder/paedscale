# Bayesian dose refinement from measured levels (issue #18)

`backend/engine/tdm.py`, `POST /tdm`. Decision support only: the result needs pharmacist review
and is never applied automatically.

## What it does

1. **Prior.** PaedScale's own prediction for this child: the typical clearance (CL) and volume
   (V) from the engine (allometry × maturation × organ function, with the obesity, interaction
   and critical-illness adjustments when they apply). The caller passes these numbers with a
   `basis` saying where they came from; the result page sends the target-concentration card's
   `predicted_pk`.
2. **Spread of the prior.** Between-child variability (omega) for CL and V and the residual
   error of a level (sigma) come from a cited pediatric population PK model for the drug and age
   band (table below). No entry means no fit: the result says so (cite-or-abstain).
3. **Fit.** One-compartment IV intermittent infusion, superposed over the whole dosing history
   (Sawchuk & Zaske 1976, PMID 950590). Maximum a posteriori (MAP) estimation on log CL and
   log V (Sheiner & Beal 1982, PMID 7153881), started at the prior with a bounded L-BFGS-B
   search (at most 5 omegas from the prior).
4. **Uncertainty.** The posterior is integrated on a 161 × 161 grid centred on the mode, scaled
   by the Laplace (curvature) SDs and spanning ± 6 of them. The 90% credible intervals are the
   5th to 95th percentiles of the marginal posteriors. Shrinkage is posterior / prior variance of
   log CL (log V): 1 means the levels added nothing, above 1 means the levels conflict with the
   prior (flagged).
5. **Exposure and regimen.** The current regimen (last dose, its infusion, the gap since the
   dose before) is evaluated at steady state with the individual CL and V. The refined regimen
   comes from the existing target-concentration solver (`solve_regimen`, PR #11) on the
   individual CL and V, with the same cited target windows. The probability of target
   attainment (PTA) for each regimen is the posterior mass of the grid where the regimen meets
   the window (and the trough limit for gentamicin). The issue asked for posterior draws; the
   grid is the same posterior integrated deterministically, to about 1 percentage point.
6. **Cross-check.** With two post-infusion levels in one interval, a Sawchuk–Zaske result
   (k from the two levels, V from the back-extrapolated peak) is shown alongside. It does not use
   the prior. In the first interval it assumes no drug before the dose; in a later interval it
   assumes steady state, so early in a course (before about 4 half-lives) it is approximate. The
   levels must be after the infusion; the user is responsible for them being after distribution.
7. **Sensitivity.** The fit is repeated with every omega halved and doubled; if the refined daily
   dose moves more than 20%, the result is called prior-sensitive.

## Cited variability values

Each value was read from the paper's full text in PubMed Central on 2026-12-01.

| Drug, age band | Source | omega CL | omega V | Residual error | Studied population |
| --- | --- | --- | --- | --- | --- |
| Vancomycin, ≥ 3 months | Le et al. 2013, PMID 23340565, Table 4 | √0.125 = 0.354 | √0.031 = 0.176 | proportional √0.0857 = 0.293 | 702 children, 3 months to 21 years |
| Vancomycin, ≤ 3 months | Frymoyer et al. 2014, PMID 25136027, as restated by Stockmann et al. 2015, PMID 25998107 | 21.6% | 10.9% | 20.5% + 1.3 mg/L | 249 neonates, PMA 24–53 weeks, 0.5–6.3 kg |
| Gentamicin, neonate | Fuchs et al. 2014, PMID 24938850, Table 2 (final model) | 28% | 18% (central volume) | 18% + 0.10 mg/L | 1,449 neonates, GA 24–42 weeks, postnatal age 0–94 days |
| Gentamicin, child | Llanos-Paez et al. 2020, PMID 31712209, final model | 16.5% | 26.0% (V1, non-oncology) | 29.3% + 0.05 mg/L | 538 children (mean age about 6 years) |

How the numbers were read:

- **omega.** A reported omega² is square-rooted; a reported %CV is used as omega (the
  √omega² convention of NONMEM, which each paper used; the exact log-normal CV differs by less
  than 5% at these sizes).
- **Two-compartment sources** (Fuchs, Llanos-Paez): the central-volume omega stands in for the
  one-compartment V. This probably understates V uncertainty; it is listed on every result and
  the sensitivity check covers it.
- **Covariates.** Every source explains part of the variability with covariates PaedScale's
  prior does not use (serum creatinine, gestational age, normal fat mass, dopamine), so the cited
  omega may be too narrow for PaedScale's prior. Listed on every result; covered by the
  sensitivity check.
- **Correlation.** CL and V are independent in the prior. Le 2013 reports a 13% CL–V covariance;
  it is not used (listed on the result).
- **Le 2013 residual error** is proportional only. It is fitted on the log scale
  (log-transform both sides), because on the natural scale a level far below the prediction can
  never be more than 1/0.29 ≈ 3.4 SDs off, which gave a two-peaked posterior in review.
- **Llanos-Paez 2020** also reports 20.7% between-occasion variability in CL. It is not modelled:
  levels from different courses count as one occasion (listed on the result).

**Studied ranges are enforced.** A child outside the source population is refused with the
reason: Le 2013 up to 21 years; Frymoyer 2014 PMA 24–53 weeks and 0.5–6.3 kg; Fuchs 2014 GA 24–42
weeks and postnatal age 0–94 days (a range the case does not give, such as an unknown gestation,
is not checked). Llanos-Paez 2020 states no upper age; PaedScale stops at 18 years and says so
in the refusal.

Not covered yet (refused with the reason): amikacin and tobramycin, and vancomycin or gentamicin
outside the bands above. Candidates for a follow-up: De Cock et al. 2012 (amikacin, neonates,
PMID 22229883; full text not open) and De Cock et al. 2014 (gentamicin, tobramycin, vancomycin,
1 day to 18 years, PMID 24789450; omega on CL only, no V variability).

## Choices that are PaedScale's, not the sources'

- Credible intervals by grid integration instead of a pure Laplace interval. A symmetric Laplace
  interval was 12% off the importance-sampling posterior for a single trough (the posterior is
  skewed); the grid agrees within 3% (`tests/test_tdm.py`).
- Flags: fitted CL or V more than 2-fold from the prediction; a level drawn during an infusion
  (fitted as entered, flagged); the search limit reached; shrinkage above 1 or a curvature that
  is not positive definite; the Sawchuk–Zaske CL more than 1.5-fold from the Bayesian CL (the
  width PaedScale uses for guideline concordance).
- The 18-year upper age for Llanos-Paez 2020 (above).
- Safety bounds: the refined regimen is checked against the toxic and effective mg/kg/day bounds
  and the adult daily dose when the caller passes them. Above the toxic bound the regimen,
  exposure, PTA and the solver's notes are withheld (`refined.blocked`, `refined.block_reason`)
  and the reason is the first alert.
- The single-trough acceptance test is stated for the children TDM is for: among simulated
  children whose true CL is more than one omega from the prediction, more than 90% move closer
  with one trough, and the median CL error falls by at least a quarter. Over all children only
  about 64% move closer, because a trough's residual error (29%) is close to the prior spread
  (35%) and a child near the prediction can move either way.
- Inputs: times in hours from the first dose, concentrations in mg/L, IV intermittent infusions
  up to 24 h. Below-limit levels, oral or continuous-infusion histories are refused.

## API

`POST /tdm` (deterministic, no API key). Request:

```json
{
  "drug": "vancomycin", "weight_kg": 20, "age_years": 6,
  "prior": {"cl_l_h": 2.0, "vd_l": 14.0, "basis": "PaedScale target-concentration card"},
  "doses":  [{"time_h": 0, "dose_mg": 300, "infusion_h": 1}, {"time_h": 6, "dose_mg": 300, "infusion_h": 1}],
  "levels": [{"time_h": 11.9, "conc_mg_l": 9.5}]
}
```

Optional: `pma_weeks`, `gestational_age_weeks`, `postnatal_age_weeks`, `target_id`,
`interval_h`, `aim`, and the safety bounds `toxic_dose_mg_per_kg_per_day`,
`effective_dose_mg_per_kg_per_day`, `adult_dose_mg_per_day`. Impossible entries (non-positive amounts, times out of order, a
level before the first dose, unusable ages) return 400 with every reason; a malformed body (a
missing or non-numeric field) gets FastAPI's standard 422. The response keys are stable for the prospective validation (#19):
`available`, `reason`, `prior`, `variability`, `individual` (CL, V, t½ with 90% intervals,
shrinkage), `levels` (observed vs individual and prior predictions), `curve`, `current`,
`refined` (regimen, exposure, PTA, `blocked`, `block_reason`), `sawchuk_zaske`, `sensitivity`, `warnings`, `alerts`,
`assumptions`.

Engine functions for other code: `predict_concentrations`, `prior_variability`, `map_fit`,
`simulate_levels`, `sawchuk_zaske`, `refine_dose`.
