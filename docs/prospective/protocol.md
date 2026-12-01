# Study protocol: prospective silent-mode validation of PaedScale in children receiving vancomycin, gentamicin or amikacin at AIIMS

**Version 1.0 (draft for the Institute Ethics Committee), 2026-12-01.**
Items marked **[OPEN: …]** need the principal investigator (listed together in
`ethics_checklist.md`). The statistical analysis plan (`sap.md`) is part of this protocol.

| | |
|---|---|
| Short title | PaedScale AIIMS silent-mode validation |
| Design | Prospective, observational, single-centre cohort; the index test runs in silent mode |
| Site | All India Institute of Medical Sciences **[OPEN: campus]**, Department of **[OPEN: department]** (paediatric wards, PICU, NICU) |
| Principal investigator | **[OPEN: name, designation]** |
| Co-investigators | **[OPEN: roles to match the manuscript author list: Dr Dhruvik Pandya, Dr Surjit Singh, Dr Shoban Babu Varthia, Dr Pradeep Trivedi, Dr Mohammed Aqib Shamin, Dr Ayushman Sadhu]** |
| Funding | None |
| Competing interests | None |
| Registration | Clinical Trials Registry – India (CTRI), before the first enrolment **[OPEN: CTRI number]** (draft: `ctri_registration_draft.md`) |
| Duration | About 12 months of enrolment, or until about 245 children are enrolled |

## 1. Background

Most drugs used in sick children were never studied in them, so children's doses are often
scaled from adult doses. Scaling by weight alone over-doses the youngest children, because
the kidneys and liver that clear drugs are still maturing in early life. PaedScale is a
decision-support tool that predicts a child's drug clearance from adult pharmacokinetics using
allometric size scaling and published organ-maturation curves (Anderson and Holford), and
from that a starting dose with a cited rationale. It is decision support, not prescribing.

PaedScale's evidence so far is retrospective: a pre-registered benchmark against FDA label
doses and a pre-registered external validation against published paediatric clearance. Neither
measures it against drug levels in the children it would serve. Vancomycin, gentamicin and
amikacin are cleared mainly by the kidneys, are given IV, have narrow therapeutic windows, and
are measured routinely (therapeutic drug monitoring, TDM). Their routine levels are therefore a
direct, no-extra-sample test of whether PaedScale's predicted clearance and volume are right.

## 2. Objectives

**Primary.** To estimate the accuracy of PaedScale's a priori prediction of the first routine
drug level in children receiving IV vancomycin, gentamicin or amikacin.

**Secondary.** (a) To estimate whether Bayesian refinement from earlier levels improves
prediction of the next level. (b) To compare, by simulation with each child's fitted
pharmacokinetics, how often PaedScale's regimen and the prescribed regimen would reach the
cited exposure target. (c) To compare PaedScale's starting dose with the prescribed dose.
(d) To measure how often PaedScale declines to give a prediction, and why. (e) To describe
performance in neonates and preterm infants, children with obesity, critical illness and kidney
impairment, and by sex. (f) To test whether PaedScale's own caution flags mark larger errors.

## 3. Design

Prospective observational cohort with the index test in **silent mode**: PaedScale runs on
de-identified routine data after the fact, and **its output is never shown to the treating team
and cannot change any child's care.** All dosing, sampling and treatment decisions are routine
and made by the treating team as usual. No extra blood samples, visits or procedures.

## 4. Setting

Paediatric wards, PICU and NICU of AIIMS **[OPEN: campus]**. Routine TDM for these drugs by the
AIIMS laboratory **[OPEN: assay method and limit of quantification per drug; which laboratory]**.

## 5. Participants

**Inclusion**
- Age from birth to below 18 years at the first dose.
- Receiving IV vancomycin, gentamicin or amikacin in a paediatric ward, PICU or NICU.
- At least one routine level of that drug measured during the course.

**Exclusion**
- Dialysis or continuous renal replacement therapy (CRRT) at any time during the course.
- Dose amounts or administration times, or sample times, missing or unreliable for every level
  (a level with an estimated time is kept for the sensitivity analysis only; see SAP section 5).
- Every level below the laboratory's limit of quantification.
- Parents or guardians decline (if consent is taken), or a child aged 7 or more declines assent.

Children on ECMO or receiving therapeutic hypothermia are **included** and reported as a
subgroup. A child may contribute one course per drug; each course is a separate record **[OPEN:
the IEC may prefer the first course only]**.

**Identification.** The study team screens the TDM requests of the participating units each
working day **[OPEN: from which laboratory or HIS list]** and identifies eligible children.

## 6. Index test

PaedScale's deterministic engine (the web-calculator path; no AI agent, no network), at a
fixed repository version recorded when the analysis plan is frozen, with the frozen adult
pharmacokinetics in SAP section 2. Inputs are de-identified covariates (weight, age, gestational
and postnatal age, height, sex, serum creatinine, ECMO, hypothermia, co-medications) and the
doses actually given. Output: predicted clearance and volume, and from them the predicted
concentration at each sample time. It runs on an AIIMS computer after the data are entered; the
treating team never sees it.

## 7. Reference standard

The level measured in routine care by the AIIMS laboratory.

## 8. Outcomes

**Primary**: fold error (predicted / observed) of the first eligible level per child; share of
children within 0.67–1.5× (with AFE, AAFE and within 0.8–1.25×), pooled and by drug, with
child-clustered bootstrap 95% CIs.

**Secondary**: as in section 2, defined fully in SAP section 7.

## 9. Data collection

