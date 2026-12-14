"""Run from the repo root: python3 -m pytest -q paper/test_package.py"""
from paper import package

MD = """---
title: "T"
subtitle: "Original Article. Draft for submission to the British Journal of Clinical Pharmacology. Decision-support research, not prescribing guidance."
author: "A"
date: "Draft of 1 January 2026"
---

**Affiliation:** x

## What is already known about this subject

- k

# Abstract

**Aim.** a

# Introduction

See Table 1 and Figure 1.

![**Figure 1.** Curves, with bands.](figures/fig1_maturation_curves.png)

| a | b |
|---|---|
| 1 | 2 |

Table: **Table 1. Hypotheses.** Note.

# Declarations

d

# References

1. R

# Supporting information

## Table S1. Drugs

| c |
|---|
| 3 |

## Figure S1. Ratios

![](figures/fig3_paired_difference_by_drug.png)
"""


def test_the_submitted_manuscript_puts_tables_then_figure_legends_after_the_references():
    out = package.submission_manuscript(MD)
    refs, tables, legends = out.index("# References"), out.index("# Tables"), out.index("# Figure legends")
    assert refs < tables < legends
    assert out.index("| 1 | 2 |") > tables and out.index("Table: **Table 1. Hypotheses.** Note.") > tables
    assert "![" not in out and "**Figure 1.** Curves, with bands." in out[legends:]
    assert "See Table 1 and Figure 1." in out[:refs]
    assert "Supporting information" not in out and "| 3 |" not in out


def test_the_title_page_ends_before_the_boxes_and_the_subtitle_names_the_article_type():
    out = package.submission_manuscript(MD)
    assert 'subtitle: "Original Article"' in out
    assert out.index(package.PAGE_BREAK) < out.index("## What is already known")
    page = package.title_page(MD)
    assert "**Affiliation:** x" in page and "What is already known" not in page


def test_the_supporting_information_is_its_own_document():
    out = package.supporting_information(MD)
    assert out.startswith("---\ntitle: \"Supporting information for: T\"")
    assert "## Table S1. Drugs" in out and "fig3_paired_difference_by_drug.png" in out
    assert "# Introduction" not in out


def test_figure_files_follow_the_figure_numbers_in_the_main_text():
    assert package.figure_sources(MD) == [(1, "fig1_maturation_curves")]


def test_the_preprint_keeps_everything_and_says_it_is_not_peer_reviewed():
    out = package.preprint(MD, "30 November 2026")
    assert "not peer reviewed" in out and "Draft for submission" not in out
    assert 'date: "30 November 2026"' in out
    assert "![**Figure 1.**" in out and "## Table S1. Drugs" in out


BOXES = """---
title: "Short title"
---

## What is already known about this subject

- one two three
- four

## What this study adds

- five six

# Abstract

**Aim.** To test [it](http://x).

**Methods.** x^0.75^ done.

# Introduction
"""


def test_the_checklist_counts_come_from_the_built_text():
    c = package.measures(BOXES)
    assert (c["title_chars"], c["known_bullets"], c["known_words"], c["adds_bullets"], c["adds_words"]) == (11, 2, 4, 1, 2)
    assert c["abstract_words"] == 7


def test_the_preprint_form_gets_the_abstract_as_plain_text():
    assert package.abstract_plain(BOXES) == "Aim. To test it.\n\nMethods. x^0.75 done."


def test_a_table_without_a_caption_or_an_unrecognised_figure_stops_the_package():
    import pytest
    with pytest.raises(ValueError, match="caption"):
        package.submission_manuscript(MD.replace("Table: **Table 1. Hypotheses.** Note.", "Text."))
    with pytest.raises(ValueError, match="figure"):
        package.submission_manuscript(MD.replace(".png)", ".png){width=50%}", 1))
