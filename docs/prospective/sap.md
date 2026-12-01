# Statistical analysis plan: PaedScale prospective silent-mode validation at AIIMS

**Version 1.0 (draft for the Institute Ethics Committee), 2026-12-01.**
Companion to the protocol (`protocol.md`). The code that carries out this plan is
`backend/prospective/` (run `python -m prospective.run`); every rule below names the function
that implements it, and a test pins each one with a hand-worked example.

**Freeze.** This file's SHA-256 (line endings as LF) is recorded in
`backend/prospective/sap_freeze.json` with its version, date, status (draft or frozen) and the
code commit, and a test fails if the two differ. Version 1.0 is a draft until the principal investigator signs it off;
it must be frozen (a version entry dated before the first enrolment) before any real record
exists. Any later change is a dated amendment in section 14 with a new version and hash, and
an amendment made after any real level has been seen must say so.

---

## 1. Objectives

**Primary.** Estimate how accurately PaedScale's a priori (before any level) prediction matches
the first routine drug level measured in children receiving IV vancomycin, gentamicin or
amikacin at AIIMS.

**Secondary.** (a) Whether Bayesian refinement from earlier levels improves prediction of the
next level. (b) How often the child's own exposure would be on target under PaedScale's regimen
compared with the prescribed regimen. (c) How PaedScale's starting dose compares with the
prescribed dose. (d) How often PaedScale abstains, and why. (e) Performance in pre-specified
subgroups. (f) Whether the engine's own caution (its grade cap) tracks larger errors.

This is an estimation study. There is no hypothesis test and no success threshold; results are
reported as point estimates with 95% confidence intervals.

## 2. The index test (frozen)

The index test is the **deterministic** PaedScale engine path, run inside AIIMS on
de-identified records: the web calculator's steps (`engine/calculator.py` `calculator_dose`)
without its uncertainty band (`prospective.model.engine_prediction`; a test checks the two give
identical clearance, volume, dose, kidney, interaction and critical-illness results). The live
agent path is excluded, because it sends data to external services.

Its inputs are the child's covariates (weight, ages, gestational age, height, sex, serum
creatinine, measured creatinine clearance, ECMO, therapeutic hypothermia, co-medications) and
the frozen adult PK below (`backend/prospective/index_test.json`, each value with its source and
a verbatim quote; the adult reference is 70 kg; renal fraction maps to the engine's `renal_gfr`
maturation curve):

