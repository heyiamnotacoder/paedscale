# Prospective silent-mode validation at AIIMS

Study documents for testing PaedScale against routine drug levels (vancomycin, gentamicin,
amikacin) in children at AIIMS, issue #19. Version 1.0 drafts; nothing here has been approved
yet, and no patient data have been collected.

| File | What it is |
|---|---|
| [`ethics_checklist.md`](ethics_checklist.md) | **Start here.** What the principal investigator must do before the first enrolment |
| [`protocol.md`](protocol.md) | Study protocol for the Institute Ethics Committee |
| [`sap.md`](sap.md) | Statistical analysis plan; its hash is frozen in `backend/prospective/sap_freeze.json` |
| [`data_dictionary.md`](data_dictionary.md) | Case report form: every field, unit and check (generated from the code) |
| [`consent_assent.md`](consent_assent.md) | Waiver request, parent information sheet, consent and assent forms |
| [`ctri_registration_draft.md`](ctri_registration_draft.md) | Draft entries for the Clinical Trials Registry – India |
| [`reporting_checklist.md`](reporting_checklist.md) | TRIPOD+AI and STROBE, item by item |

The analysis code is `backend/prospective/` (harness only; no product module imports it). From
`backend/`:

```bash
python -m prospective.run --synthetic          # the whole pipeline on a synthetic cohort
python -m prospective.schema                   # regenerate data_dictionary.md
```

Real records go only in `backend/prospective/data/` on an AIIMS computer, which git ignores.
They are never committed and never sent to any external or AI service.
