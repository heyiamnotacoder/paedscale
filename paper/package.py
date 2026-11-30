"""
Submission package for the British Journal of Clinical Pharmacology, and a bioRxiv preprint.

Run from the repo root after the manuscript builds:  python3 -m paper.package

It reads paper/build/manuscript.md (written by paper.build) and writes
  paper/build/submission/   Manuscript.docx (title page, boxes, abstract, text, declarations,
                            references, then tables and figure legends, as the journal asks),
                            Title_page.docx, Supporting_information.docx, Figure_N.pdf (vector)
                            and Figure_N.tif (600 dpi), Cover_letter.docx, a PDF review copy of
                            each document, the submission checklist and a zip of the lot
  paper/build/preprint/     the full article with supporting information as one PDF, and the
                            bioRxiv submission notes
The journal's requirements, with sources, are in paper/BJCP_REQUIREMENTS.md.
"""

from __future__ import annotations

import datetime
import os
import re
import shutil
import subprocess
import zipfile

from paper import build

SUBMISSION = os.path.join(build.BUILD, "submission")
PREPRINT = os.path.join(build.BUILD, "preprint")
PAGE_BREAK = '```{=openxml}\n<w:p><w:r><w:br w:type="page"/></w:r></w:p>\n```\n\n```{=html}\n<div style="break-after: page"></div>\n```'
FIGURE = re.compile(r"^!\[(\*\*Figure (\d+)\.\*\*.*)\]\(figures/([\w-]+)\.png\)$", flags=re.M)
SUBTITLE = re.compile(r'^subtitle: ".*"$', flags=re.M)
DATE = re.compile(r'^date: ".*"$', flags=re.M)
TIFF_DPI = 600  # Wiley: line art at 600 dpi


def _title(markdown: str) -> str:
    return re.search(r'^title: "(.*)"$', markdown, flags=re.M).group(1)


def _main_part(markdown: str) -> str:
    return markdown[:markdown.index("# Supporting information")]


def _front_and_body(markdown: str) -> tuple[str, str]:
    end = markdown.index("\n---\n", 4) + len("\n---\n")
    return markdown[:end], markdown[end:]


def _blocks(text: str) -> list[str]:
    return re.split(r"\n{2,}", text.strip("\n"))


def _is_table(block: str) -> bool:
    return block.startswith("|")


def submission_manuscript(markdown: str, date: str | None = None) -> str:
    """The main document in the journal's order: title page, boxes, abstract, main text,
    declarations, references, then each table on its own page, then the figure legends.
    The supporting information and the figure images are separate files."""
    main = SUBTITLE.sub('subtitle: "Original Article"', _main_part(markdown))
    front, body = _front_and_body(DATE.sub(f'date: "{date}"', main) if date else main)
    boxes = body.index("## What is already known")
    title_block, rest = body[:boxes], body[boxes:]
    legends = [m.group(1) for m in FIGURE.finditer(rest)]
    rest = FIGURE.sub("", rest)
    kept, tables = [], []
    blocks = _blocks(rest)
    i = 0
    while i < len(blocks):
        if _is_table(blocks[i]) and i + 1 < len(blocks) and blocks[i + 1].startswith("Table: "):
            tables.append(blocks[i] + "\n\n" + blocks[i + 1])
            i += 2
            continue
        if _is_table(blocks[i]) or blocks[i].startswith("Table: "):
            raise ValueError(f"a table needs its 'Table:' caption right after it: {blocks[i][:60]!r}")
        if "![" in blocks[i]:
            raise ValueError(f"a figure is not in the form ![**Figure N.** legend](figures/x.png): "
                             f"{blocks[i][:60]!r}")
        kept.append(blocks[i])
        i += 1
    out = [front.rstrip("\n"), title_block.strip("\n"), PAGE_BREAK, "\n\n".join(kept)]
    if tables:
        out += [PAGE_BREAK, "# Tables", f"\n\n{PAGE_BREAK}\n\n".join(tables)]
    if legends:
        out += [PAGE_BREAK, "# Figure legends", "\n\n".join(legends)]
    return "\n\n".join(out) + "\n"


def title_page(markdown: str) -> str:
    """The front matter and the title-page block (authors, affiliations, statements, counts)."""
    front, body = _front_and_body(SUBTITLE.sub('subtitle: "Original Article: title page"', markdown))
    return front + body[:body.index("## What is already known")].rstrip("\n") + "\n"


def supporting_information(markdown: str) -> str:
    """The supporting tables and figures as their own document, under the article's title."""
    title = _title(markdown)
    authors = re.search(r'^author: ".*"$', markdown, flags=re.M).group(0)
    supp = markdown[markdown.index("# Supporting information") + len("# Supporting information"):]
    return (f'---\ntitle: "Supporting information for: {title}"\n{authors}\n---\n\n'
            + supp.strip("\n") + "\n")


