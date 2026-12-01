# Reporting checklist: TRIPOD+AI and STROBE

PaedScale AIIMS silent-mode validation, version 1.0 (draft), 2026-12-01.

Where each reporting item is (or will be) met. **Prot** = `protocol.md`, **SAP** = `sap.md`,
**Report** = the analysis report `prospective.run` writes (`report.md`), **CRF** =
`data_dictionary.md`, **Paper** = the results manuscript, written after the analysis.

## TRIPOD+AI

Collins GS et al. TRIPOD+AI statement: updated guidance for reporting clinical prediction models
that use regression or machine learning methods. BMJ 2024;385:e078378 (PMID 38626948). Items
are paraphrased here; use the published checklist when submitting.

This study **evaluates** an existing model (E). PaedScale is not fitted to any data: its
clearance and volume come from frozen adult pharmacokinetics, allometric scaling and published
maturation curves. Items that apply only to model development (D) are marked as such.
Methods items map to protocol and SAP sections; results items map to the section of the
analysis report that produces them, and discussion items to the paper.

| Item | Topic (paraphrased) | D/E | Where |
|---|---|---|---|
| 1 | Title: development or evaluation of a prediction model, population, outcome | D;E | Prot title; CTRI scientific title; Paper |
| 2 | Abstract (TRIPOD+AI for Abstracts) | D;E | Paper |
| 3a | Healthcare context and rationale, existing models | D;E | Prot 1 |
| 3b | Target population, intended purpose in the care pathway, intended users | D;E | Prot 1 (decision support for prescribers of a starting dose; this study is silent mode), Prot 5 |
| 3c | Known health inequalities between groups | D;E | Prot 1 and Paper: no group-specific inequality is known for these drugs; preterm and critically ill children are the groups at risk of mis-scaling, analysed as subgroups (SAP 7e) |
| 4 | Objectives, development and/or validation | D;E | Prot 2; SAP 1 |
| 5a | Data sources, rationale, representativeness | D;E | Prot 3, 4, 9 (routine TDM records, prospective cohort); Paper discusses representativeness (SAP 12) |
| 5b | Dates of accrual and follow-up | D;E | Prot 16; Paper. Records hold no dates (Prot 10), so accrual dates come from the study log, not from the data |
| 6a | Setting, number and location of centres | D;E | Prot 4 (one centre, AIIMS **[OPEN: campus]**) |
| 6b | Eligibility criteria | D;E | Prot 5; SAP 4 |
| 6c | Treatments received and how handled | D;E | Prot 9; SAP 2 (every dose actually given enters the prediction; co-medications enter the interaction model) |
| 7 | Data pre-processing and quality checking, across groups | D;E | Prot 9, 14; SAP 4, 5; CRF cross-checks; `validate_record` applies the same rules to every child |
| 8a | Outcome definition, time horizon, assessment, consistency across groups | D;E | Prot 7, 8; SAP 3, 5, 6 (the measured level at its sample time, same laboratory for all) |
| 8b | Qualifications of outcome assessors if subjective | D;E | Not subjective (laboratory assay); assay method and LLOQ recorded (CRF `assay`) |
| 8c | Blinding of outcome assessment | D;E | Prot 3, 6 (levels measured in routine care before and independent of the index test, which is never shown to anyone treating the child) |
| 9a | Choice of predictors and any pre-selection | D | Not applicable to evaluation; the model's inputs are fixed by the engine (Prot 6; SAP 2) |
| 9b | Definition and measurement of predictors, blinding | D;E | CRF (every field, unit, range and source); Prot 9 timing rules; predictors abstracted from records that predate the index-test run |
| 9c | Qualifications of predictor assessors if subjective | D;E | No subjective predictor; data collectors and training **[OPEN]** (Prot 9) |
| 10 | Sample size | D;E | Prot 11; SAP 8 (precision-based, about 200 in the primary set) |
| 11 | Missing data | D;E | SAP 5 (no imputation; assumed term reported; missing height/creatinine handled by the engine's defaults and left unclassified); Report "Participant characteristics" counts missing values |
| 12a | How the data were used (partitioning) | D;E | SAP 4: all data are evaluation data; no partition, no fitting |
| 12b | Handling of predictors (transformation, scaling) | D;E | SAP 2 (allometry, maturation, kidney function as in the engine; no rescaling by the study) |
| 12c | Model type, building steps, tuning, internal validation | D | Not applicable: no model building. The engine and its version are frozen (SAP 2) |
| 12d | Heterogeneity across clusters | D;E | One centre. Heterogeneity across drugs and subgroups is reported (SAP 6, 7e); child-clustered CIs (SAP 6) |
| 12e | Performance measures and plots, rationale | D;E | SAP 6 (fold error, AFE, AAFE, share within 0.67–1.5× and 0.8–1.25×); figures: predicted vs observed, fold error by age group (SAP 9) |
| 12f | Model updating | D;E | No updating in the primary analysis. Secondary (a) reports Bayesian refinement with each child's earlier levels (SAP 7a), which is the tool's intended per-patient update, not a recalibration |
| 12g | How predictions were calculated | E | SAP 2 (`prospective.model.a_priori`, engine commit in `backend/prospective/sap_freeze.json`) |
| 13 | Class imbalance methods | D;E | Not applicable (continuous outcome) |
| 14 | Fairness approaches | D;E | Pre-specified subgroups by age group, sex, kidney function, obesity and critical illness (Prot 2e; SAP 7e); Paper reports any difference |
| 15 | Model output and any thresholds | D;E | SAP 2 (predicted concentration in mg/L); the bands are reporting bands, not decision thresholds (SAP 6) |
| 16 | Differences between development and evaluation data | D;E | Paper: the maturation curves were built from published populations (Rhodin 2009 GFR and others; `docs/maturation_curves_2026-11.md`); adult PK from labels and PMID 8361865 (SAP 2). Prot 1 and SAP 12 note the difference from Indian children in routine care |
| 17 | Ethics approval and consent or waiver | D;E | Prot 12; `consent_assent.md`; IEC number **[OPEN]** |
| 18a | Funding and funder role | D;E | Prot (none) |
| 18b | Conflicts of interest | D;E | Prot (none) |
| 18c | Protocol availability | D;E | This folder, in the public repository; CTRI record |
| 18d | Registration | D;E | CTRI **[OPEN: number]**; `ctri_registration_draft.md` |
| 18e | Data sharing | D;E | Prot 10 **[OPEN: IEC decision]** |
| 18f | Code sharing | D;E | `backend/prospective/` in the public repository, at the commit in `sap_freeze.json` |
| 19 | Patient and public involvement | D;E | **[OPEN: state none, or describe (for example parent review of the information sheet)]** |
| 20a | Participant flow, with and without the outcome | D;E | Report "Patient flow" (records, failures, exclusions by reason, eligible, abstained, predicted, primary set, and what happened to every level) |
| 20b | Participant characteristics, missing data, differences across groups | D;E | Report "Participant characteristics" (overall and by drug, with missing data) |
| 20c | Comparison with the development data | E | Paper: compare age, weight and kidney function with the populations behind the maturation curves (Item 16) |
| 21 | Numbers of participants and events in each analysis | D;E | Report: n in every table (primary, sensitivity, by drug, subgroups, grade cap, secondary) |
| 22 | Full model specification and access | D;E | Engine source (`backend/engine/`), frozen inputs `backend/prospective/index_test.json`, SAP 2; open source |
| 23a | Performance with CIs, including subgroups; plots | D;E | Report "Primary endpoint", "Sensitivity", "(e) Subgroups", "(f) grade cap", figures |
| 23b | Heterogeneity across clusters | D;E | One centre; by drug in every table |
| 24 | Results of model updating | D;E | Report "(a) Bayesian refinement" (paired AAFE ratio) |
| 25 | Overall interpretation, including fairness | D;E | Paper |
| 26 | Limitations | D;E | SAP 12; Paper |
| 27a | Handling poor or unavailable input data in use | D;E | Paper, from SAP 2 and 4 (the engine abstains rather than guess; abstention rate and reasons in the Report) |
| 27b | User interaction and expertise needed | D;E | Paper (decision support for clinicians and pharmacists; TDM confirms every dose) |
| 27c | Next steps for research | D;E | Paper (for example a multicentre or impact study if accuracy is adequate) |

## STROBE (cohort studies)

von Elm E et al. The Strengthening the Reporting of Observational Studies in Epidemiology
(STROBE) statement. Lancet 2007;370:1453-7 (PMID 18064739).

| Item | Topic | Where |
|---|---|---|
| 1 | Title and abstract: design named | Prot title; CTRI; Paper |
| 2 | Background and rationale | Prot 1 |
| 3 | Objectives | Prot 2; SAP 1 |
| 4 | Study design | Prot 3 |
| 5 | Setting, locations, dates | Prot 4, 16 |
| 6 | Participants: eligibility, sources, follow-up | Prot 5; follow-up is the drug course |
| 7 | Variables: outcomes, exposures, predictors, confounders | CRF; SAP 2, 3, 5 |
| 8 | Data sources and measurement | Prot 9; CRF; SAP 3 |
| 9 | Bias | Prot 3 (silent mode), 9 (timing rules set in advance); SAP 5 (primary set uses exact times only), 12 |
| 10 | Study size | SAP 8 |
| 11 | Quantitative variables | SAP 5, 6, 7 (age groups, kidney and obesity cut-offs pre-specified) |
| 12a | Statistical methods | SAP 6, 7 |
| 12b | Subgroups and interactions | SAP 7e, 7f |
| 12c | Missing data | SAP 5 |
| 12d | Loss to follow-up | Not applicable (records of a completed course) |
| 12e | Sensitivity analyses | SAP 5 (all levels, including estimated times) |
| 13 | Participants: numbers at each stage, reasons, flow diagram | Report "Patient flow" |
| 14 | Descriptive data and missing data | Report "Participant characteristics" |
| 15 | Outcome data | Report (levels, below-LLOQ levels) |
| 16 | Main results with precision | Report "Primary endpoint" |
| 17 | Other analyses | Report (sensitivity, subgroups, grade cap, secondary a–d) |
| 18 | Key results | Paper |
| 19 | Limitations | SAP 12; Paper |
| 20 | Interpretation | Paper |
| 21 | Generalisability | Paper |
| 22 | Funding | Prot (none) |
