---
title: "Adding organ maturation to allometric scaling of adult clearance for children: two pre-registered evaluations against labels and published clearance"
subtitle: "Original Article. Draft for submission to the British Journal of Clinical Pharmacology. Decision-support research, not prescribing guidance."
author: "Dhruvik Pandya¹, Surjit Singh¹, Shoban Babu Varthia¹, Pradeep Trivedi¹, Mohammed Aqib Shamin¹, Ayushman Sadhu¹"
date: "Draft of 30 November 2026"
---

**Affiliation:** ¹ [Department to confirm], All India Institute of Medical Sciences (AIIMS), [campus to confirm], India.

**Author positions:** Dhruvik Pandya, Junior Resident; Surjit Singh, Professor; Shoban Babu Varthia and Pradeep Trivedi, Additional Professors; Mohammed Aqib Shamin, Senior Resident; Ayushman Sadhu, Junior Resident.

**Running head:** Maturation-adjusted scaling of adult clearance for children

**Corresponding author:** Dhruvik Pandya [to confirm], [department to confirm], All India Institute of Medical Sciences, [campus and postal address to confirm], India. Email: [to be added]. ORCID: [to be added].

**Author emails and ORCID iDs:** Dhruvik Pandya, [email], [ORCID]; Surjit Singh, [email], [ORCID]; Shoban Babu Varthia, [email], [ORCID]; Pradeep Trivedi, [email], [ORCID]; Mohammed Aqib Shamin, [email], [ORCID]; Ayushman Sadhu, [email], [ORCID].

**Principal Investigator statement:** There is no Principal Investigator. The study used only published drug labels and published abstracts, and no patients or volunteers were involved.

**Keywords:** allometry; clearance; maturation; neonates; paediatric dosing; pharmacokinetics

**Word count:** {{word_count}} words (Introduction to Discussion). **Tables:** {{n_tables}}. **Figures:** {{n_figures}}. Supporting information: {{n_supp_tables}} and {{n_supp_figures}}.

## What is already known about this subject

- Scaling adult doses by weight, body surface area or allometry ignores organ maturation.
- Published maturation curves describe glomerular filtration and several drug-metabolising enzymes from preterm birth through childhood.
- Retrospective multi-drug studies show that maturation-aware scaling beats allometry in young children; none we found was pre-registered.

## What this study adds

- Two pre-registered evaluations, against labelled doses and published clearance, found that adding maturation to allometry reduced prediction error under 2 years.
- Weight-linear scaling did as well, and was the least biased method against newborn labels.
- The protocols, data and code are public, and every result reproduces from one command.

# Abstract

**Aim.** To test whether multiplying allometric size scaling by published organ-maturation curves brings predictions from adult data closer to paediatric data.

**Methods.** PaedScale is an open-source engine that scales adult clearance by (weight/70)^0.75^ and by maturation curves for glomerular filtration, CYP3A4 and UGT2B7. Two protocols were committed before any prediction. In a label benchmark, five methods predicted the paediatric intravenous doses in US labels for {{n_drugs}} drugs. In a clearance validation, four methods predicted total clearance in {{ext_n_obs}} groups of children reported in PubMed abstracts ({{ext_n_drugs}} drugs), extracted by two AI-assisted passes and adjudicated. The endpoint was the ratio of typical fold errors, PaedScale to allometry, with 95% cluster-bootstrap confidence intervals over drugs.

**Results.** Against labels, the ratio (comparator: allometry with a drug-class rule) was {{H1_ratio}} in newborns (six informative drugs; paired tests not significant), {{H2_ratio}} under 2 years, but {{H3_ratio}} across all ages. Against published clearance (comparator: allometry), it was {{ext_he1_ratio}} under 2 years ({{ext_he1_drugs}} drugs) and {{ext_he2_ratio}} at all ages. Weight-linear scaling had lower point estimates of error than PaedScale against neonatal labels and similar error against published clearance at all ages ({{ext_sec_weight_linear}}). A pre-registered extension scored only {{xt_xe2_drugs}} new drugs and was inconclusive. The parameter-uncertainty interval contained {{ext_coverage}} of observed clearances.

**Conclusion.** Maturation curves corrected most of allometry's overprediction in newborns and infants. They did not outperform weight-linear scaling, and their uncertainty interval is not a prediction interval.

# Introduction

Most children admitted to tertiary paediatric hospitals receive at least one drug outside the terms of its licence [1]. Potential adverse drug events are about three times as common in paediatric inpatients as in adults, incorrect dosing is the most common type, and the rate is highest in neonatal intensive care [2]. When a label gives no paediatric dose, a common shortcut is to scale the adult dose by weight, by body surface area [3] or by allometry, in which clearance scales with weight to the power 0.75 [4].

Size alone does not explain clearance in early life. Glomerular filtration and the main drug-metabolising enzymes mature over the first months to years after birth, and postmenstrual age describes this maturation better than postnatal age [4], although in the first weeks after birth, birth weight and postnatal age add information [5, 6]. Published sigmoid (Hill) maturation models exist for glomerular filtration [7], for CYP3A4 as measured by midazolam clearance [8] and for UGT2B7 as measured by morphine clearance [9]. Allometry with a fixed exponent of 0.75 predicts clearance less well the younger the child, in simulation [10] and in retrospective multi-drug comparisons [11]. Pathway-by-pathway ontogeny scaling predicted clearance well from preterm birth onwards [12], physiologically based models did better than allometry, especially under 2 years [13], and for CYP3A substrates allometry with a maturation function was biased mostly under 3 months [14]. No single exponent fits every drug and age [15].

PaedScale is an open-source decision-support system that combines allometry with these curves. A large language model maps a drug to its elimination pathways and retrieves cited pharmacokinetic data, and a deterministic engine does all of the arithmetic. This paper does not test the language-model layer. It asks a narrower question that can be pre-registered and reproduced offline: given only adult data and a child's age and weight, does adding the maturation term bring a size-scaled prediction closer to what is known about that child?

