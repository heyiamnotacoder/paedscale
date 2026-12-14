"""Write extension/extension_set.json: the extension candidates of PROTOCOL.md Amendment 19 §2
and their engine inputs (§3), each with a verbatim quote from its FDA label snapshot.

    cd backend && python3 -m benchmark.external.curation.make_extension_set

fe follows the label benchmark's model-input rules (longest collection; a range at its
midpoint). The non-renal fraction goes to CYP3A4 only where the cited source names it as the
principal route; otherwise it stays unattributed. fe is a fraction of the dose: a share of
urinary recovery is multiplied by the recovered fraction of the dose (flag fe_derived).

Each included drug records whether it passes the operative label-benchmark E3 ("eliminated
predominantly unchanged in urine, or names CYP3A4/UGT2B7"; Amendment 21): drugs that pass form
the main extension analysis, the rest only the E3 sensitivity set (XS1).

Written once before the extension search (Amendment 20) and rewritten only by a named amendment:
    python3 -m benchmark.external.curation.make_extension_set --amendment 21
"""
from __future__ import annotations

import json
import os

from benchmark.external.curation.trees import EXTENSION

CANDIDATES = ("cefazolin", "digoxin", "fentanyl", "alfentanil", "sufentanil", "ganciclovir",
              "cefotaxime", "levofloxacin", "milrinone", "ceftriaxone", "linezolid", "metronidazole")
TATEISHI = ("literature: CYP3A4 N-dealkylation of fentanyl and sufentanil (Tateishi et al., "
            "Anesth Analg 1996;82:167-72, PMID 8712396)")
LABROO = ("literature: fentanyl metabolism by hepatic CYP3A4 (Labroo et al., Drug Metab Dispos "
          "1997;25:1072-80, PMID 9311623)")


FIRST_AMENDMENT = 20
# The operative E3 (Amendment 21 §3): its verdict and reason for each included drug.
E3_RENAL = {"passes": True, "reason": "eliminated predominantly unchanged in urine (fe above 0.5 of the dose)"}
E3_ENZYME = {"passes": True, "reason": "CYP3A4 is the principal non-renal route (cited literature, as the "
                                       "label benchmark's E3 allows)"}
E3_FAILS = {"passes": False, "reason": "fe is not above 0.5 of the dose and no CYP3A4 or UGT2B7 route is "
                                       "named: E3 sensitivity set only"}


def included(label, fe, quote, *, e3, enzyme=None, evidence=None, flags=(), notes="", quote_2=None):
    """An included candidate. `quote_2` is the second label sentence a derived fe rests on;
    `e3` is one of E3_RENAL, E3_ENZYME or E3_FAILS."""
    value = {"value": fe, "quote": quote, "flags": list(flags)}
    if quote_2:
        value["quote_2"] = quote_2
    return {"included": True, "label": label, "fe": value, "nonrenal_enzyme": enzyme,
            "enzyme_evidence": evidence, "e3": e3, "notes": notes}


def excluded(by, reason, *, label=None, quote=None, evidence=None):
    """An excluded candidate: the criterion, the reason, and the label quote or other evidence."""
    return {"included": False, "label": label, "excluded_by": by, "reason": reason, "quote": quote,
            "evidence": evidence}


