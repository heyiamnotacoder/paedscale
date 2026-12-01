# BJCP submission checklist

Built {{date}} from commit {{commit}}. The journal's rules, with their sources, are in `paper/BJCP_REQUIREMENTS.md`; recheck the author guidelines on the day you submit.

## Needs the authors before submission

1. **Affiliation:** the AIIMS campus and department, on the title page and in the cover letter.
2. **Corresponding author:** confirm, and add the postal address and email. The journal also wants an email address for every co-author on the title page.
3. **ORCID:** the submitting author must give an ORCID iD in the submission system; the others are optional.
4. **Author contributions:** fill in the CRediT roles in the Declarations and in the submission system.
5. **Dataset check:** check the frozen clearance dataset against the abstracts. Then change the two sentences that say the authors must still verify it, in "Use of AI tools" ("must verify the final dataset and every statement before submission") and in the Limitations ("must verify the final dataset before publication"), to say that they have.
6. **Approval:** every author must approve the submitted version; the cover letter says they have.
7. **Preprint:** post the bioRxiv version (see `preprint/bioRxiv_submission.md`) before or at submission, and put its DOI in the cover letter; otherwise delete that sentence.
8. **Optional:** archive a release of the repository on Zenodo and add its DOI to the data availability statement, so that the data outlive the GitHub repository. Suggested or opposed reviewers can be added in the submission system.

All of these are edits to `paper/manuscript.md` or `paper/cover_letter.md`; then rebuild with `python3 -m paper.package` from the repository root.

## Files to upload

| File | What it is |
|---|---|
| `Manuscript.docx` | Title page, the two boxes, abstract, main text, declarations, references, then the tables (one per page) and the figure legends, as the guidelines ask. Double spaced with line numbers. `Manuscript.pdf` is a review copy. |
| `Figure_1` to `Figure_{{n_figures}}` | One file per figure: `.pdf` (vector, preferred for line art) and `.tif` (600 dpi, LZW). Upload one format. |
| `Supporting_information.docx` | Tables S1–S{{n_supp_tables_num}} and Figure S1. `.pdf` review copy included. |
| `Cover_letter.docx` | Fill the placeholders first. |
| `Title_page.docx` | The title page on its own, in case the system asks for it separately. It is also page 1 of the manuscript. |

## Journal requirements and where they are met

| Requirement | Limit | This submission |
|---|---|---|
| Title length, no abbreviations | ≤150 characters | {{title_chars}} characters, no abbreviations |
| Abstract, structured Aim / Methods / Results / Conclusion | ≤250 words | {{abstract_words}} words, with 95% CIs |
| "What is already known about this subject" | ≤3 bullets, ≤50 words | {{known_bullets}} bullets, {{known_words}} words |
| "What this study adds" | ≤3 bullets, ≤50 words | {{adds_bullets}} bullets, {{adds_words}} words |
| Main text length | about 4,000 words | {{word_count}} words (Introduction to Discussion) |
| Tables and figures in the main text | preferably ≤8 | {{n_tables}} tables and {{n_figures}} figures; the rest is supporting information |
| Title page: authors, affiliations, Principal Investigator statement, keywords, counts | required | Done, with the placeholders listed above |
| Data availability, conflicts of interest, funding statements | required | In the Declarations |
| Use of AI tools described | required | Methods, "Use of AI tools", and the cover letter |
| Guide to Pharmacology: links at first mention and a list of linked terms | asked at acceptance | Done now: {{n_gtop}} terms linked from GtoPdb {{gtop_version}}; the list is in the Declarations |
| Main text editable, tables at the end, figures as separate files | required | `Manuscript.docx`, `Figure_N` files |
| Figures | line art PDF, or 600 dpi; ≥80 mm or 1800 px wide | Vector PDF, and TIFF at 600 dpi ({{tiff_widths}} px wide) |
| Spread named in table headings | required | Every table names its 95% CI |
| Single-blind review | no anonymising | Not anonymised |

## Known limits of this package

- The Guide to Pharmacology website asked for a login when it was checked automatically, so the link pages were not opened. The IDs come from the Guide's own data download, version {{gtop_version}}.
- Figure S1 labels two drugs with their code names ("acyclovir", "penicillin g") rather than "aciclovir" and "benzylpenicillin". Changing them means regenerating the label-benchmark outputs and adding an after-scoring amendment.
- The figures keep the sizes the analysis code drew them at (about 150–170 mm wide), which suits a two-column page. The journal resizes figures during typesetting.