| Drug | Adult CL (L/h) | Adult V (L) | Renal fraction | Adult dose (mg/day) | Sources |
|---|---|---|---|---|---|
| Vancomycin | 4.06 (0.058 L/kg/h) | 25.55 (0.365 L/kg, midpoint of 0.3–0.43) | 0.75 | 2000 | FDA label, DailyMed set ID 1bda7fa4-fdee-410a-a216-02cfbf91632f |
| Gentamicin | 4.732 (0.0676 L/kg/h) | 12.88 (0.184 L/kg) | 0.70 | 280 | CL and V: PMID 8361865 (five healthy men; the external validation's adult reference). Renal fraction and dose: label, set ID 84f6eb1c-a287-489a-8c3e-aa5954cf1992 |
| Amikacin | 5.15 (100 mL/min in ~85.7 kg adults, scaled by (70/85.7)^0.75) | 19.6 (0.28 L/kg) | 0.94 | 1050 | FDA label, set ID f260ff2a-76a0-4672-9516-91c344b67890 |

The engine version is the repository commit at the freeze (recorded in the version entry). The
same commit is used for every child; an engine change during the study is an amendment and the
primary analysis stays on the frozen commit.

**Predicted level.** The child's predicted CL and V give every sampled level from the doses
actually given (amounts, start times and infusion durations), by the one-compartment,
zero-order-infusion model superposed over the dosing history (`engine/tdm.py`
`predict_concentrations`, the model the Bayesian refinement also fits). Dose changes need no
rule: each dose enters with its own amount and time.

**Abstention.** When the engine refuses the child (for example ages that conflict, a dosing
weight it cannot compute) or stops for safety (for example creatinine above 10 mg/dL), the
child is counted as an abstention with the engine's reason (`prospective.model.a_priori`). The
deterministic path is ungraded, so a refusal or safety stop is its equivalent of grade D.

## 3. Reference standard

The level measured by the AIIMS laboratory in routine care, with its assay method and lower
limit of quantification (LLOQ), recorded as in `data_dictionary.md`.

## 4. Analysis populations (`prospective.analysis.analyse`)

In order; each record is counted once, at the first step that removes it.

1. **Data-quality failures**: a record that fails `validate_record` (schema or
   de-identification), or shares its study ID with another record. Returned to the site for
   correction; not an exclusion.
2. **Exclusions**: dialysis or CRRT at any time in the course; no quantifiable level (every
   level below the LLOQ).
3. **Eligible**: everyone else. The denominator for abstention.
4. **Abstained**: the index test refused or stopped (section 2).
5. **Predicted**: everyone else. A predicted child with no level meeting the primary-set rules
   is counted as "no primary level".
6. **Primary set**: one level per predicted child (section 5).

The report gives every count, exclusions by reason, and what happened to every level (a
STROBE-style flow). It also describes the eligible children, overall and by drug: unit, sex,
age group, age and weight (median, quartiles), ECMO, cooling, co-medications, levels per child,
and missing height, creatinine and gestational age (`prospective.characteristics`).

## 5. Level rules (set before any data exist)

For each level of a predicted child (`prospective.analysis._level_rows`):

- **Below the LLOQ**: no fold error. Counted, with how many PaedScale also predicted below the
  LLOQ.
- **Before the first dose** (time ≤ the first dose's start): nothing to predict; no fold error.
- **During an infusion**: drawn after a dose started and before it ended. A level charted at
  the very minute a dose starts counts as a trough before it, not during.
- **Estimated time**: the level's time, or the start time of any dose before it, was not
  recorded to the minute (`time_exact` false).
- **After an ECMO or cooling change**: at or after `critical_illness_change_h`, because the a
  priori prediction uses the ECMO/cooling status at the first dose.

**Primary-eligible**: quantified, after the first dose, not during an infusion, exact times,
and not after an ECMO/cooling change.

**Primary set**: the **first primary-eligible level** of each predicted child, by time. (The
issue asked for "the first level per patient"; the first *eligible* one is used so that a
level that cannot be scored fairly, such as one drawn mid-infusion, does not remove the child.)

**Sensitivity set**: every quantified level after the first dose and not during an infusion,
including estimated times and levels after an ECMO/cooling change; several per child.

There is no imputation. Missing gestational age under 2 years: the engine assumes term and
the child is listed in the report as assumed term. Missing height or creatinine: no kidney
adjustment (the engine's default) and the child is unclassified for kidney impairment and
obesity.

## 6. Primary endpoint and metrics (`prospective.metrics`)

For a level, **fold error (FE) = predicted / observed**. Over a set of levels:

- **AFE** = 10^mean(log10 FE): bias (1 = unbiased; above 1, PaedScale over-predicts).
- **AAFE** = 10^mean(|log10 FE|): precision (1 = perfect).
- **Within 0.67–1.5×** (PaedScale's concordance band) and **within 0.8–1.25×**: the share of
  levels with FE in the band, edges included.

The headline result is the share within 0.67–1.5× in the primary set, all drugs pooled, with
AFE and AAFE reported alongside; each also by drug.

**Confidence intervals**: percentile 95% intervals from 2000 bootstrap resamples of
**children** (a child's levels are resampled together), seed 20261201
(`prospective.metrics.cluster_bootstrap`). The same seed and data give the same numbers.

## 7. Secondary endpoints (`prospective.analysis`, `prospective.refine`)

**(a) Bayesian refinement of the next level.** For each predicted child with two or more
primary-eligible levels, each such level after the first is predicted from a fit to the earlier
primary-eligible levels only: the individual CL and V are the maximum a posteriori estimate of
`engine/tdm.py` `map_fit`, with the index test's CL and V as the prior and the cited
between-child variability and residual error of `prior_variability` (#18; sources in
`docs/bayesian_tdm_2026-12.md`). Where no variability is cited (amikacin; ages outside the cited
bands) or the child lies outside the cited model's studied population (age, gestation, weight;
`outside_studied_ages`, as the product's `refine_dose` refuses), the child is "not fitted" and
counted. Reported: AFE, AAFE and both bands for the refined
predictions and for the a priori predictions of the same levels, and the **paired AAFE ratio,
refined / a priori**, with a child-clustered bootstrap CI (both arms of a child are resampled
together).

**(b) Simulated target attainment.** For each child with a cited target window (vancomycin
AUC24 400–600 mg·h/L; gentamicin peak and trough by age: `engine/target_concentration.py`
`TARGETS`, as the engine selects them), at least two doses and at least one primary-eligible
level: the individual CL and V are fitted to all the child's primary-eligible levels as in (a);
steady-state exposure (AUC24, end-of-infusion peak, pre-dose trough) is computed for two
regimens, (i) PaedScale's target-concentration regimen solved from the a priori CL and V, and
(ii) the **prescribed regimen**, defined as the median dose, the median interval between
consecutive doses and the median infusion time of the course. "On target" is the engine's own
`target_attained` (window and trough limit, with its rounding slack). Reported: the share on
target under each regimen, with the numbers not evaluable (no cited window, one dose, or no
eligible level) and not fitted. This is a simulation: no child received PaedScale's regimen.

**(c) Starting-dose concordance.** For each predicted child with at least two doses: PaedScale's
starting dose (the calculator's mg/kg/day) divided by the prescribed daily dose per kg (median
dose × 24 / median interval / weight); the share within 0.67–1.5×. The same ratio for
PaedScale's target-concentration regimen is reported where one exists. For gentamicin and
amikacin the calculator's dose is volume-matched to the adult label dose, which the engine is
known to under-dose for concentration-dependent aminoglycosides (CLAUDE.md, "known engine
limits"); this is expected and reported, not corrected.

**(d) Abstention.** Abstained / eligible, with each reason.

**(e) Subgroups** (`prospective.subgroups`), each with the primary-endpoint metrics:

- **Age group**: preterm neonate (< 28 days and gestational age < 37 weeks); term neonate
  (< 28 days, gestational age ≥ 37 weeks or unknown); infant (28 days to < 1 year); child (1 to
  < 12 years); adolescent (12 to < 18 years).
- **Neonatal or preterm** (pre-specified, the steepest maturation): < 28 days, or born before
  37 weeks and under 1 year.
- **Critical illness**: ECMO or therapeutic hypothermia at the first dose, a change in either
  during the course, or augmented renal clearance (the engine's kidney status "augmented").
- **Kidney impairment**: the engine applied a kidney fraction below two-thirds of normal for
  age and size; unclassified when the engine made no kidney estimate (no creatinine or height,
  or outside the cited equations, which includes most children under 2).
- **Obesity**: BMI-for-age at or above the 95th percentile (CDC 2000, Barlow 2007; the engine's
  `weight_status`); unclassified under 2 years or without height.
- **Sex**: female or male as recorded (for fairness reporting, TRIPOD+AI items 14 and 23a).

Subgroup results are descriptive; no interaction tests.

**(f) Engine caution.** The deterministic path is ungraded; the grade cap the engine sets
(critical illness, co-medication interactions) stands in for the grade. Primary-endpoint metrics
by cap (none, B, C) and the AAFE ratio of cap C to uncapped-or-B, with a child-clustered CI.
These are the only caps the engine sets; any other cap stops the analysis until the plan is
amended.

## 8. Sample size

Precision-based. For the primary metric (a proportion), a 95% CI half-width of about ±7% at the
least favourable proportion (50%) needs 1.96·√(0.25/n) ≤ 0.07, i.e. **n ≈ 196 children in the
primary set**; target 200. Allowing for about 17% who are excluded, abstain or have no
primary-eligible level (as in the synthetic run), **enrol about 245 children** (245 × 0.83 ≈ 203). Per drug the
intervals are wider (for 80 children, ±11%). The study runs for about 12 months or until 245
children are enrolled. **[OPEN: the expected monthly number of eligible children per drug must be
confirmed against AIIMS ward and laboratory volume before submission]** (see `ethics_checklist.md`); if 12 months cannot reach 200, the duration is extended or the
precision target relaxed by amendment before the first enrolment.

## 9. Software and reproducibility

Python (versions in `backend/requirements*.txt`), from `backend/`:

```bash
python -m prospective.run --data prospective/data     # real records, on an AIIMS machine only
python -m prospective.run --synthetic                 # the synthetic cohort (CI)
```

Outputs: `results.json` (every number), `report.md`, two figures, in
`prospective/output/<source>/`, which git ignores. The full pipeline runs on a synthetic cohort
of 200 children in CI on every push, in under two minutes, and gives a byte-identical
`results.json` on rerun.

## 10. Data handling

Only de-identified records (no names, hospital numbers, dates, phone numbers or addresses;
`prospective.deid`) enter the analysis, on an AIIMS machine. No record or result derived from
real data is committed to the repository or sent to any external service, including AI
services. See protocol section 10.

## 11. Reporting

TRIPOD+AI (Collins GS et al., BMJ 2024;385:e078378, PMID 38626948) for the evaluation of a
prediction model, and STROBE for the cohort; item-by-item mapping in `reporting_checklist.md`.

## 12. Limitations known before the study

- The gentamicin adult reference comes from one small study in five healthy men (PMID 8361865);
  it is the frozen reference of PaedScale's published external validation and is kept for
  consistency. Its doses were given per kg of lean body weight, and the abstract does not say
  whether its per-kg clearance and volume are per kg of lean or total weight; if lean, the
  70 kg adult reference is slightly high.
- Routine TDM samples are taken when clinicians choose; children with levels may differ from
  those without.
- Sample times in routine care can be imprecise; the primary set uses exact times only, and the
  sensitivity set shows the effect of including estimated ones.
- Prescribed regimens vary within a course; (b) and (c) summarise the course by medians.

## 13. Interim analyses

None. Data-quality checks (`validate_record`) run as records are entered; no performance
metric is computed until enrolment ends.

## 14. Versions and amendments

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First draft, written with the analysis code before any real data exist. |
