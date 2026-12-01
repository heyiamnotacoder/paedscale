# PaedScale AIIMS prospective validation: data dictionary

Generated from `backend/prospective/schema.py` by `python -m prospective.schema` (run from `backend/`). Do not edit by hand; a test fails if this file and the schema differ.

One record per child per course of a study drug, as JSON. Times are hours from the start of the first dose. No names, hospital numbers, dates, phone numbers or addresses: `prospective.deid` refuses any record that has them.

## Record

| Field | Type | Required | Unit | Allowed | Description |
|---|---|---|---|---|---|
| `study_id` | str | yes |  |  | Study ID PS-0001 onwards, assigned at AIIMS. The key linking it to the patient never leaves AIIMS. |
| `drug` | str | yes |  | vancomycin / gentamicin / amikacin | Study drug. |
| `unit` | str | yes |  | NICU / PICU / ward | Where the child was treated at the first dose. |
| `sex` | str | yes |  | M / F | Sex recorded in the clinical record. |
| `age_years` | number | yes | years | ≥ 0, < 18 | Age at the first dose, in years to two decimals (never the date of birth). |
| `postnatal_age_days` | integer | no | days | ≥ 0, < 730 | Days since birth at the first dose. Required under 2 years. |
| `gestational_age_weeks` | number | no | weeks | ≥ 22, ≤ 44 | Gestational age at birth. Record under 2 years when known; if unknown the analysis assumes term and reports the assumption. |
| `weight_kg` | number | yes | kg | ≥ 0.3, ≤ 150 | Weight on the day of the first dose. |
| `height_cm` | number | no | cm | ≥ 20, ≤ 200 | Length or height closest to the first dose. |
| `serum_creatinine_mg_dl` | number | no | mg/dL | ≥ 0.05, ≤ 15 | Serum creatinine closest before the first dose (within 48 h). |
| `creatinine_method` | str | no |  | enzymatic / jaffe / unknown | Creatinine assay. |
| `measured_crcl_ml_min_1_73m2` | number | no | mL/min/1.73 m² | ≥ 1, ≤ 400 | Measured (timed-urine) creatinine clearance, if done within 48 h of the first dose. |
| `ecmo` | boolean | yes |  |  | On ECMO at the first dose. |
| `therapeutic_hypothermia` | boolean | yes |  |  | Receiving therapeutic hypothermia at the first dose. |
| `dialysis_or_crrt` | boolean | yes |  |  | On dialysis or CRRT at any time during the course (an exclusion). |
| `comedications` | text list | yes |  |  | Other drugs given during the course, as lower-case generic names (empty list if none). |
| `doses` | rows | yes |  |  | Every IV dose of the study drug in the course, in order. |
| `levels` | rows | yes |  |  | Every routine level of the study drug in the course. |
| `assay` | object | yes |  |  | The laboratory assay used for the levels. |

## `doses` rows

| Field | Type | Required | Unit | Allowed | Description |
|---|---|---|---|---|---|
| `time_h` | number | yes | h | ≥ 0, ≤ 2000 | Start of this dose, hours from the start of the first dose. |
| `dose_mg` | number | yes | mg | > 0, ≤ 10000 | Amount actually given (not prescribed). |
| `infusion_h` | number | yes | h | ≥ 0, ≤ 24 | Infusion duration; 0 for a bolus. |

## `levels` rows

| Field | Type | Required | Unit | Allowed | Description |
|---|---|---|---|---|---|
| `time_h` | number | yes | h | ≥ 0, ≤ 2000 | Sample time, hours from the start of the first dose. |
| `conc_mg_l` | number (may be empty) | yes | mg/L | ≥ 0, ≤ 500 | Measured concentration; empty when below the limit of quantification. |
| `blq` | boolean | yes |  |  | True when the lab reported the level below its limit of quantification. |
| `time_exact` | boolean | yes |  |  | True when the sample time was recorded to the minute (lab or nursing timestamp); false when estimated. |

## `assay` fields

| Field | Type | Required | Unit | Allowed | Description |
|---|---|---|---|---|---|
| `method` | str | yes |  | CMIA / PETINIA / KIMS / EMIT / FPIA / HPLC / LC-MS/MS / other | Assay method code. |
| `lloq_mg_l` | number | yes | mg/L | > 0, ≤ 50 | Lower limit of quantification of the assay. |

## Cross-checks

- Under 2 years, `postnatal_age_days` is required and must agree with `age_years` within 2 days.
- The first dose is at `time_h` 0.
- A level marked `blq` has no concentration at or above the assay's `lloq_mg_l`; a quantifiable level has a concentration.
- Fields not listed here are refused.