CANDIDATE_INPUTS = {
    "cefazolin": included("labels/cefazolin.json", 0.75,
        "In the first 6 hours approximately 60% of the drug is excreted in the urine and this increases to 70% to 80% within 24 hours",
        e3=E3_RENAL, notes="Label: 'excreted unchanged in the urine'. Longest collection (24 h), range midpoint."),
    "digoxin": included("labels/digoxin.json", 0.60,
        "Following intravenous administration to healthy volunteers, 50-70% of a digoxin dose is excreted unchanged in the urine",
        e3=E3_RENAL, notes="Non-renal fraction: label says metabolism is not CYP-dependent, so it stays unattributed."),
    "fentanyl": included("labels/fentanyl.json", 0.0375,
        "mostly as metabolites with less than 10% representing the unchanged drug",
        quote_2="releases approximately 75% of an intravenous dose in urine",
        e3=E3_ENZYME, enzyme="cyp3a4", evidence=LABROO, flags=["fe_upper_bound", "fe_derived"],
        notes="Unchanged drug is under 10% of the urinary recovery, which is 75% of the dose: fe "
              "is under 0.075 and is scored at the midpoint of [0, 0.075] (Amendment 21)."),
    "alfentanil": excluded("label", "No openFDA label has openfda.generic_name alfentanil with an "
        "intravenous route, so the selection rule returns no label and E3 cannot be assessed.",
        evidence='openFDA drug/label query openfda.generic_name:"alfentanil" AND '
                 'openfda.route:"INTRAVENOUS" returned no label on 2026-11-28'),
    "sufentanil": included("external/extension/labels/sufentanil.json", 0.02,
        "only 2% of the dose is eliminated as unchanged drug",
        e3=E3_ENZYME, enzyme="cyp3a4", evidence=TATEISHI, flags=["fe_route_unstated"],
        notes="The label does not say the unchanged 2% is recovered in urine (Amendment 21)."),
    "ganciclovir": included("external/extension/labels/ganciclovir.json", 0.913,
        "91.3 ± 5.0% (n = 4) of intravenously administered ganciclovir was recovered unmetabolized in the urine",
        e3=E3_RENAL),
    "cefotaxime": included("external/extension/labels/cefotaxime.json", 0.28,
        "Approximately 20-36% of an intravenously administered dose of 14 C-cefotaxime is excreted by the kidney as unchanged cefotaxime",
        e3=E3_FAILS, notes="Non-renal fraction (desacetylation) is not CYP3A4 or UGT2B7, so it stays unattributed."),
    "levofloxacin": included("external/extension/labels/levofloxacin.json", 0.87,
        "approximately 87% of an administered dose was recovered as unchanged drug in urine within 48 hours",
        e3=E3_RENAL, flags=["fe_after_oral"], notes="The label's only quantitative fe follows oral dosing."),
    "milrinone": included("external/extension/labels/milrinone.json", 0.75,
        "The major urinary excretions of orally administered milrinone in man are milrinone (83%) and its 0-glucuronide metabolite (12%)",
        quote_2="approximately 90% recovered within the first eight hours",
        e3=E3_RENAL, flags=["fe_after_oral", "fe_derived"],
        notes="The label's only quantitative fe follows oral dosing. Unchanged drug is 83% of the "
              "urinary recovery, read as about 90% of the dose: fe = 0.83 x 0.90 (Amendment 21). The label "
              "does not say whether the 90% is of the dose or of the urinary total (then fe = 0.83)."),
    "ceftriaxone": included("external/extension/labels/ceftriaxone.json", 0.50,
        "Thirty-three percent to 67% of a ceftriaxone dose was excreted in the urine as unchanged drug and the remainder was secreted in the bile",
        e3=E3_FAILS, notes="Non-renal fraction is biliary, not enzymatic, so it stays unattributed."),
    "linezolid": excluded("E4", "The label states that clearance is nonlinear with dose.",
        label="external/extension/labels/linezolid.json",
        quote="A small degree of nonlinearity in clearance was observed with increasing doses of linezolid"),
    "metronidazole": included("external/extension/labels/metronidazole.json", 0.14,
        "unchanged metronidazole accounting for approximately 20% of the total",
        quote_2="The major route of elimination of metronidazole and its metabolites is via the urine (60 to 80% of the dose)",
        e3=E3_FAILS, flags=["fe_derived"],
        notes="Unchanged drug is about 20% of urinary recovery, which is 60 to 80% of the dose "
              "(quote_2): fe = 0.20 × 0.70. Oxidation and glucuronidation are not attributed to a curve."),
}

ABOUT = ("PaedScale external validation, extension set (PROTOCOL.md Amendments 19-21). Engine inputs from "
         "FDA label snapshots (paths relative to backend/benchmark/); every quote is checked by "
         "tests/test_external_extension.py. Harness only: never read by the product path.")


def main(amendment: int | None = None) -> None:
    """Write the inputs file. Once it exists, only a named amendment may rewrite it, and the
    file lists every amendment that wrote it."""
    assert set(CANDIDATE_INPUTS) == set(CANDIDATES)
    amendments = {FIRST_AMENDMENT}
    if os.path.exists(EXTENSION.inputs):
        if amendment is None:
            raise FileExistsError(f"{EXTENSION.inputs} exists: rewrite it only with --amendment N")
        with open(EXTENSION.inputs, encoding="utf-8") as f:
            amendments |= set(json.load(f).get("amendments") or [])
    if amendment is not None:
        amendments.add(amendment)
    os.makedirs(os.path.dirname(EXTENSION.inputs), exist_ok=True)
    with open(EXTENSION.inputs, "w", encoding="utf-8") as f:
        json.dump({"_about": ABOUT, "amendments": sorted(amendments),
                   "drugs": {k: CANDIDATE_INPUTS[k] for k in CANDIDATES}}, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--amendment", type=int)
    main(ap.parse_args().amendment)
