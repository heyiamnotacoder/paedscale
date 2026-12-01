# What the principal investigator needs to do

PaedScale AIIMS silent-mode validation, version 1.0 (draft), 2026-12-01.

Everything marked **[OPEN]** in the study documents, in the order it is needed. Nothing here
can be done from the code repository: each item needs a person at AIIMS. **No patient record
may be collected until every item in sections 1 to 4 is done.**

## 1. Study team and site details

- [ ] AIIMS campus and department (protocol title table and sections 4, 5; CTRI sites).
- [ ] Principal investigator: name, designation, phone, official email (protocol; CTRI;
      information sheet).
- [ ] Roles of the co-investigators (Dr Dhruvik Pandya, Dr Surjit Singh, Dr Shoban Babu
      Varthia, Dr Pradeep Trivedi, Dr Mohammed Aqib Shamin, Dr Ayushman Sadhu) and the
      corresponding author.
- [ ] CTRI scientific and public contact persons.

## 2. Feasibility and data source

- [ ] Expected eligible children per month for each drug (vancomycin, gentamicin, amikacin),
      from ward and laboratory volume, to confirm that about 245 can be enrolled in 12 months
      (SAP section 8). If not, extend the duration or relax the precision target **before**
      the first enrolment.
- [ ] The laboratory: assay method and limit of quantification for each drug (fills the CRF
      `assay` block).
- [ ] How eligible children are found each day (laboratory TDM request list or HIS report).
- [ ] Which system each CRF field is read from (HIS/EMR, drug chart, infusion-pump record,
      laboratory system), and whether timed-urine creatinine clearance is measured on these wards.
- [ ] Who abstracts data, their training, and the share of records entered twice by a second
      person (protocol section 14; for example 10%).
- [ ] Permission from the hospital for access to the records (protocol section 12), and a
      data-use agreement if the hospital or the IEC requires one (who may access the records,
      where the analysis runs, retention and destruction).
- [ ] Whether CDSCO considers this silent-mode software evaluation non-interventional (protocol
      section 12; confirm with the IEC).

## 3. Ethics

- [ ] Submit to the AIIMS Institute Ethics Committee: `protocol.md`, `sap.md`,
      `consent_assent.md`, `data_dictionary.md` (CRF), and the IEC's own application form.
- [ ] Consent route: the protocol requests a **waiver** (consent_assent.md, part A); parts B–D
      are ready if the IEC requires parental consent and child assent. Record the decision, and
      whether an opt-out notice is required.
- [ ] If consent is required: Hindi (or local-language) translation and independent
      back-translation of parts B–D, certified by the translator.
- [ ] Re-consent of a child who turns 18 during a course (consent_assent.md notes; confirm with
      the IEC).
- [ ] Whether a child may contribute one course per drug, or the first course only (protocol
      section 5).
- [ ] IEC approval number and date (protocol, information sheet, CTRI).

## 4. Registration and freezing the analysis plan

- [ ] Register on CTRI after IEC approval, using `ctri_registration_draft.md`; enter the CTRI
      number in the protocol and information sheet. Choose the ICD-10 codes.
- [ ] Data protection: when the key linking study IDs to patients is destroyed (for example 3
      years after publication), and whether de-identified data may be shared after
      publication (IPD statement on CTRI).
- [ ] Patient and public involvement: state none, or describe it (TRIPOD+AI item 19).
- [ ] **Freeze the SAP**: the PI reads and signs off `sap.md`. Then (in the repository) set
      its version to frozen, add a dated entry to `backend/prospective/sap_freeze.json` with its
      SHA-256 and the code commit, and make sure that entry is dated **before** the first
      enrolment. The test `tests/test_prospective_sap_freeze.py` fails if the SAP is edited
      afterwards without a new entry.

## 5. During the study

- [ ] Each record goes into `backend/prospective/data/` on an AIIMS computer only (git ignores
      the folder). It must pass `validate_record` (schema and de-identification); a failing
      record goes back to the data collector.
- [ ] Never paste or upload a record, or any result made from real records, into any external
      or AI service.
- [ ] Any dosing error or dangerous level seen while abstracting is reported to the treating
      team at once through the usual clinical channels (protocol section 13).
- [ ] When enrolment ends, run `python -m prospective.run --data prospective/data` on the AIIMS
      computer and keep the output there.