def figure_sources(markdown: str) -> list[tuple[int, str]]:
    """(figure number, benchmark output file stem) for each main-text figure, in order."""
    return [(int(m.group(2)), m.group(3)) for m in FIGURE.finditer(_main_part(markdown))]


def preprint(markdown: str, date: str) -> str:
    """The whole article, figures in place and supporting information included."""
    text = SUBTITLE.sub('subtitle: "Preprint, not peer reviewed. Decision-support research, '
                        'not prescribing guidance."', markdown)
    return DATE.sub(f'date: "{date}"', text)


def _bullets(markdown: str, heading: str) -> list[str]:
    return [b[2:] for b in build.section(markdown, heading).splitlines() if b.startswith("- ")]


def measures(markdown: str) -> dict:
    """The quantities the journal limits, measured on the built text, for the checklist."""
    known = _bullets(markdown, "## What is already known about this subject")
    adds = _bullets(markdown, "## What this study adds")
    return {"title_chars": len(_title(markdown)),
            "abstract_words": len(build.section(markdown, "# Abstract").split()),
            "known_bullets": len(known), "known_words": sum(len(b.split()) for b in known),
            "adds_bullets": len(adds), "adds_words": sum(len(b.split()) for b in adds)}


def abstract_plain(markdown: str) -> str:
    """The abstract without Markdown, for the bioRxiv form."""
    text = build.section(markdown, "# Abstract").strip()
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\^([^^\s]+)\^", r"^\1", text)
    return text.replace("**", "").replace("*", "")


# --- building the files (needs pandoc, python-docx, LibreOffice with its Math module for the
#     equation in the review PDF, poppler's pdftoppm, Pillow and
#     Node Playwright) ---

