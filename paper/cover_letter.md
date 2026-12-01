{{date}}

The Editor-in-Chief\
British Journal of Clinical Pharmacology\
British Pharmacological Society

Dear Editor,

We submit our manuscript, "{{title}}", for consideration as an Original Article in the *British Journal of Clinical Pharmacology*.

When a label gives no paediatric dose, prescribers often scale the adult dose by weight, body surface area or allometry. None of these accounts for the maturation of the kidney and the drug-metabolising enzymes in early life. Published maturation curves describe that process, but whether they improve scaled predictions across many drugs has rarely been tested against independent data with a protocol fixed in advance.

We ran two pre-registered evaluations of PaedScale, an open-source engine that multiplies allometric size scaling by published maturation curves. Both protocols were committed before any prediction was made. In the first, five scaling methods predicted the paediatric intravenous doses in US labels for {{n_drugs}} drugs. In the second, four methods predicted total clearance in {{ext_n_obs}} groups of children reported in published studies of {{ext_n_drugs}} drugs.

Adding maturation reduced the typical prediction error of allometry. Against published clearance in children under 2 years, the confirmatory endpoint, the ratio of typical fold errors was {{ext_he1_ratio}}. Against labels it was {{H1_ratio}} in newborns. We also report the results that do not favour the method. Weight-linear scaling had a lower point estimate of error against neonatal labels and similar error against published clearance, the benefit across all ages against labels was not significant ({{H3_ratio}}), and a pre-registered extension that could score only {{xt_xe2_drugs}} new drugs was inconclusive. The parameter-uncertainty interval contained only {{ext_coverage}} of observed clearances, and the paper says it is not a prediction interval.

We believe the work suits the journal's readers in clinical pharmacology and paediatric prescribing, for two reasons. It tests a widely used model-informed dosing approach against two reference standards, and it shows how such a test can be pre-registered and reproduced. The protocols, all amendments, the frozen datasets, the analysis code and the manuscript build are public at https://github.com/heyiamnotacoder/paedscale under an MIT licence. Every result in the manuscript is filled in by the build from the committed analysis outputs.

An AI assistant (Claude, Anthropic) was used to write software, run the screening and extraction passes, draft adjudication records and draft the manuscript. This is described in detail in the Methods. The authors directed the work and take responsibility for all content.

The manuscript has {{word_count}} words in the main text, {{n_tables}} tables and {{n_figures}} figures, with supporting information in a separate file. It is not under consideration elsewhere, and all authors have approved the submission. The study used only published labels and abstracts, involved no patients, and has no Principal Investigator. There was no specific funding, and the authors declare no competing interests. [Preprint: a version will be posted on bioRxiv; DOI to be added, or delete this sentence.]

Yours sincerely,

Dhruvik Pandya, on behalf of all authors\
Junior Resident, [department to confirm], All India Institute of Medical Sciences, [campus to confirm], India\
Email: [to be added] · ORCID: [to be added]