No single reference standard answers that question, so we used two. Labelled paediatric doses are what prescribers use, but many are set by convention in mg/kg rather than to match adult exposure. Published paediatric clearance is closer to exposure, but it comes from small studies with their own designs. We pre-registered one evaluation against each, with the same engine and comparators that differ from it only by the maturation term. Adult-scaled doses have been compared with formulary or package-insert doses [16, 17], but without maturation curves, and we found no pre-registered evaluation.

# Methods

## The PaedScale engine

For each elimination pathway the engine scales adult clearance as

$$CL_{child} = CL_{adult} \times (WT/70)^{0.75} \times MF(PMA), \qquad MF(PMA) = \frac{PMA^{H}}{TM_{50}^{H} + PMA^{H}}$$

where WT is body weight (kg), PMA is postmenstrual age (weeks), TM50 is the PMA at half-maturation and H is the Hill coefficient. Clearance is split by the fraction excreted unchanged in urine (fe), which follows the renal curve, and the non-renal fraction, which follows an enzyme curve when the principal enzyme is known and size alone otherwise. The three curves are glomerular filtration (TM50 47.7 weeks, Hill 3.40) [7], CYP3A4 (73.6 weeks, 3.0) [8] and UGT2B7 (54.2 weeks, 3.92) [9] (Figure 1). The renal curve is applied to all renal clearance, tubular secretion included. The CYP3A4 curve, from midazolam, is a surrogate for the other CYP3A4 substrate here, clindamycin. The UGT2B7 curve comes from morphine clearance in preterm neonates and children aged 0–3 years; its source model's separate factor for preterm birth (0.61) is not applied, and no UGT2B7 drug had a preterm pair. The engine refuses a pathway without a published curve. It also reports a 90% parameter-uncertainty interval by sampling TM50 and Hill independently, each from a split log-normal distribution matching its published 95% confidence interval (1,000 draws); this interval describes uncertainty in the curves only.

![**Figure 1.** The three published maturation curves used by the engine, with 90% parameter-uncertainty bands.](figures/fig1_maturation_curves.png)

## Pre-registration

Each evaluation has a protocol in the public repository, committed before any prediction was computed (`backend/benchmark/PROTOCOL.md` and `backend/benchmark/external/PROTOCOL.md`). Every change is a dated amendment that states what had been seen when it was made. The label benchmark had three amendments, all before scoring; the first, made after the reference doses had been curated, replaced the original unadjusted co-primary comparisons with the hypotheses below. The clearance protocol was written on 27 November 2026, after the label benchmark had been scored that day, so its design was chosen with the label results known. The clearance validation had 16 amendments before any prediction: eleven before any abstract was screened, two fixing scoring details while the passes ran, and three setting and recording adjudication rules after the passes' records had been read (14–16), with every effect on the dataset listed. After scoring, Amendments 17–26 corrected code and documentation, added Figures 3 and 4, pre-registered an extension set (19–23), recorded a re-check (24–25) and confirmed that later software changes left every result unchanged (26). None changed a scored number of the primary analysis. Post hoc analyses added after peer review are descriptive (label Amendment 4, clearance Amendment 27; Supporting Table S13).

## Evaluation 1: label benchmark

