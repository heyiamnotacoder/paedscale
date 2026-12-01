# Critical-illness values added 2026-11-30 (issue #17)

`backend/engine/critical_illness.py` (POPULATION_MODELS) and the ARC constants in
`backend/engine/renal.py` hold the only critical-illness values PaedScale uses. Each number was
read in the place named on PubMed or PMC (checked 2026-11-30), not filled from memory.

## What each input does

| input | effect on the dose | grade ceiling |
|---|---|---|
| `therapeutic_hypothermia` with a seeded model and a child in its studied range | the model's typical CL and V **replace** allometry × maturation; the maturation band is skipped and the model's between-subject variability is reported as text | B |
| `therapeutic_hypothermia`, any other case (no model, outside the range, oral, an interaction adjustment) | none; the reason is stated; TDM | C |
| `ecmo` | none (no pediatric ECMO model seeded); a circuit-loss note from the drug's logP and protein binding when known; TDM | C |
| `ecmo` and `therapeutic_hypothermia` together | none; no model covers both | C |
| `measured_crcl_ml_min_1_73m2` ≥ 130, age 1 month to 21 years, height given | renal OF = measured clearance (de-indexed by Mosteller BSA) / Rhodin 2009 expected GFR, which may exceed 1, on the `renal_gfr` pathway only (a GFR marker never raises tubular secretion); TDM REQUIRED | B |

The model can switch none of these on or off. They come from the case only (the form, `/pk`,
`/calculator/dose`); none is in the agent tool schema, and the engine's `population_model`
argument is set only by `assess_critical_illness`. With every input at its default the output
of `/pk`, `/calculator/dose` and the agent is unchanged (tests assert this).

## Seeded population models

| drug | model | where the numbers were read |
|---|---|---|
| gentamicin, cooled HIE neonates | CL (L/h) = 0.111 × (BW/3.3)^0.75 × (1/SCr)^0.566; V (L) = 1.56 × BW/3.3; BSV CL 16.1%, residual 16.2% | Frymoyer et al., Pharmacotherapy 2013;33:718-26, PMID 23553582, Table 2. Population (29 term neonates, 33.5 °C), GA ≥ 36 wk, birthweight IQR 2.97–3.50 kg and SCr median 0.9 (IQR 0.8–1.2) from Methods and Table 1 |
| gentamicin, paper's dose | 4–5 mg/kg every 36 h; troughs > 2 mg/L fell from 38% to 4% after the change to 5 mg/kg q36h | Frymoyer 2013 (above) and Frymoyer et al., J Perinatol 2013;33:778-82, PMID 23702622, abstract |
| morphine, cooled HIE neonates | CL (L/h) = 0.765 × (BW/3.5)^1.23; V1 = V2 = 4.01 L (Vss 8.02 L); BSV CL 48.2%, V1 49.5% | Frymoyer et al., J Clin Pharmacol 2017;57:64-76, PMID 27225747, Table 2. GA 36.0–41.3 wk and birthweight 1.82–5.3 kg from Table 1; "extrapolation outside the GA and birthweight studied is not recommended" (Discussion) |
| morphine, paper's dose | 50 µg/kg load then 5 µg/kg/h (0.12 mg/kg/day) to keep 10–40 ng/mL | Frymoyer 2017 (above), simulations |

Ranges: an **enforced** bound refuses the model (dose unchanged, cap C); a **warn-only** bound
(the gentamicin birthweight IQR, temperature, SCr) adds a flag. Gentamicin's SCr defaults to the
Table 1 median 0.9 mg/dL when none is given, and the result says so.

The engine's dose under a model is checked against the paper's dose (`check_against_paper`);
outside 0.67–1.5× it is flagged DISCORDANT, the project's concordance band. For gentamicin
(target Cmax) the engine's V-ratio dose is about 9 mg/kg per 36 h, so the flag fires; this is
the known aminoglycoside limit of Cmax scaling (CLAUDE.md), shown rather than hidden.

## Thresholds and sanity bounds

- **ARC threshold 130 mL/min/1.73 m².** The adult critical-care definition, used as the fallback
  because no pediatric creatinine-clearance threshold is cited. Avedissian et al., Pediatr Crit
  Care Med 2017;18:e388-94, PMID 28640009, applied the same 130 to vancomycin clearance in
  critically ill children aged 1–21 y. Van der Heggen et al., Pediatr Nephrol 2019;34:1099-1106,
  PMID 30778827, measured 24-h creatinine clearance in critically ill children aged 1 month to
  15 y (ARC median 142). The age window 1 month to 21 years is the union of the two.
- **Bedside eGFR never raises clearance.** Schwartz eGFR ≥ 130 words a warning only; only a
  measured (timed urine) clearance can raise the renal OF. Creatinine is secreted, so a
  creatinine clearance can read above the true GFR; the alert says so.
- **No upper cap** on the ARC factor is cited, so none is applied; the factor steps up at the
  threshold rather than rising smoothly (the alert says so).
- **Disagreement.** If creatinine shows impairment while the measured clearance shows ARC, the
  lower estimate is kept and the result says the two DISAGREE.
- **Input sanity limits (not PK values):** measured clearance > 400 mL/min/1.73 m² is refused as
  an entry error; height-for-weight outside the shared BMI limits (`engine/body_size.py`) is
  refused; postnatal age > 7 days refuses a cooling model (a neonatal cooling course runs over
  the first 72 h of life, Frymoyer 2017).

## ECMO: why no model is seeded

The circuit adds volume and sequesters lipophilic and highly protein-bound drugs. Shekar et
al., Crit Care 2012;16:R194, PMID 23068416 (ex vivo adult circuits: 3% of fentanyl and 13% of
midazolam recovered at 24 h, 90% of vancomycin). Shekar et al., Crit Care 2015;19:437, PMID
26667471 (sheep on ECMO: higher logP went with a larger Vss; higher protein binding with lower
CL and Vss); these are the two sources the code's note cites. Shekar et al., Crit Care
2015;19:164, PMID 25888449 (ex vivo: protein binding and logP together explained circuit loss,
R² 0.88). None gives a cut-off that turns logP or protein binding into a dose change, so
PaedScale reports the values and changes nothing. Raffaeli et al., Front Pediatr 2019;7:360, PMID 31552205, reviews neonatal ECMO
pharmacology and gives no generic adjustment either.

Candidate pediatric ECMO models reviewed and not seeded:

- **Vancomycin, Mulla & Pooboni, Br J Clin Pharmacol 2005;60:265-75, PMID 16120065.** The
  abstract gives CL (L/kg/h) = [2.4 + 0.0018 × age (days)] / Cr (µmol/L) up to 1000 days and
  4.3 / Cr after, with V1 0.45 or 0.36 L/kg by age. Not seeded in this change: one model pooled
  term neonates to adults on 2005-era circuits, and the full-text covariate and range tables were
  not read. It is the first candidate for a follow-up.
- Later pediatric ECMO PK studies found on PubMed gave no usable equation in the abstract and
  were not seeded.

Seeding any model needs the equation and the studied range read in the paper, a test against a
value worked by hand, and a row in the table above.