def _finish_docx(path: str, manuscript: bool = True) -> None:
    """A4, 2.5 cm margins, Times New Roman, page numbers; manuscripts 12 pt, double spaced and
    with continuous line numbers for reviewers; other documents 11 pt."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document(path)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12 if manuscript else 11)
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Times New Roman")
    for name in ("Body Text", "First Paragraph", "Abstract", "Bibliography"):
        if manuscript and name in [s.name for s in doc.styles]:
            doc.styles[name].paragraph_format.line_spacing = 2.0
    for table in doc.tables:   # full text width, single spaced, 9 pt, narrow cell margins
        props = table._tbl.tblPr
        width = props.find(qn("w:tblW"))
        if width is None:
            width = OxmlElement("w:tblW")
            props.append(width)
        width.set(qn("w:type"), "pct")
        width.set(qn("w:w"), "5000")
        margins = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            m = OxmlElement(f"w:{side}")
            m.set(qn("w:w"), "60")
            m.set(qn("w:type"), "dxa")
            margins.append(m)
        props.append(margins)
        # Each column gets at least its longest word (no breaks inside words; about 95 twips
        # a character at 9 pt plus the cell margins); the rest of the 16 cm text width (9072
        # twips) goes to the columns with the longest text.
        cols = list(zip(*[[c.text for c in row.cells] for row in table.rows]))
        least = [120 + 95 * (1 + max(len(w) for t in col for w in (t.split() or [""]))) for col in cols]
        longest = [max(len(t) for t in col) for col in cols]
        spare = max(0, 9072 - sum(least))
        twips = [round(lo + spare * n / sum(longest)) for lo, n in zip(least, longest)]
        for grid_col, tw in zip(table._tbl.tblGrid.findall(qn("w:gridCol")), twips):
            grid_col.set(qn("w:w"), str(tw))
        for row in table.rows:
            for cell, tw in zip(row.cells, twips):
                tc_w = cell._tc.get_or_add_tcPr().get_or_add_tcW()
                tc_w.set(qn("w:type"), "dxa")
                tc_w.set(qn("w:w"), str(tw))
        for cell in (c for row in table.rows for c in row.cells):
            for p in cell.paragraphs:
                p.paragraph_format.line_spacing = 1.0
                for run in p.runs:
                    run.font.size = Pt(9)
    for section in doc.sections:
        section.page_width, section.page_height = Cm(21.0), Cm(29.7)
        for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(section, side, Cm(2.5))
        if manuscript and section._sectPr.find(qn("w:lnNumType")) is None:
            ln = OxmlElement("w:lnNumType")
            ln.set(qn("w:countBy"), "1")
            ln.set(qn("w:restart"), "continuous")
            section._sectPr.find(qn("w:pgMar")).addnext(ln)
        para = section.footer.paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
            run = para.add_run()
            if kind:
                el = OxmlElement("w:fldChar")
                el.set(qn("w:fldCharType"), kind)
            else:
                el = OxmlElement("w:instrText")
                el.set(qn("xml:space"), "preserve")
                el.text = text
            run._r.append(el)
    doc.save(path)


def _write(path: str, text: str) -> None:
    with open(path, "w") as f:
        f.write(text)


def _documents(md: str, out_dir: str, name: str, docx: bool = True, manuscript: bool = True) -> None:
    """name.md (sources) -> out_dir/name.docx and a PDF review copy of it, or (docx=False)
    out_dir/name.pdf printed from HTML."""
    src = os.path.join(build.BUILD, "package_src")
    os.makedirs(src, exist_ok=True)
    md_path, html = os.path.join(src, f"{name}.md"), os.path.join(src, f"{name}.html")
    _write(md_path, md)
    common = ["--resource-path", build.BUILD + ":" + build.HERE, "--metadata", "lang=en",
              "--metadata", f"pagetitle={name.replace('_', ' ')}"]
    if docx:   # the review PDF is the Word file as LibreOffice lays it out
        out = os.path.join(out_dir, f"{name}.docx")
        subprocess.run(["pandoc", md_path, "-o", out, *common], check=True, cwd=build.BUILD)
        _finish_docx(out, manuscript)
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", out, "--outdir", out_dir],
                       check=True, capture_output=True)
        return
    subprocess.run(["pandoc", md_path, "-s", "-o", html, "--css", "style.css", "--embed-resources",
                    "--mathml", *common], check=True, cwd=build.BUILD)
    build.print_pdf(html, os.path.join(out_dir, f"{name}.pdf"))


def _figures(text: str) -> list[int]:
    """Figure_N.pdf (vector, copied) and Figure_N.tif (600 dpi) from the committed outputs."""
    from PIL import Image
    widths = []
    for number, stem in figure_sources(text):
        found = [os.path.join(d, f"{stem}.pdf") for d in (build.OUTPUT, build.EXT_OUTPUT)
                 if os.path.exists(os.path.join(d, f"{stem}.pdf"))]
        if not found:
            raise FileNotFoundError(f"no vector PDF of figure {number} ({stem}.pdf) in the outputs")
        src = found[0]
        base = os.path.join(SUBMISSION, f"Figure_{number}")
        shutil.copy(src, base + ".pdf")
        subprocess.run(["pdftoppm", "-tiff", "-tiffcompression", "lzw", "-r", str(TIFF_DPI),
                        "-singlefile", src, base], check=True)
        with Image.open(base + ".tif") as im:
            widths.append(im.width)
    return widths


def _commit() -> str:
    rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                         cwd=build.ROOT).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True,
                           cwd=build.ROOT).stdout.strip()
    return rev + (" (with uncommitted changes)" if dirty else "")


def main() -> None:
    build.main(pdf=True)
    with open(os.path.join(build.BUILD, "manuscript.md")) as f:
        text = f.read()
    today = datetime.date.today()
    date = f"{today.day} {today:%B %Y}"
    for d in (SUBMISSION, PREPRINT):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)

    _documents(submission_manuscript(text, date), SUBMISSION, "Manuscript")
    _documents(title_page(text), SUBMISSION, "Title_page")
    _documents(supporting_information(text), SUBMISSION, "Supporting_information", manuscript=False)
    widths = _figures(text)

    counts = build.table_and_figure_counts(text)
    nomenclature = next(line for line in text.splitlines() if line.startswith("**Nomenclature.**"))
    v = {**build.load_values(), **measures(text), "date": date, "commit": _commit(),
         "title": _title(text),
         "word_count": f"{build.word_count(text):,}", "n_tables": counts["tables"],
         "n_figures": counts["figures"], "n_supp_tables_num": counts["supp_tables"],
         "n_gtop": nomenclature.count("guidetopharmacology.org"),
         "gtop_version": build.GTOP_TERMS["version"],
         "tiff_widths": "–".join(str(w) for w in (min(widths), max(widths))),
         "abstract_plain": abstract_plain(text)}
    with open(os.path.join(build.HERE, "cover_letter.md")) as f:
        _documents(build.render(f.read(), v), SUBMISSION, "Cover_letter", manuscript=False)
    with open(os.path.join(build.HERE, "submission_checklist.md")) as f:
        _write(os.path.join(SUBMISSION, "Submission_checklist.md"), build.render(f.read(), v))

    _documents(preprint(text, date), PREPRINT, "PaedScale_preprint", docx=False)
    with open(os.path.join(build.HERE, "biorxiv_submission.md")) as f:
        _write(os.path.join(PREPRINT, "bioRxiv_submission.md"), build.render(f.read(), v))

    archive = os.path.join(build.BUILD, "PaedScale_BJCP_submission.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(os.listdir(SUBMISSION)):
            z.write(os.path.join(SUBMISSION, name), name)
    print("wrote", SUBMISSION, PREPRINT, archive)


if __name__ == "__main__":
    main()