**Reference standard.** For each candidate drug the intravenous US Structured Product Label was taken from openFDA (retrieved 27 November 2026) by a fixed rule, and its text was committed. Of {{n_candidates}} candidates chosen by the authors before scoring (the application's demonstration drugs and commonly used intravenous drugs, not a systematic sample, with no sample-size calculation), {{n_drugs}} met four label criteria (L1–L4): an adult intravenous maintenance regimen as text, a paediatric intravenous regimen for a defined age band, elimination that maps onto a published curve, and linear clearance at labelled doses. They gave {{n_bands}} adult–paediatric pairs (Supporting Tables S1 and S2; label versions in Table S11). The reference was the labelled daily maintenance dose in mg/kg/day, at its midpoint for a range. Every dose and fe value carries a quotation checked by a test against the label text.

**Predictions.** Each labelled band was represented by seven postnatal ages log-spaced across it, each with the sex-averaged median weight from the Fenton preterm, WHO and CDC references [18–20], and the band's prediction was their geometric mean. Every method received the same adult daily dose. The target metric followed a drug-class rule: aminoglycosides were matched on peak concentration (dose scaled by volume), β-lactams on daily exposure as a flagged proxy for time above the minimum inhibitory concentration, and all other drugs on average concentration. For aminoglycosides, PaedScale, A1 and weight-linear scaling therefore give identical predictions by construction. Five methods were compared: weight-linear, body surface area (Costeff formula [3]), allometry, allometry with the class rule (A1, the primary comparator, which differs from PaedScale only by the maturation term) and PaedScale.

**Hypotheses.** H1 (newborns, under 28 days), H2 (under 2 years) and H3 (all ages) were tested in sequence, each only if the previous one succeeded.

## Evaluation 2: clearance validation

**Drugs.** The {{ext_drugs}} drugs of the label benchmark's reference set other than morphine, the source drug of the UGT2B7 curve, with the engine inputs (fe and enzyme) frozen as recorded there. For piperacillin–tazobactam the analyte was piperacillin.

**Search.** For each drug, one paediatric and one adult PubMed query required the drug name, "clearance" and "pharmacokinetic*" in the title or abstract, a paediatric or adult term, human studies, English and an abstract. The snapshot of {{ext_ped_hits}} paediatric and {{ext_adult_hits}} adult records was saved on 27 November 2026, with a SHA-256 hash of each abstract, before screening. A regular expression fixed in advance passed only abstracts that print a numeric clearance with units ({{ext_ped_prefilter}} paediatric and {{ext_adult_prefilter}} adult abstracts). The validation therefore uses only values printed in abstracts.

**Eligibility.** A paediatric study was included if its abstract described patients under 18 years given the drug intravenously (P1); reported a numeric total clearance for a defined group, or a population typical value at a stated covariate point (P2); stated the group's age (P3); and did not restrict the population to extracorporeal support, therapeutic hypothermia, stated organ impairment, burns, cystic fibrosis or obesity (P4). Apparent clearance after oral or intramuscular dosing (CL/F) was not extracted. Critically ill groups were included and flagged. Abstracts were screened in a seeded random order per drug, and screening of a drug stopped in each ICH E11 age stratum [21] once two studies were included there. The adult reference was the median of up to the first five qualifying adult abstracts, from adults aged 18–65 years who were healthy or had normal renal function. Per-kg values were converted to 70 kg linearly and absolute values with a stated weight allometrically (exponent 0.75); absolute values without a weight were used as reported. A drug with no qualifying adult abstract was excluded.

**Extraction and adjudication.** Each included group gave one observation: its clearance and units, central age or age range and, where stated, weight, each with a verbatim quote that a script checks against the hashed abstract. Missing weight was imputed from the growth references and missing gestational age from a fixed rule; both were flagged. Study size was not extracted, so each group counts once whatever its size; every scored observation is listed in Supporting Table S14. Two passes screened and extracted every abstract that the stopping rule reached, each run by an AI assistant (Claude, Anthropic) from the protocol and the abstracts alone, without access to the other pass's records. The protocol records four departures from strict blinding: one paediatric abstract and a few words beside units were seen before screening (Amendments 4 and 6); one second-pass screener applied Amendment 14 while screening, which can only raise agreement (Amendment 15); and the value-comparison code was adjusted after a first agreement output had been read, raising exact per-abstract agreement from 76 to {{ext_val_agree}} of {{ext_both_incl}} abstracts, without touching inclusion decisions or κ (Amendment 16). Agreement on inclusion is reported as Cohen's κ over the abstracts both passes read. Each disagreement was resolved by re-reading the abstract against the protocol and logged with its reason. Amendments 14 and 15 then applied to both passes' records. The main one: an abstract that reports a clearance that is not CL/F and mentions no non-intravenous dosing counts as intravenous, flagged `route_unstated`; sensitivity analysis E9 removes such studies. The final dataset was committed before any prediction.

**Predictions.** Every method received the same adult clearance and the same child. For an age range, predictions were made at seven log-spaced ages and their geometric mean was used; a stated postmenstrual age was used directly. Four methods were compared: weight-linear, body surface area, allometry (the primary comparator, which differs from PaedScale only by the maturation term) and PaedScale.

**Hypotheses.** HE1: under 2 years, PaedScale has lower error than allometry. HE1 was confirmatory only if at least 8 drugs contributed. HE2 (all ages) was tested only if HE1 succeeded.

**Extension set.** After the primary results were known, {{xt_n_candidates}} further drugs, chosen by the authors to add hepatic and mixed elimination, were pre-registered before their labels or abstracts were read (Amendment 19), with engine inputs from their labels. The selection rule excluded {{xt_excluded_reasons}}. Of the other {{xt_n_included}}, {{xt_n_e3}} have CYP3A4 as the principal route or excrete more than half of the dose unchanged, a threshold set after the label values were known; they formed the main set, and the rest ({{xt_e3_fail}}) a sensitivity set. Curation followed the primary protocol, with three label-input rules added before any extension abstract was read and two fe values corrected while screening ran (Amendments 20–21). The extension endpoints XE1 and XE2, defined as HE1 and HE2, needed 8 drugs under 2 years to be confirmatory; the pooled analysis was descriptive.

**Re-check.** After scoring, every primary observation and adult value was re-read against its abstract by the AI assistant, not by an independent human reader (Amendment 24). The frozen dataset was not edited; its corrections were analysed as a descriptive sensitivity analysis (R1).

## Endpoints and statistics

In both evaluations the fold error is FE = predicted / reference. The average absolute fold error is AAFE = 10^mean(|log10 FE|) and the bias is AFE = 10^mean(log10 FE). Each was computed per drug and then averaged over drugs, so drugs with many observations do not dominate. The primary comparison was the paired difference in drug-level mean |log10 FE| between PaedScale and the primary comparator. We report it as a ratio of typical fold errors, 10 raised to that difference: below 1 favours PaedScale. Intervals are 95% bias-corrected and accelerated (BCa) intervals [22] from a cluster bootstrap that resamples drugs ({{n_boot}} replicates, seed {{seed}}). A hypothesis succeeded when the upper bound of its interval was below 1 (two-sided α 0.05). In the clearance validation an interval entirely above 1 was to be reported as evidence against PaedScale. Secondary tests were a drug-level Wilcoxon signed-rank test and, for the clearance validation, an exact sign-flip test (the share of all sign assignments of the drug-level differences that give an absolute sum at least as large as the one observed). Comparisons with the other methods are secondary, with Holm-adjusted p-values [23], as are the shares of predictions within 0.67–1.5× and 0.5–2× of the reference. Sensitivity analyses S1–S10 and E1–E8 were pre-specified; E9 was added by Amendment 14, after the first pass's decisions were known (Table 4). The share of reference values inside PaedScale's 90% parameter-uncertainty interval was exploratory. Reporting follows TRIPOD+AI [24] where it applies to the evaluation of prediction performance. Post hoc analyses, added after peer review, are descriptive: a t-interval and exact sign-flip test beside each pre-specified interval, the label protocol's original co-primary comparisons, PaedScale against weight-linear scaling under 2 years, fe = 1 for drugs whose label fe is a 24-hour urinary recovery, newborn bias without critically ill groups, and scoring without the stratum cap (Supporting Table S13).

## Use of AI tools

The authors used an AI assistant, Claude (Anthropic), to write the software and the analysis and curation code, to run both screening and extraction passes, to draft adjudication records and to draft this manuscript. The authors directed the work and are accountable for all content, and must verify the final dataset and every statement before submission.

## Software and reproducibility

`python3 -m benchmark.run` and `python3 -m benchmark.external.score` regenerate every result and figure, and each output records the engine's git commit. The outputs come from commits {{engine_commit}} (labels) and {{ext_engine_commit}} (clearance) with a clean working tree, Python {{python_version}}, NumPy {{numpy_version}} and SciPy {{scipy_version}}. Extension and re-check outputs come from commit {{xt_engine_commit}}; post hoc analyses (`python3 -m benchmark.posthoc`) from commit {{ph_engine_commit}}, Python {{ph_python_version}} and NumPy {{ph_numpy_version}}, under which every evaluation reproduced its committed numbers. This manuscript is generated from those outputs (`python3 -m paper.build`): every result in the text and tables is filled in by script.

# Results

## Label benchmark

In total, {{n_drugs}} drugs and {{n_bands}} adult–paediatric pairs were included, mostly renally cleared anti-infectives; clindamycin mapped to CYP3A4, and morphine and zidovudine to UGT2B7. PaedScale's typical fold error was lower than A1's in newborns ({{H1_ratio}}) and under 2 years ({{H2_ratio}}), so H1 and H2 were supported (Table 1). Across all ages the interval reached just above 1 ({{H3_ratio}}), so H3 was not supported. The three aminoglycosides are tied by construction, so H1 rests on six newborn drugs. Drug-level Wilcoxon tests were not significant (H1 p = {{H1_p}}; H2 p = {{H2_p}}). Post hoc, a sign-flip test and t-interval did not support H1 (p = {{ph_H1_signp}}; {{ph_H1_t}}) but supported H2 (p = {{ph_H2_signp}}; {{ph_H2_t}}; Table S13). Under the original co-primary comparisons (pair-weighted, as first written; post hoc, Table S13), PaedScale's error under 2 years was lower than allometry's ({{ph_orig_under2_allometry}}) and similar to weight-linear scaling's ({{ph_orig_under2_weight_linear}}).

Size-only methods overpredicted newborn doses: allometry by about twofold (AFE {{newborn_allometry_afe}}) and body surface area by more (AFE {{newborn_bsa_afe}}). PaedScale tended to underpredict them (AFE {{newborn_paedscale_afe}}). Weight-linear scaling had the lowest error in newborns (AAFE {{newborn_weight_linear_aafe}} against {{newborn_paedscale_aafe}} for PaedScale) and the least bias (AFE {{newborn_weight_linear_afe}}; Table 2, Figure 2). Other secondary endpoints are in Supporting Tables S5–S7.

{{table_hypotheses}}

Table: **Table 1. Pre-specified hypotheses.** Label benchmark: PaedScale against allometry with the class rule (A1); clearance validation: PaedScale against allometry. The ratio of typical fold errors is 10 raised to the mean paired difference in drug-level |log10 FE|, with its 95% BCa cluster-bootstrap confidence interval; below 1 favours PaedScale. Label drugs and pairs tied by construction (aminoglycosides) are counted in brackets. † Post hoc (label Amendment 4).

{{table_label_methods}}

Table: **Table 2. Label benchmark: agreement with the labelled dose by method (drug-weighted, with 95% confidence intervals).** AAFE, average absolute fold error; AFE, average fold error (above 1 means overprediction).

![**Figure 2.** Label benchmark: fold error of each prediction against the labelled dose, by ICH E11 stratum. The shaded band is 0.67–1.5×.](figures/fig2_fold_error_by_stratum.png)

## Clearance validation: search, screening and agreement

Every one of the {{ext_ped_prefilter}} paediatric abstracts that passed the pre-filter was screened, because no drug filled all of its age strata. Of these, {{ext_ped_included}} studies were included, giving {{ext_ped_obs}} observations; {{ext_obs_no_adult}} belonged to drugs without an adult reference and {{ext_obs_beyond_cap}} came from studies beyond the cap of two per stratum, so were not scored (Supporting Table S12). The others were excluded for these reasons: {{ext_ped_reasons}}. Of {{ext_adult_prefilter}} adult abstracts, {{ext_adult_screened}} were screened until five qualified or the list ended, and {{ext_adult_included}} qualified.

The two passes both read {{ext_both_read}} abstracts and disagreed on {{ext_dec_dis}} inclusion decisions (κ = {{ext_kappa}}). Of the {{ext_both_incl}} abstracts both included, {{ext_val_agree}} had identical extractions; {{ext_num_differ}} of {{ext_num_compared}} numbers compared one by one differed.

No qualifying adult abstract was found for {{ext_n_no_adult}} drugs ({{ext_no_adult}}), which were therefore excluded, and no paediatric observation was included for {{ext_no_obs}} (Supporting Table S3). The scored set had {{ext_n_drugs}} drugs and {{ext_n_obs}} observations: {{ext_scored_drugs}}.

## Clearance validation: primary and secondary results

Under 2 years, {{ext_he1_drugs}} drugs contributed {{ext_he1_obs}} observations, so HE1 was {{ext_he1_status}}. PaedScale's typical fold error was {{ext_he1_ratio}} that of allometry, so HE1 {{ext_he1_verdict}} (Wilcoxon p = {{ext_he1_p}}; sign-flip p = {{ext_he1_signp}}; Table 1). {{ext_he2_sentence}}

Allometry overpredicted clearance under 2 years (AFE {{ext_under2_allometry_afe}}), and body surface area more (AFE {{ext_under2_bsa_afe}}). PaedScale reduced this bias (AFE {{ext_under2_paedscale_afe}}) but still overpredicted, as did weight-linear scaling (AFE {{ext_under2_weight_linear_afe}}; Table 3, Figure 3). The overprediction was concentrated in newborns. PaedScale's AFE was {{ext_st_preterm_newborn_paedscale_afe}} in preterm and {{ext_st_term_newborn_paedscale_afe}} in term newborns, against {{ext_st_preterm_newborn_allometry_afe}} and {{ext_st_term_newborn_allometry_afe}} for allometry (Supporting Table S4). By stratum, the ratio against allometry was {{ext_st_preterm_newborn_ratio}} in preterm newborns, {{ext_st_term_newborn_ratio}} in term newborns, {{ext_st_infant_toddler_ratio}} in infants and toddlers and {{ext_st_child_ratio}} in children aged 2–11 years. With {{ph_infant_drugs}} infant and toddler drugs, a post hoc t-interval ({{ph_infant_t}}) and sign-flip test (p = {{ph_infant_signp}}) did not exclude 1.

Across all ages PaedScale's error was lower than that of body surface area scaling ({{ext_sec_bsa}}; Holm p = {{ext_sec_bsa_holm}}). It was not clearly lower than that of weight-linear scaling ({{ext_sec_weight_linear}}; Holm p = {{ext_sec_weight_linear_holm}}), nor under 2 years in a post hoc comparison ({{ph_wl_under2}}; sign-flip p = {{ph_wl_under2_signp}}). At all ages, {{ext_n_favour}} of the {{ext_n_drugs}} drugs favoured PaedScale over allometry; {{ext_not_favour}} did not (Figure 4).

{{table_ext_methods}}

Table: **Table 3. Clearance validation: agreement with published clearance by method (drug-weighted, with 95% confidence intervals).** AAFE, average absolute fold error; AFE, average fold error (above 1 means overprediction).

![**Figure 3.** Clearance validation: fold error of each method against the central postnatal age of each study group. The shaded band is 0.67–1.5×; the dotted line marks 2 years.](figures/fig4_external_fold_error_by_age.png)

![**Figure 4.** Clearance validation: per-drug ratio of typical fold error, PaedScale ÷ allometry, under 2 years and at all ages, with the all-drug estimates and their 95% BCa confidence intervals.](figures/fig5_external_paired_difference_by_drug.png)

## Clearance validation: extension set and re-check

The extension search found {{xt_ped_hits}} paediatric and {{xt_adult_hits}} adult records, and the two passes agreed on inclusion with κ = {{xt_kappa}} over {{xt_both_read}} abstracts. Yield was low. No qualifying adult abstract was found for {{xt_no_adult}}, and no paediatric study qualified for {{xt_no_ped}}, so the main extension set scored only {{xt_scored}} ({{xt_obs_under2}}). The ratio against allometry was {{xt_xe1_ratio}}; two drugs can neither support nor contradict the primary result. With all {{xt_xs1_drugs}} screened drugs that had data it was {{xt_xs1_ratio}} under 2 years, and pooled with the primary set it was {{xt_pe1_ratio}} across {{xt_pe1_drugs}} drugs, mostly the primary data (Supporting Table S10). For fentanyl, PaedScale underpredicted newborn clearance (fold errors {{xt_fentanyl_newborn_fe}}).

The re-check found no mistranscribed value. It found {{xt_r1_missing_flags}} missing flags and {{xt_r1_duplicates}} adult study published twice; with these corrected (R1), the ratio under 2 years was {{xt_r1_he1_ratio}}.

## Sensitivity analyses and uncertainty

In the clearance validation, the under-2 interval excluded 1 in {{ext_n_sens_excluding_1}} of the {{ext_n_sens}} sensitivity analyses that give an interval, and leaving one drug out at a time gave estimates from {{ext_e6_he1}} (Table 4). Excluding imputed weights or gestational ages (E1) left {{ext_e1_drugs}} drugs under 2 years, so that analysis is {{ext_e1_status}}. {{ext_circularity_sentence}} Scoring every eligible observation without the stratum cap (post hoc, {{ph_uncapped_n_obs_under2}} observations under 2 years) gave {{ph_uncapped_he1}}. In the label benchmark, the newborn interval included 1 in {{label_n_sens_crossing_1}} of the {{label_n_sens}} sensitivity analyses that give an interval; restricted to drugs cleared by filtration alone (S9), it rested on {{s9_newborn_drugs}} drugs ({{s9_newborn}}). PaedScale's 90% parameter-uncertainty interval contained {{ext_coverage}} of the observed clearances and {{coverage}} of the labelled doses.

{{table_sensitivity}}

Table: **Table 4. Sensitivity analyses, PaedScale against the primary comparator.** Ratio of typical fold errors with its 95% BCa cluster-bootstrap confidence interval. All were pre-specified except E9 (Amendment 14). In the label benchmark the primary population is newborns; in the clearance validation it is children under 2 years.

# Discussion

In two pre-registered evaluations with different reference standards, adding published maturation curves to allometric scaling reduced the error of predictions for children under 2 years. Against published clearance, the typical fold error under 2 years was {{ext_he1_reduction}} lower than with allometry, and the result held in the sensitivity analyses. The gain came from the youngest children: in preterm and term newborns, allometry overpredicted clearance on average {{ext_st_preterm_newborn_allometry_afe}}- and {{ext_st_term_newborn_allometry_afe}}-fold, and the maturation term removed most of that bias. Beyond 2 years PaedScale and allometry gave nearly the same predictions, as expected from curves that are mostly mature by then (Figure 1). Both evaluations showed the same direction under 2 years, and their weaknesses differ: labels mix exposure matching with convention, while published clearance reflects small studies with their own designs. They are not independent confirmations: they share the engine, its inputs and 12 drugs, and any method that lowers neonatal predictions, weight-linear scaling included, improves on allometry there. The direction matches earlier retrospective work [12–14]; what is new is pre-registration and a test of maturation curves against labelled intravenous doses chosen by a fixed rule.

Two findings limit the claim. First, plain weight-linear scaling did as well as PaedScale or better. Against neonatal labels it had the lowest point estimates of error and bias, although no paired test of the two methods in newborns was pre-specified. Against published clearance the two methods had similar error under 2 years ({{ph_wl_under2}}, post hoc), weight-linear scaling had the lower error in both newborn strata (AAFE {{ext_st_preterm_newborn_weight_linear_aafe}} and {{ext_st_term_newborn_weight_linear_aafe}}, against {{ext_st_preterm_newborn_paedscale_aafe}} and {{ext_st_term_newborn_paedscale_aafe}}), and across all ages the difference was not significant. Against a paediatric formulary, weight-based scaling was likewise the least biased at 1 and 12 months [16]. Linear scaling gives a small child less clearance than allometry does, because WT/70 is smaller than (WT/70)^0.75, and in the first months of life this offsets much of the immaturity that the maturation term models, consistent with empirical allometric exponents of about 1 or more in neonates [11, 25]. Against labels there is a second reason: many neonatal labels are written in mg/kg, which linear scaling reproduces by construction. The offset does not hold at every age; linear scaling underpredicted clearance in children aged 2–11 years. A method that is right for a mechanistic reason is preferable, but these data do not show that PaedScale predicts better than weight-linear scaling.

Second, PaedScale still tended to overpredict clearance in newborns, with AFE {{ext_st_preterm_newborn_paedscale_afe_ci}} in preterm and {{ext_st_term_newborn_paedscale_afe_ci}} in term newborns. Illness, as far as abstracts report it, does not explain it: on the same {{ph_newborn_same_drugs_n}} drugs, PaedScale's newborn AFE was {{ph_newborn_afe_same_drugs}} with the {{ph_n_ill_newborn}} critically ill groups and {{ph_newborn_afe_not_ill}} without them (post hoc). Inputs contribute. For {{ph_fe1_n_drugs}} drugs the label fe is a 24-hour urinary recovery, which understates the renal fraction, so the engine scaled part of their clearance by size alone; with fe = 1 (post hoc), newborn AFE fell from {{ph_gentamicin_newborn_afe}} to {{ph_gentamicin_newborn_afe_fe1}} for gentamicin, {{ph_vancomycin_newborn_afe}} to {{ph_vancomycin_newborn_afe_fe1}} for vancomycin and {{ph_ceftazidime_newborn_afe}} to {{ph_ceftazidime_newborn_afe_fe1}} for ceftazidime, overall to {{ph_newborn_afe_fe1}}, and PaedScale's error under 2 years tended to fall below weight-linear scaling's ({{ph_fe1_wl_under2}}; sign-flip p = {{ph_fe1_wl_under2_signp}}; Table S13). Non-renal clearance with no mapped enzyme is likewise scaled by size alone. And the renal curve uses postmenstrual age only [7], whereas neonatal glomerular filtration also depends on birth weight and postnatal age [5, 6]; a model with those covariates is the obvious next comparator. For a starting dose, an overprediction of clearance means a dose that is too high. A maturation-scaled starting dose for a newborn therefore needs a downward check against neonatal data or a guideline.

For context, physiologically based models put 70% of neonatal and 89–100% of older children's clearances within twofold [13]; PaedScale put {{ext_under2_paedscale_w2_pct}} (drug-weighted) of its predictions under 2 years within twofold.

The parameter-uncertainty interval contained almost none of the observed clearances, as expected for an interval that reflects two curve parameters only; it is not a prediction interval, which would also need between-subject and between-study variability.

The clearance validation fixed its search, screening order and stopping rule before any abstract was read, ties every number to a script-checked quote, and dates every adjudication rule; removing the studies most affected by those rules (E9) strengthened the result. Its two passes were run by the same AI model, so their agreement is a consistency check, not independent human extraction.

The extension, meant to add drugs cleared by metabolism, scored only {{xt_n_scored_word}}. One pattern, noted after scoring and resting on two newborn observations, is that the CYP3A4 curve, fitted to midazolam [8], underpredicted newborn clearance of fentanyl, which CYP3A4 metabolises [26]. An enzyme curve fitted to one probe drug may not transfer to another, and the engine now flags such surrogate use.

Four software changes after scoring altered no reported result and were not evaluated here (Amendment 26; Supporting Text S1).

## Limitations

- **Abstracts only.** Only values printed in abstracts were used. Abstracts summarise small studies with different designs, assays and sampling, and population typical values depend on the authors' models.
- **Sample.** Only {{ext_n_drugs}} drugs were scored in the primary set, mostly renally cleared anti-infectives, and only clindamycin among them maps to an enzyme curve. The extension added fentanyl but too few drugs to test. The candidates were the authors' choice, not a systematic sample. The results say little about drugs cleared mainly by metabolism.
- **Adult reference.** Several drugs rested on one or two adult abstracts, and {{ext_n_no_adult}} primary and {{xt_n_no_adult}} extension drugs had none that qualified. Requiring adult values from abstracts was the main cause of the extension's low yield.
- **AI-assisted curation.** Both screening passes, and the drafting of adjudication records, used the same AI assistant directed by the authors. The passes ran separately, but the same model may share systematic errors, and agreement between them is not agreement between independent human reviewers. The protocol records four departures from strict blinding (Methods). The pass-2 use of Amendment 14 could only raise agreement; the agreement figures should be read with all four in mind. In the extension, one title was seen by an author before screening, and one amendment was revised in place before any extension record was read (Amendments 21–22). The authors must verify the final dataset before publication.
- **Timing of the second protocol.** The clearance protocol's design was chosen with the label results known.
- **Engine assumptions.** The renal curve is applied to tubular secretion as well as filtration; restricted to drugs cleared by filtration alone (S9), the newborn label result rested on {{s9_newborn_drugs}} drugs and was inconclusive. The CYP3A4 curve is applied to clindamycin as a surrogate. Abstracts rarely say whether a study fixed a maturation or size term, so circularity could not be tested (E3, E7).
- **Rules set during screening.** Amendments 14 and 15 set inclusion and extraction rules after the first pass's records, and for Amendment 15 both passes' records, were known. They are dated, their effects are listed, and sensitivity analysis E9 removes the studies most affected.
- **Uncertainty interval.** The interval covers curve parameters only.
- **Scope.** Neither evaluation tests the retrieval and language-model layers of the application, which need separate evaluation.

## Conclusions

Published maturation curves corrected most of the large overprediction that allometric scaling gives for newborns and infants, against both labelled doses and published clearance. They did not outperform weight-linear scaling, and PaedScale still overpredicted neonatal clearance. A maturation-scaled starting dose for a young child therefore still needs checking against neonatal data, a guideline or therapeutic drug monitoring. The open protocols, data and one-command reproduction are offered as a baseline for testing paediatric dose-extrapolation tools, including language-model systems.

# Declarations

**Data availability statement.** The protocols, search snapshot (PMIDs, years and abstract hashes), extraction records of both passes, adjudication log, final dataset, label texts, analysis code, outputs and the manuscript build are openly available in the PaedScale repository at https://github.com/heyiamnotacoder/paedscale. Abstract texts are not redistributed; `python3 -m benchmark.external.curation.search restore` re-fetches them from PubMed and checks each against its committed hash.

**Acknowledgements and funding.** The use of an AI assistant is described in the Methods. This research received no specific funding.

**Competing interests.** The authors declare no competing interests.

**Author contributions.** [To be completed by the authors, using the CRediT roles entered in the submission system.]

**Ethics.** The study used only public drug labels, published abstracts and published growth references. No human participants or patient data were involved.

{{nomenclature}}

# References

1. Shah SS, Hall M, Goodman DM, et al. Off-label drug use in hospitalized children. Arch Pediatr Adolesc Med. 2007;161(3):282–290. doi:10.1001/archpedi.161.3.282.
2. Kaushal R, Bates DW, Landrigan C, et al. Medication errors and adverse drug events in pediatric inpatients. JAMA. 2001;285(16):2114–2120. doi:10.1001/jama.285.16.2114.
3. Costeff H. A simple empirical formula for calculating approximate surface area in children. Arch Dis Child. 1966;41(220):681–683. doi:10.1136/adc.41.220.681.
4. Anderson BJ, Holford NHG. Mechanism-based concepts of size and maturity in pharmacokinetics. Annu Rev Pharmacol Toxicol. 2008;48:303–332. doi:10.1146/annurev.pharmtox.48.113006.094708.
5. Wu Y, Allegaert K, Flint RB, et al. Prediction of glomerular filtration rate maturation across preterm and term neonates and young infants using inulin as marker. AAPS J. 2022;24(2):38. doi:10.1208/s12248-022-00688-z.
6. Smeets NJL, IntHout J, van der Burgh MJP, et al. Maturation of GFR in term-born neonates: an individual participant data meta-analysis. J Am Soc Nephrol. 2022;33(7):1277–1292. doi:10.1681/ASN.2021101326.
7. Rhodin MM, Anderson BJ, Peters AM, et al. Human renal function maturation: a quantitative description using weight and postmenstrual age. Pediatr Nephrol. 2009;24(1):67–76. doi:10.1007/s00467-008-0997-5.
8. Anderson BJ, Larsson P. A maturation model for midazolam clearance. Paediatr Anaesth. 2011;21(3):302–308. doi:10.1111/j.1460-9592.2010.03364.x.
9. Anand KJS, Anderson BJ, Holford NHG, et al. Morphine pharmacokinetics and pharmacodynamics in preterm and term neonates: secondary results from the NEOPAIN trial. Br J Anaesth. 2008;101(5):680–689. doi:10.1093/bja/aen248.
10. Calvier EAM, Krekels EHJ, Välitalo PAJ, et al. Allometric scaling of clearance in paediatric patients: when does the magic of 0.75 fade? Clin Pharmacokinet. 2017;56(3):273–285. doi:10.1007/s40262-016-0436-x.
11. Mahmood I, Staschen CM, Goteti K. Prediction of drug clearance in children: an evaluation of the predictive performance of several models. AAPS J. 2014;16(6):1334–1343. doi:10.1208/s12248-014-9667-7.
12. Edginton AN, Schmitt W, Voith B, Willmann S. A mechanistic approach for the scaling of clearance in children. Clin Pharmacokinet. 2006;45(7):683–704. doi:10.2165/00003088-200645070-00004.
13. Johnson TN, Rostami-Hodjegan A, Tucker GT. Prediction of the clearance of eleven drugs and associated variability in neonates, infants and children. Clin Pharmacokinet. 2006;45(9):931–956. doi:10.2165/00003088-200645090-00005.
14. Strougo A, Yassen A, Monnereau C, Danhof M, Freijer J. Predicting the "first dose in children" of CYP3A-metabolized drugs: evaluation of scaling approaches and insights into the CYP3A7–CYP3A4 switch at young ages. J Clin Pharmacol. 2014;54(9):1006–1015. doi:10.1002/jcph.294.
15. van Rongen A, Krekels EHJ, Calvier EAM, de Wildt SN, Vermeulen A, Knibbe CAJ. An update on the use of allometric and other scaling methods to scale drug clearance in children: towards decision tables. Expert Opin Drug Metab Toxicol. 2022;18(2):99–113. doi:10.1080/17425255.2021.2027907.
16. Johnson TN. The problems in scaling adult drug doses to children. Arch Dis Child. 2008;93(3):207–211. doi:10.1136/adc.2006.114835.
17. Mahmood I. A comparison of different methods for the first-in-pediatric dose selection. J Clin Transl Res. 2022;8(5):369–381. doi:10.18053/jctres.08.202205.003.
18. Fenton TR, Kim JH. A systematic review and meta-analysis to revise the Fenton growth chart for preterm infants. BMC Pediatr. 2013;13:59. doi:10.1186/1471-2431-13-59.
19. WHO Multicentre Growth Reference Study Group. WHO Child Growth Standards: length/height-for-age, weight-for-age, weight-for-length, weight-for-height and body mass index-for-age. Methods and development. Geneva: World Health Organization; 2006.
20. Kuczmarski RJ, Ogden CL, Guo SS, et al. 2000 CDC growth charts for the United States: methods and development. Vital Health Stat 11. 2002;(246):1–190.
21. International Conference on Harmonisation. E11: Clinical investigation of medicinal products in the pediatric population. 2000. Section 2.5, Age classification of pediatric patients.
22. Efron B. Better bootstrap confidence intervals. J Am Stat Assoc. 1987;82(397):171–185.
23. Holm S. A simple sequentially rejective multiple test procedure. Scand J Stat. 1979;6(2):65–70.
24. Collins GS, Moons KGM, Dhiman P, et al. TRIPOD+AI statement: updated guidance for reporting clinical prediction models that use regression or machine learning methods. BMJ. 2024;385:e078378. doi:10.1136/bmj-2023-078378.
25. Wang C, Peeters MYM, Allegaert K, et al. A bodyweight-dependent allometric exponent for scaling clearance across the human life-span. Pharm Res. 2012;29(6):1570–1581. doi:10.1007/s11095-012-0668-x.
26. Labroo RB, Paine MF, Thummel KE, Kharasch ED. Fentanyl metabolism by human hepatic and intestinal cytochrome P450 3A4: implications for interindividual variability in disposition, efficacy, and drug interactions. Drug Metab Dispos. 1997;25(9):1072–1080.
27. Kidney Disease: Improving Global Outcomes (KDIGO) CKD Work Group. KDIGO 2012 clinical practice guideline for the evaluation and management of chronic kidney disease. Kidney Int Suppl. 2013;3(1):1–150.
28. Schwartz GJ, Muñoz A, Schneider MF, et al. New equations to estimate GFR in children with CKD. J Am Soc Nephrol. 2009;20(3):629–637. doi:10.1681/ASN.2008030287.
29. Kemper AR, Newman TB, Slaughter JL, et al. Clinical practice guideline revision: management of hyperbilirubinemia in the newborn infant 35 or more weeks of gestation. Pediatrics. 2022;150(3):e2022058859. doi:10.1542/peds.2022-058859.
30. Andrew M, Paes B, Milner R, et al. Development of the human coagulation system in the full-term infant. Blood. 1987;70(1):165–172.

# Supporting information

## Table S1. Label benchmark: included drugs

{{table_drugs}}

fe is the fraction excreted unchanged in urine, as stated in the selected label. The clindamycin label states no urinary fraction but names CYP3A4 as the principal route, so by protocol fe = 0.

## Table S2. Label benchmark: excluded candidates

{{table_excluded}}

L1–L4 are the label criteria in the Methods (E1–E4 in the label protocol).

## Table S3. Clearance validation: drugs, adult references and included studies

{{table_ext_drugs}}

The adult reference is the median of the qualifying adult abstracts' values. Per-kg values were converted to 70 kg linearly and absolute values with a stated weight with exponent 0.75; absolute values without a weight were used as reported. Observations in included studies count every group that an included abstract reported; scored observations are those within the screening cap of two studies per age stratum, for drugs with an adult reference (Table S12).

## Table S4. Clearance validation: results by ICH E11 stratum

{{table_ext_strata}}

Drug-weighted AAFE with its 95% BCa confidence interval, then AFE; the ratio is given with its 95% BCa confidence interval. Intervals are reported only for strata with at least 5 drugs (Amendment 12).

## Table S5. Label benchmark: all endpoints by method, newborns

{{table_label_methods_newborn}}

## Table S6. Label benchmark: all endpoints by method, under 2 years

{{table_label_methods_under2}}

## Table S7. Label benchmark: all endpoints by method, all ages

{{table_label_methods_all}}

Drug-weighted, with 95% confidence intervals. Pair-weighted AAFE averages over age bands instead of drugs.

## Table S8. Label benchmark: AAFE by ICH E11 stratum

{{table_strata}}

Drug-weighted, with 95% BCa confidence intervals for strata with at least 5 drugs, as in the clearance validation. The protocol named the adolescent stratum 12–16 years; it holds every band whose midpoint is 12 years or older, here one band of 12–17 years (Amendment 4 §5).

## Table S9. Label benchmark: secondary all-ages comparisons

{{table_secondary}}

Ratio of typical fold errors, PaedScale ÷ comparator, with its 95% BCa confidence interval; Wilcoxon signed-rank tests on drug-level differences with Holm adjustment.

## Table S10. Clearance validation: extension set, pooled set and re-check

{{table_extension}}

Ratio of typical fold errors, PaedScale ÷ allometry, with its 95% BCa cluster-bootstrap confidence interval. Only the primary set is confirmatory; the others are descriptive (Amendments 19–24). † With two drugs the bootstrap falls back to a percentile interval, which only spans the two drugs' differences. R1 adds three missing flags and drops one duplicated adult publication.

## Table S11. Label benchmark: label versions

{{table_label_sources}}

Each label was retrieved from openFDA on 27 November 2026 by the rule in the Methods; its text is stored in the repository (`backend/benchmark/labels/`).

## Table S12. Clearance validation: flow of studies and observations

{{table_flow}}

## Table S13. Post hoc analyses (label Amendment 4, clearance Amendment 27)

{{table_posthoc}}

All analyses here were specified after every primary result had been read, and none changes a pre-registered result. Ratio of typical fold errors, PaedScale ÷ comparator, with its 95% BCa cluster-bootstrap confidence interval; the Student-t interval and exact sign-flip test use the drug-level differences, with tied drugs kept as zeros. No stratum cap: every eligible observation of the scored drugs. Original co-primary: as first written, pair-weighted, with ‡ a Wilcoxon signed-rank test on the paired |log10 FE|; other p-values are exact sign-flip tests. fe = 1 was first applied to gentamicin and vancomycin, the two drugs the peer review named, and then to every drug whose label fe is a 24-hour recovery ({{ph_fe1_drugs}}).

{{table_posthoc_newborn}}

PaedScale's newborn AFE, drug-weighted, over both newborn strata. "Critically ill" is a flag set from the abstract; an unflagged group may still have been ill.

## Table S14. Clearance validation: every scored observation

{{table_observations}}

Central postnatal age of the group; observed clearance at the group's weight. FE, fold error (predicted ÷ observed). Study size was not extracted. Abstracts are cited by PMID; their texts are not redistributed (Data availability).

## Text S1. Software changes after scoring

Four changes followed scoring; re-running every analysis showed that none altered a reported result (Amendment 26), and none was evaluated here. The uncertainty output now names the curve parameter that dominates the interval when one does: the TM50 near a curve's midpoint, the Hill coefficient far from it. Seven further published maturation curves were added. A review found that the kidney-function adjustment compared a child's estimated GFR with an adult value on top of the maturation curve, counting immaturity twice in healthy newborns. It now compares the estimate with the GFR expected for the child's weight and postmenstrual age under 2 years [7] and with a normal eGFR of 90 mL/min/1.73 m² from 2 years [27]. It uses the bedside Schwartz equation [28], extrapolated below 1 year, and a coefficient for term newborns under 4 weeks [6]; it abstains for preterm-born infants in their first year, in the first five days of life and over 16 years, and a creatinine above 10 mg/dL stops the dose. Child-Pugh scores are no longer computed from laboratory values under 6 months of age or of corrected age, because physiological jaundice [29] and maturing coagulation [30] would make a healthy infant look hepatically impaired. Finally, target-concentration regimens were added for vancomycin and gentamicin.

## Figure S1. Label benchmark: per-drug ratio of typical fold error, PaedScale ÷ A1

![](figures/fig3_paired_difference_by_drug.png)
