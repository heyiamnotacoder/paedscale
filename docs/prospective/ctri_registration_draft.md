# CTRI registration draft

Clinical Trials Registry – India (ctri.nic.in), draft for the principal investigator to enter
after IEC approval and **before the first enrolment**. Field names follow the CTRI registration
form as closely as possible; check them against the live form when registering.
**[OPEN: …]** items need the principal investigator.

| CTRI field | Draft entry |
|---|---|
| Type of trial | Observational |
| Type of study | Cohort, prospective |
| Public title | Checking how well a computer dosing tool predicts antibiotic blood levels in children |
| Scientific title | Prospective silent-mode validation of PaedScale, an allometry and organ-maturation dosing model, against routine therapeutic drug monitoring of vancomycin, gentamicin and amikacin in children at AIIMS |
| Secondary IDs | Protocol version 1.0; IEC reference **[OPEN]** |
| Principal investigator | **[OPEN: name, designation, department, AIIMS campus, phone, email]** |
| Contact person (scientific query) | **[OPEN]** |
| Contact person (public query) | **[OPEN]** |
| Source of monetary or material support | None |
| Primary sponsor | AIIMS **[OPEN: campus]** (investigator-initiated) |
| Secondary sponsor | None |
| Countries of recruitment | India |
| Sites of study | AIIMS **[OPEN: campus]**: paediatric wards, PICU, NICU, Department of **[OPEN]** |
| Ethics committee | AIIMS Institute Ethics Committee, approval **[OPEN: number, date]** |
| Regulatory clearance (DCGI/CDSCO) | Not applicable: no drug is studied; the software is evaluated in silent mode, without influencing care (non-interventional) **[OPEN: confirm with the IEC]** |
| Health condition / problem studied | Children receiving IV vancomycin, gentamicin or amikacin with routine therapeutic drug monitoring (ICD-10 **[OPEN: e.g. A41 sepsis, P36 neonatal sepsis, as the PI prefers]**) |
| Intervention / exposure | None in care. Index test: PaedScale deterministic engine predicting each routine drug level from de-identified covariates and the doses given (silent mode, output not shown to clinicians) |
| Comparator | Measured routine drug levels (reference standard) |
| Inclusion criteria | Age 0 to < 18 years; IV vancomycin, gentamicin or amikacin in a paediatric ward, PICU or NICU; at least one routine level |
| Exclusion criteria | Dialysis or CRRT during the course; dose or sample times missing or unreliable for every level; every level below the limit of quantification; consent or assent declined (if consent is required) |
| Method of generating random sequence | Not applicable |
| Method of concealment | Not applicable |
| Blinding / masking | Treating team blinded to the index test (silent mode); data abstraction precedes running the index test |
| Primary outcome | Fold error (predicted / observed) of the first eligible routine level per child; share within 0.67–1.5×, AFE and AAFE, pooled and by drug, with child-clustered bootstrap 95% CIs. Timepoint: the first eligible level of the course |
| Secondary outcomes | (a) Next-level prediction error after Bayesian refinement vs a priori; (b) simulated target attainment under PaedScale vs prescribed regimens; (c) PaedScale starting dose / prescribed dose; (d) abstention rate and reasons; (e) subgroups: neonates and preterm infants, obesity, critical illness, kidney impairment, sex; (f) error by the engine's grade cap. Timepoint: each course |
| Target sample size | About 245 enrolled, for about 200 in the primary analysis |
| Phase of trial | Not applicable |
| Date of first enrolment (anticipated) | **[OPEN]** |
| Estimated duration | About 12 months of enrolment and 3 months of analysis |
| Recruitment status | Not yet recruiting |
| Publication details | None yet |
| Brief summary | PaedScale predicts a child's drug clearance from adult pharmacokinetics with size scaling and published organ-maturation curves. In this observational study it runs in silent mode on de-identified routine records of children treated with vancomycin, gentamicin or amikacin, and its predicted drug levels are compared with the levels the hospital measured. No extra samples are taken and care is unchanged. The analysis plan is frozen before the first enrolment. |
| IPD sharing statement | **[OPEN: e.g. "De-identified data may be shared after publication on reasonable request, under a data-use agreement, as the IEC permits" or "No"]** |
