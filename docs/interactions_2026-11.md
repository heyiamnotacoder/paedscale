# Drug-interaction values added 2026-11-30 (issue #15)

`backend/engine/interactions.py` (PERPETRATORS) holds the only interaction values PaedScale
uses. Each number was read in the place named, not filled from memory. Model (Ohno et al.):

- inhibitor: pathway clearance × (1 − IR) (Ohno 2007, PMID 17655375)
- inducer: pathway clearance × (1 + IC) (Ohno 2008, PMID 18783297)
- AUC ratio = CL without / CL with, for the whole drug, using the child's matured pathway
  clearances (so the interaction shrinks where the pathway is still immature; Salem 2013,
  PMID 23720017).

| enzyme | kind | perpetrators and values | source | where the numbers were read |
|---|---|---|---|---|
| CYP3A4 | IR | ritonavir 0.99, ketoconazole 0.98, voriconazole 0.98, itraconazole 0.95, clarithromycin 0.94, telithromycin 0.91, saquinavir 0.88, posaconazole 0.86, nefazodone 0.85, erythromycin 0.81, diltiazem 0.80, cyclosporin 0.78, fluconazole 0.75, verapamil 0.71, cimetidine 0.44, ranitidine 0.37, fluvoxamine 0.30, azithromycin 0.11 | Loue & Tod, AAPS J 2014;16(6):1309, PMID 25274605 | Table V (final estimates), PMC4389753, with the daily dose column |
| CYP2C19 | IR | fluvoxamine 0.98, fluconazole 0.78, voriconazole 0.64, moclobemide 0.61, ticlopidine 0.51, fluoxetine 0.44, omeprazole 0.43, clopidogrel 0.28, pantoprazole 0.26 | Goutelle et al., AAPS J 2013;15(2):415-26, PMID 23319287 | Table VII, PMC3675754 |
| CYP3A4 | IC | rifampicin 7.7, phenytoin 4.7, carbamazepine 3.0 | Ohno et al., Clin Pharmacokinet 2008;47(10):669-80, PMID 18783297 | PubMed abstract (doses not stated there) |

Thresholds and time course:

- Strong interaction: AUC ratio ≥ 5 (strong inhibitor) or ≤ 0.2 (strong inducer, ≥ 80%
  decrease): FDA potency categories on "FDA's Examples of Drugs that Interact with CYP Enzymes
  and Transporter Systems" (fda.gov, read 2026-11-30; no PMID or DOI exists).
- Inducer time course: full induction about 1 week after starting rifampicin and dissipation
  in roughly 2 weeks after stopping (Niemi et al., Clin Pharmacokinet 2003;42:819-50, PMID
  12882588, abstract).

## Decisions

- **Loue & Tod 2014 rather than Ohno 2007 for the IRs.** It refits Ohno's framework with the
  original data plus 59 AUC ratios, and its table is open in PMC. Ohno 2007's own table is
  paywalled and was not read.
- **Grapefruit juice left out**: a food, with an IR that depends on the strength (0.51 regular,
  0.93 double).
- **No CYP2D6, CYP2C9 or UGT values yet.** Tod 2011 (CYP2D6, PMID 21740075) and Castellan 2013
  (CYP2C9, PMID 23344982) print their IRs only in the paywalled full text, which was not read.
  Phenobarbital, efavirenz and other inducers have no exact IC in the Ohno 2008 abstract
  ("approximately 1 or less"), so they are reported as "not assessed".
- **CYP2C19 has no maturation curve.** Its IRs are kept so that the report can say that a
  CYP2C19 interaction exists and was not assessed, instead of staying silent.
- **Refusals.** An inhibitor plus an inducer on one pathway, or two inducers on one pathway,
  is not combined (no cited rule): the pathway is left unadjusted with an alert. Two inhibitors
  multiply, (1 − IR1)(1 − IR2), as the spec states.
- **Grade cap on a refusal too.** A refused (mixed or multiple-inducer) pathway leaves the dose
  unadjusted for a known interaction, so it also caps the grade at B, beside its alert.
- **Inducer doses.** The Ohno 2008 abstract does not state the inducer doses, and the table
  says so instead of guessing.
- **Inducer time course.** Only rifampicin's is cited (Niemi 2003); the flag says other
  inducers' time course is not cited.
- **Adult values in a child.** Every applied value was measured in adults with an oral victim
  drug (gut and liver lumped), so every adjusted result is flagged and the grade is capped at B.
- **Uncertainty.** The band samples maturation TM50/Hill only; applied IR/IC values are listed
  under `parameters_without_uncertainty`.
