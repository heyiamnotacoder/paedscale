# bioRxiv submission notes

Built {{date}} from commit {{commit}}. Upload `PaedScale_preprint.pdf`; it holds the full article with the figures in place and the supporting information at the end. Before posting, make the same edits as for the journal (see the submission checklist): the placeholders on the title page, the Author contributions, and the two sentences that say the authors must still verify the dataset. Make them in `paper/manuscript.md` and rebuild with `python3 -m paper.package`; the posted version is public and permanent.

## Form fields

- **Server and category:** bioRxiv, Pharmacology and Toxicology. The study used only published labels and abstracts, so it is not clinical research for medRxiv.
- **Article type:** New Results.
- **Title:** {{title}}
- **Authors:** Dhruvik Pandya, Surjit Singh, Shoban Babu Varthia, Pradeep Trivedi, Mohammed Aqib Shamin, Ayushman Sadhu. Every author must agree to the posting; bioRxiv emails each one.
- **Affiliation:** [department to confirm], All India Institute of Medical Sciences, [campus to confirm], India.
- **Corresponding author:** Dhruvik Pandya [to confirm], email [to be added].
- **Competing interests:** The authors declare no competing interests.
- **Funding:** This research received no specific funding.
- **Licence:** the authors choose. CC BY 4.0 is the usual choice for an article going to a journal that allows preprints, which the BJCP does.
- **Journal:** say that the manuscript has been submitted to the *British Journal of Clinical Pharmacology* if the form asks.
- **Data and code:** https://github.com/heyiamnotacoder/paedscale

## Abstract (plain text for the form)

{{abstract_plain}}

## After posting

Add the preprint DOI to the cover letter and to the BJCP submission form. Once the article is accepted, link the preprint to the published version on bioRxiv.
