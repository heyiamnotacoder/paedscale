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
| `critical_illness_change_h` | number | no | h | ≥ 0, ≤ 2000 | Hours from the first dose at which ECMO or therapeutic hypothermia first started or stopped during the course; blank if neither changed. |
| `dialysis_or_crrt` | boolean | yes |  |  | On dialysis or CRRT at any time during the course (an exclusion). |
| `comedications` | coded list | yes |  | see the coded list | Other drugs given during the course, from the coded list below (empty list if none; anything not listed is "other"). |
| `doses` | rows | yes |  |  | Every IV dose of the study drug in the course, in order. |
| `levels` | rows | yes |  |  | Every routine level of the study drug in the course. |
| `assay` | object | yes |  |  | The laboratory assay used for the levels. |

## `doses` rows

| Field | Type | Required | Unit | Allowed | Description |
|---|---|---|---|---|---|
| `time_h` | number | yes | h | ≥ 0, ≤ 2000 | Start of this dose, hours from the start of the first dose. |
| `dose_mg` | number | yes | mg | > 0, ≤ 10000 | Amount actually given (not prescribed). |
| `infusion_h` | number | yes | h | > 0, ≤ 24 | Infusion duration. A push is recorded as its duration (3 minutes = 0.05 h), never 0. |
| `time_exact` | boolean | yes |  |  | True when the start time was recorded to the minute (drug chart or pump record); false when estimated. |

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

## Coded list: `comedications`

`acyclovir`, `amikacin`, `amphotericin b`, `azithromycin`, `carbamazepine`, `cefotaxime`, `ceftriaxone`, `cimetidine`, `clarithromycin`, `clopidogrel`, `colistin`, `cyclosporin`, `diltiazem`, `erythromycin`, `fluconazole`, `fluoxetine`, `fluvoxamine`, `furosemide`, `gentamicin`, `ibuprofen`, `indomethacin`, `iodinated contrast`, `itraconazole`, `ketoconazole`, `meropenem`, `moclobemide`, `nefazodone`, `omeprazole`, `pantoprazole`, `paracetamol`, `phenytoin`, `piperacillin-tazobactam`, `posaconazole`, `ranitidine`, `rifampicin`, `ritonavir`, `saquinavir`, `tacrolimus`, `telithromycin`, `ticlopidine`, `vancomycin`, `vasopressor or inotrope`, `verapamil`, `voriconazole`, `other`


## Cross-checks

- Under 2 years, `postnatal_age_days` is required. When given, it must agree with `age_years` within 3 days.
- The first dose is at `time_h` 0, and doses are in time order with no two at the same time.
- A level marked `blq` has no concentration at or above the assay's `lloq_mg_l`; a quantifiable level has a concentration at or above it.
- A blank optional field may be left out or sent as null.
- Fields not listed here are refused.

## Open items (to settle with AIIMS before the first enrolment)

- The laboratory's assay method and limit of quantification for each drug (fills `assay`).
- The source of each field: which hospital system (HIS/EMR, drug chart, pump record, laboratory system) the data collector reads it from.
- Whether timed-urine creatinine clearance is measured on the study wards (else `measured_crcl_ml_min_1_73m2` stays blank).
- The Hindi (or local-language) CRF, if data collectors need one.