The study team reads routine records only. For each child and course they complete the case
report form (`data_dictionary.md`): age at the first dose, postnatal age in days and gestational
age (under 2 years), sex, weight, height, serum creatinine (method), measured creatinine
clearance if done, ECMO, therapeutic hypothermia and the hour either changed, dialysis/CRRT,
co-medications (coded list), every dose of the study drug (amount given, start time in hours from
the first dose, infusion duration, whether the time was recorded to the minute), every level
(time, value, below limit, whether the time is exact) and the assay. **No names, hospital
numbers, dates, phone numbers or addresses are recorded on the form** (section 10).

**Timing rules** (set before data collection; SAP section 5): times come from the drug chart or
infusion-pump record and the laboratory's collection time; a time not recorded to the minute is
marked estimated; a level drawn during an infusion, before the first dose, or after ECMO or
cooling changed is kept but outside the primary set.

**[OPEN: who abstracts data, from which system (HIS/EMR, drug chart, pump, laboratory system),
and the training and double-entry check for a sample of records]**

## 10. Data protection and confidentiality

The study complies with India's Digital Personal Data Protection Act, 2023 and the ICMR National
Ethical Guidelines for Biomedical and Health Research Involving Human Participants (2017).

- **De-identification at source.** Each child gets a study ID (PS-0001 onwards). The key linking
  study IDs to hospital numbers is kept by the principal investigator at AIIMS, on paper or an
  encrypted file, separate from the study data, and is destroyed **[OPEN: when, e.g. 3 years
  after publication]**.
- **Records contain no identifiers.** Ages are numbers and times are hours from the first dose,
  so no date is ever recorded. Every record passes the study's de-identification check
  (`backend/prospective/deid.py`: names, hospital numbers, dates, phone numbers, email, postal
  addresses, Aadhaar/ABHA numbers) before analysis; a failing record goes back to the data
  collector.
- **Data stay at AIIMS.** The analysis runs on an AIIMS computer. Real records and results
  derived from them are never committed to the code repository (git ignores the data folder and
  a test fails if a record is committed) and are **never sent to any external service, including
  AI or large-language-model services.** The code that analyses them has no network access by
  design (a test enforces it).
- Only aggregate results are published. **[OPEN: whether de-identified data can be shared on
  request after publication, under a data-use agreement, as the IEC permits]**

## 11. Statistical analysis and sample size

See `sap.md`. In brief: point estimates with child-clustered bootstrap 95% CIs; no hypothesis
tests; about 200 children in the primary set give a 95% CI half-width near ±7% for the primary
proportion; about 245 children are enrolled. **[OPEN: expected monthly number of eligible
children per drug, to confirm that 12 months is enough]**

## 12. Ethics

**Risk.** Minimal. The study observes routine care, takes no extra samples and its output is
never shown to the treating team, so it cannot change care. The only risk is to
confidentiality, addressed in section 10.

**Benefit.** None directly to participants. The study tests whether a dosing tool predicts
children's drug levels well enough to be studied further.

**Consent.** Research with children is governed by ICMR 2017 (section on research involving
children): parental or guardian consent, with the child's assent from 7 years of age. Two
options for the IEC, which decides:

1. **Waiver of consent** (requested): the study uses routine data only, is minimal risk, does
   not affect care, and seeking consent from the parents of critically ill neonates and children
   at the time of TDM would be impracticable and would bias the cohort towards less sick
   children; the waiver request text is in `consent_assent.md`.
2. **Parental consent and child assent**: the information sheet, consent and assent forms are in
   `consent_assent.md` (English; Hindi **[OPEN: translation and back-translation]**).

Parents may withdraw their child's data at any time before the analysis begins.

**Approvals before the first enrolment**: AIIMS Institute Ethics Committee approval; CTRI
registration; permission from the hospital for data access **[OPEN]**. No regulatory (CDSCO)
approval is expected: no drug is studied, and the software is evaluated in silent mode without
influencing any patient's care, so this is a non-interventional study and not a clinical
investigation of a device **[OPEN: confirm with the IEC]**.

## 13. Safety

No intervention, so no adverse events are attributed to the study. If a study team member sees
a dosing error or a dangerous level while abstracting data, they inform the treating team at
once through the usual clinical channels; that is a clinical duty, not a study procedure, and
PaedScale's output is not used for it.

## 14. Quality control

Validation of every record at entry (`validate_record`); double data entry of
**[OPEN: e.g. 10%]** of records by a second person; the analysis code is tested on synthetic
data in continuous integration before any real record exists, and frozen with the SAP.

## 15. Reporting and dissemination

TRIPOD+AI and STROBE (`reporting_checklist.md`). Results will be submitted to a peer-reviewed
journal whatever they show, and summarised on CTRI. Authorship follows ICMJE criteria.

## 16. Timeline

| Step | When |
|---|---|
| IEC submission | **[OPEN]** |
| CTRI registration and SAP freeze | after IEC approval, before the first enrolment |
| Enrolment | about 12 months |
| Analysis and report | about 3 months after the last enrolment |

## 17. References

- Anderson BJ, Holford NHG. Mechanism-based concepts of size and maturity in pharmacokinetics.
  Annu Rev Pharmacol Toxicol 2008;48:303-32. PMID 17914927.
- Collins GS et al. TRIPOD+AI statement. BMJ 2024;385:e078378. PMID 38626948.
- von Elm E et al. The STROBE statement. Lancet 2007;370:1453-7. PMID 18064739.
- Indian Council of Medical Research. National Ethical Guidelines for Biomedical and Health
  Research Involving Human Participants. New Delhi: ICMR; 2017.
- The Digital Personal Data Protection Act, 2023 (Act No. 22 of 2023), Government of India.
- Sources of every pharmacokinetic value: SAP section 2, `docs/bayesian_tdm_2026-12.md`,
  `docs/critical_illness_2026-11.md`, `docs/maturation_curves_2026-11.md`.

## 18. Versions

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First draft. |
