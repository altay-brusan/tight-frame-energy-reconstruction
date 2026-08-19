"""Build the Elsevier "Your Paper Your Way" submission copy of the draft.

    py build_elsevier.py                 # newest draft
    py build_elsevier.py draft_v11.md    # a named one

Elsevier does not publish a Word template.  For initial submission its policy
is that the manuscript may be in any consistent format, provided it is legible
and annotatable by a referee, so this build targets the layout their guide asks
for rather than a house style:

    single column, 25 mm margins, Times New Roman 12 pt, double spaced,
    continuous line numbers, figures inline at first citation,
    Arabic section numbers, numbered references.

It reuses build_ieee.preprocess so that equation numbers, figure images and
reference order are IDENTICAL to the IEEE build.  Two builds of one manuscript
that disagree on which equation is Eq. (12) would be worse than no second build
at all -- the cross-references in the prose are written against that numbering.
Only the presentation is re-done here; nothing is re-derived.
"""
import re
import subprocess
import sys
from pathlib import Path

import docx
from docx.enum.section import WD_SECTION_START
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.exceptions import InvalidSpanError
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_ieee as b8
import paper_config as conf

BuildError = conf.BuildError
PAPER = conf.PAPER
OUT_DIR = conf.ELSEVIER_DIR
SCRATCH = conf.SCRATCH

# One title for the document, the filename and the highlights header. It used to
# be three separate strings that had drifted apart.
TITLE = conf.ELS_TITLE
CORRESPONDING = conf.CORRESPONDING

BODY_FONT = 'Times New Roman'
BODY_PT = 12
TEXT_WIDTH_IN = 6.5          # 8.5 in page less two 1 in margins
FIG_WIDTH_IN = 5.8

# Headings Elsevier leaves unnumbered, in the order they must appear.  Anything
# not in this set, and reached before them, takes the next Arabic number.
UNNUMBERED = {
    'declaration of competing interest',
    'declaration of generative ai and ai-assisted technologies in the '
    'writing process',
    'funding',
    'ethics',
    'data availability',
    'acknowledgment', 'acknowledgement',
    'references',
}






def set_line_numbering(section, distance_twips=360):
    """Continuous line numbers down the whole document.

    Referees cite a manuscript by line, so this is the one item on Elsevier's
    list that is invisible in the source and fatal to omit."""
    sectPr = section._sectPr
    for old in sectPr.findall(qn('w:lnNumType')):
        sectPr.remove(old)
    ln = OxmlElement('w:lnNumType')
    ln.set(qn('w:countBy'), '1')
    ln.set(qn('w:restart'), 'continuous')
    ln.set(qn('w:distance'), str(distance_twips))
    sectPr.append(ln)


def style_body(doc):
    """Times New Roman 12 pt, double spaced, everywhere it can be reached."""
    for name in ('Normal', 'Body Text', 'First Paragraph'):
        try:
            st = doc.styles[name]
        except KeyError:
            continue
        st.font.name = BODY_FONT
        st.font.size = Pt(BODY_PT)
        rpr = st.element.get_or_add_rPr()
        rfonts = rpr.find(qn('w:rFonts'))
        if rfonts is None:
            rfonts = OxmlElement('w:rFonts')
            rpr.append(rfonts)
        for attr in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
            rfonts.set(qn(attr), BODY_FONT)
        pf = st.paragraph_format
        pf.line_spacing = 2.0
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)


def double_space(p):
    p.paragraph_format.line_spacing = 2.0
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)


def para_after(anchor, text='', bold=False, italic=False, align=None,
               spacing=2.0):
    """Insert a paragraph immediately after `anchor` and return it."""
    new_p = OxmlElement('w:p')
    anchor._p.addnext(new_p)
    p = docx.text.paragraph.Paragraph(new_p, anchor._parent)
    if text:
        r = p.add_run(text)
        r.bold = bold
        r.italic = italic
        r.font.name = BODY_FONT
        r.font.size = Pt(BODY_PT)
    if align is not None:
        p.alignment = align
    p.paragraph_format.line_spacing = spacing
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    return p


def first_body_paragraph(doc):
    for p in doc.paragraphs:
        if p.text.strip():
            return p
    return doc.paragraphs[0]


def sentinel_paragraphs(doc):
    """Every paragraph whose text opens with an @@X@@ marker, in order."""
    hits = []
    for p in doc.paragraphs:
        m = re.match(r'^@@([A-Z0-9]+)@@', p.text)
        if m:
            hits.append((p, m.group(1)))
    return hits


def clear_paragraph(p):
    for r in list(p.runs):
        r._r.getparent().remove(r._r)


def strip_marker(p):
    """Take the @@X@@ marker off the front, leaving every run behind it.

    Clearing the paragraph and retyping its text would be simpler and is what
    an earlier version did -- and it silently dropped the italics on a standard
    cited by title, and would drop inline maths out of a figure caption. The
    marker is removed character by character instead, so the formatting pandoc
    produced survives."""
    m = re.match(r'^@@[A-Z0-9]+@@ ?', p.text)
    if m:
        b8.strip_sentinel(p, m.group(0))


def prepend_run(p, text, bold=False):
    r = p.add_run(text)
    r.bold = bold
    r.font.name = BODY_FONT
    r.font.size = Pt(BODY_PT)
    first = p._p.find(qn('w:r'))
    if first is not None and first is not r._r:
        first.addprevious(r._r)
    return r


def unwrap_display_math(p):
    """Turn pandoc's block m:oMathPara into inline m:oMath in the paragraph.

    A display equation arrives as its own block, which cannot share a line with
    a number.  Unwrapping puts the maths back on the paragraph's own baseline,
    where a tab stop can carry the number out to the margin."""
    para = p._p.find(qn('m:oMathPara'))
    if para is None:
        return False
    for child in list(para):
        if child.tag == qn('m:oMath'):
            para.addprevious(child)
    para.getparent().remove(para)
    return True


# --------------------------------------------------- front-matter swaps ---

def build_highlights(out_dir=None):
    HIGHLIGHTS = conf.read_highlights()
    """The separate Highlights file Editorial Manager asks for at submission.

    Not part of the manuscript, so it is its own document.  The 85-character
    limit is checked here rather than trusted, because it is enforced by
    truncation at the other end."""
    over = [h for h in HIGHLIGHTS if len(h) > 85]
    if over:
        raise SystemExit('highlight over 85 characters: %r (%d)'
                         % (over[0], len(over[0])))
    if not 3 <= len(HIGHLIGHTS) <= 5:
        raise SystemExit('%d highlights; this venue takes 3 to 5'
                         % len(HIGHLIGHTS))
    dest = Path(out_dir) if out_dir else OUT_DIR
    dest.mkdir(parents=True, exist_ok=True)
    d = docx.Document()
    style_body(d)
    for sec in d.sections:
        sec.left_margin = sec.right_margin = Inches(1.0)
        sec.top_margin = sec.bottom_margin = Inches(1.0)
    for text, bold in (('Highlights', True), (TITLE, False)):
        p = d.add_paragraph()
        r = p.add_run(text)
        r.bold = bold
        r.font.name = BODY_FONT
        r.font.size = Pt(BODY_PT)
        double_space(p)
    d.add_paragraph()
    for text in HIGHLIGHTS:
        p = d.add_paragraph()
        r = p.add_run('• ' + text)
        r.font.name = BODY_FONT
        r.font.size = Pt(BODY_PT)
        p.paragraph_format.left_indent = Inches(0.3)
        p.paragraph_format.first_line_indent = Inches(-0.3)
        double_space(p)
    out = dest / conf.HIGHLIGHTS.name
    d.save(str(out))
    print('BUILT %s (%d bullets, longest %d characters)'
          % (out.name, len(HIGHLIGHTS), max(len(x) for x in HIGHLIGHTS)))
    return out


# ------------------------------------------------------------- the build ---

# The supplement is NOT bound into this manuscript. It was appended here as
# "Appendix A. Supplementary Material" until 19 Aug 2026, and the body carried
# two "Section S2.14 of the supplementary material" citations that this build
# rewrote into "Appendix A, Section S2.14". Both are gone. The supplement is now
# a standalone document that the paper neither contains nor refers to, built by
# its own publish.py step into paper/supplement/. Nothing below reads it.


def render(md_name=None, *, out_dir=None):
    md = Path(md_name) if md_name else conf.current_draft()
    if not md.is_absolute():
        md = PAPER / md
    front, body, eq_numbers = b8.preprocess(md, False, venue='elsevier')

    body, n_refs = relabel_section_refs(body, section_roman_map(md))
    if n_refs:
        print('   relabelled %d Roman section reference(s) to Arabic' % n_refs)

    dest = Path(out_dir) if out_dir else OUT_DIR
    dest.mkdir(parents=True, exist_ok=True)
    tmp = SCRATCH / 'elsevier_pre.md'
    tmp.write_text(body, encoding='utf-8')
    out = dest / (conf.ELS_SLUG + '.docx')
    if not conf.is_writable(out):
        raise BuildError('%s is open in Word -- close it and run again' % out)
    if out.exists():
        out.unlink()

    cmd = [b8.PANDOC, str(tmp), '-f',
           'markdown+pipe_tables+tex_math_dollars', '-t', 'docx',
           '-o', str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print('PANDOC FAIL', r.stderr[:2000])
        return None

    postprocess(out, front)
    print('BUILT %s' % out)
    return out


def postprocess(path, front):
    d = docx.Document(str(path))

    # --- page, font, line numbers -------------------------------------
    for sec in d.sections:
        sec.left_margin = sec.right_margin = Inches(1.0)
        sec.top_margin = sec.bottom_margin = Inches(1.0)
        set_line_numbering(sec)
    style_body(d)

    # --- front matter -------------------------------------------------
    anchor = first_body_paragraph(d)          # the abstract, first thing left
    head = para_after(anchor, '')             # placeholder we fill backwards
    head._p.getparent().remove(head._p)

    def prepend(text, **kw):
        """Put a paragraph at the very top, above everything already there."""
        new_p = OxmlElement('w:p')
        d.element.body.insert(0, new_p)
        p = docx.text.paragraph.Paragraph(new_p, d)
        r = p.add_run(text)
        r.font.name = BODY_FONT
        r.bold = kw.get('bold', False)
        r.font.size = Pt(kw.get('size', BODY_PT))
        p.alignment = kw.get('align', WD_ALIGN_PARAGRAPH.LEFT)
        double_space(p)
        return p

    # built bottom-up, so the reading order is the reverse of these calls
    prepend('')
    prepend('Abstract', bold=True)
    prepend('')
    # NOT prepended here. The draft carries its own corresponding-author line
    # inside the #ELSEVIER block, and CLAUDE.md keeps manuscript content out of
    # the build scripts, so emitting it here too printed the line twice.
    prepend(front.get('affil', ''))
    prepend(front.get('authors', ''))
    prepend(TITLE, bold=True, size=14)

    # --- sentinels ----------------------------------------------------
    section_no = 0
    ref_no = 0
    for p, kind in sentinel_paragraphs(d):
        txt = re.sub(r'^@@[A-Z0-9]+@@', '', p.text)
        if kind == 'IMG':
            clear_paragraph(p)
            img = Path(txt)
            if img.exists():
                p.add_run().add_picture(str(img), width=Inches(FIG_WIDTH_IN))
            else:
                p.add_run('[MISSING IMAGE %s]' % img.name)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.line_spacing = 1.0
            continue
        if kind in ('FIGCAP', 'TBLT'):
            strip_marker(p)
            for r in p.runs:
                r.font.name = BODY_FONT
                r.font.size = Pt(BODY_PT - 1)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.line_spacing = 1.0
            p.paragraph_format.space_after = Pt(12)
            continue
        if kind == 'INDEX':
            strip_marker(p)
            for r in p.runs:
                r.font.name = BODY_FONT
                r.font.size = Pt(BODY_PT)
            prepend_run(p, 'Keywords: ', bold=True)
            double_space(p)
            continue
        if kind == 'REF':
            ref_no += 1
            strip_marker(p)
            for r in p.runs:
                r.font.name = BODY_FONT
                r.font.size = Pt(BODY_PT)
            prepend_run(p, '[%d] ' % ref_no)
            p.paragraph_format.left_indent = Inches(0.4)
            p.paragraph_format.first_line_indent = Inches(-0.4)
            double_space(p)
            continue
        if kind == 'REFHEAD':
            strip_marker(p)
            for r in p.runs:
                r.bold = True
                r.font.name = BODY_FONT
                r.font.size = Pt(BODY_PT)
            double_space(p)
            continue
        if kind == 'EQN':
            number_equation(d, p, txt)
            continue
        # anything else: drop the marker, keep the words
        clear_paragraph(p)
        p.add_run(txt)

    # --- section numbers ----------------------------------------------
    for p in d.paragraphs:
        if not p.style.name.startswith('Heading'):
            continue
        t = p.text.strip()
        if not t:
            continue
        # the declarations and the back matter are headings too, and take the
        # same face; they simply do not take a number
        numberable = t.lower() not in UNNUMBERED and not re.match(r'^\d+\.', t)
        if numberable:
            section_no += 1
            if p.runs:
                p.runs[0].text = '%d. %s' % (section_no, p.runs[0].text)
        for r in p.runs:
            r.font.name = BODY_FONT
            r.font.size = Pt(BODY_PT)
            r.bold = True
            r.font.color.rgb = RGBColor(0, 0, 0)
        double_space(p)

    # The text column, in twips, read off the section. pandoc leaves page_width
    # unset on the section it emits, so Letter is the stated fallback rather than
    # a crash or a silently wrong grid.
    _sec = d.sections[0]
    _pw = _sec.page_width if _sec.page_width is not None else Inches(8.5)
    _lm = _sec.left_margin if _sec.left_margin is not None else Inches(1.0)
    _rm = _sec.right_margin if _sec.right_margin is not None else Inches(1.0)
    text_twips = int((_pw - _lm - _rm) / 635)

    # --- tables: legible, not IEEE -------------------------------------
    #
    # Three defects were shipping in the built PDF before 19 Aug 2026, all in
    # this loop's absence rather than in the markdown:
    #
    #   * Table II tore across a page break IN THE MIDDLE OF A ROW, cutting
    #     "NUCLEO-" from "WB55RG" and "99.2 ohm," from "measured". Word splits
    #     rows unless told not to, and the document carried no cantSplit at all.
    #   * Table IV lost its units row across a break, leaving a page of
    #     unlabelled numeric columns. Pandoc marks only row 0 as a repeating
    #     header; in this manuscript the units are a second header row.
    #   * The spanning group labels printed as blank boxes, because a markdown
    #     pipe table writes a span as empty trailing cells and pandoc cannot
    #     express the merge.
    for tb in d.tables:
        # pandoc's bare docx carries no table styles, so the rules are set
        # directly rather than by naming one that does not exist
        # Booktabs, which is what the target journal prints: outer rules and one
        # rule under the header, no verticals anywhere. A full grid is the IEEE
        # house style and stays in that build.
        b8.set_table_borders(tb, top='single', bottom='single', left='none',
                             right='none', insideH='none', insideV='none')

        # Never wider than the text block. Measured at x = 66.1-546.0 pt against
        # a 72-540 text column before this was set.
        set_table_width_full(tb, text_twips)

        rows = tb.rows
        last_header = -1
        for i, row in enumerate(rows):
            keep_row_whole(row)
            # Row 0 is pandoc's header. A following row whose first cell is
            # empty is this manuscript's units row -- a second header line, not
            # data -- so it must repeat across a page break with the first.
            if i == 0 or (i == 1 and not row.cells[0].text.strip()):
                repeat_as_header(row)
                last_header = i

        if last_header >= 0:
            rule_under_header(rows[last_header])
        if len(rows):
            merge_spanning_header_cells(rows[0])

        for row in rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.line_spacing = 1.0
                    p.paragraph_format.space_before = Pt(2)
                    p.paragraph_format.space_after = Pt(2)
                    for r in p.runs:
                        r.font.name = BODY_FONT
                        r.font.size = Pt(10)

    n_tbl = relabel_tables(d)
    print('   tables: %d label(s) and reference(s) set to Arabic' % n_tbl)
    n_gap = b8.space_around_floats(d)
    print('   spacing: %d blank line(s) opened around figures and tables' % n_gap)
    d.save(str(path))



# ------------------------------------------------------- table integrity ---
#
# python-docx exposes none of these, so they are written against the XML. Each
# is one element in the row or table properties; the verbose part is only
# finding or creating the properties element to hang it on.

def _pr(el, tag):
    """The properties child of `el`, created in the right position if absent."""
    pr = el.find(qn(tag))
    if pr is None:
        pr = OxmlElement(tag)
        el.insert(0, pr)
    return pr


def keep_row_whole(row):
    """w:cantSplit -- do not break this row across a page."""
    trPr = _pr(row._tr, 'w:trPr')
    if trPr.find(qn('w:cantSplit')) is None:
        trPr.append(OxmlElement('w:cantSplit'))


def repeat_as_header(row):
    """w:tblHeader -- repeat this row at the top of each page the table spans."""
    trPr = _pr(row._tr, 'w:trPr')
    if trPr.find(qn('w:tblHeader')) is None:
        trPr.append(OxmlElement('w:tblHeader'))


def set_table_width_full(tb, twips):
    """Hold the table to the text column instead of letting it overhang.

    Pandoc writes a column grid whose widths sum past the text block, so the
    tables ran to x = 546 pt against a column ending at 540. A percentage width
    does not fix that on its own -- Word honours the grid under autofit -- so the
    grid itself is rescaled and the layout pinned to it.
    """
    cols = tb._tbl.findall('.//' + qn('w:gridCol'))
    total = sum(int(c.get(qn('w:w')) or 0) for c in cols)
    if not cols or total <= 0 or total <= twips:
        return          # already inside the column; stretching it would only
                        # widen a narrow table and cost it a page break
    tb.autofit = False
    tblPr = _pr(tb._tbl, 'w:tblPr')

    layout = tblPr.find(qn('w:tblLayout'))
    if layout is None:
        layout = OxmlElement('w:tblLayout')
        tblPr.append(layout)
    layout.set(qn('w:type'), 'fixed')

    w = tblPr.find(qn('w:tblW'))
    if w is None:
        w = OxmlElement('w:tblW')
        tblPr.append(w)
    w.set(qn('w:type'), 'dxa')
    w.set(qn('w:w'), str(twips))

    scale = twips / total
    running = 0
    for i, c in enumerate(cols):
        got = int(int(c.get(qn('w:w'))) * scale) if i < len(cols) - 1 else twips - running
        c.set(qn('w:w'), str(got))
        running += got


def merge_spanning_header_cells(row):
    """Merge a group label forward over the empty cells that follow it.

    `| Codec | Cortex-M4F, hardware FPU | | Cortex-M3, no FPU | |` is a markdown
    pipe table's only way of writing a span. Pandoc emits the empty cells
    literally, so the built table showed blank boxes where a reader expects the
    group heading to run across its columns.
    """
    texts = [c.text.strip() for c in row.cells]
    spans, i = [], 0
    while i < len(texts):
        if texts[i]:
            j = i + 1
            while j < len(texts) and not texts[j]:
                j += 1
            if j - i > 1:
                spans.append((i, j - 1))
            i = j
        else:
            i += 1
    # applied after the scan, because merging renumbers row.cells underneath it
    for a, b in reversed(spans):
        try:
            row.cells[a].merge(row.cells[b])
        except (InvalidSpanError, ValueError):
            pass                     # already merged, or not rectangular



def rule_under_header(row):
    """One single rule beneath the last header row -- the booktabs mid-rule."""
    for cell in row.cells:
        tcPr = _pr(cell._tc, 'w:tcPr')
        borders = tcPr.find(qn('w:tcBorders'))
        if borders is None:
            borders = OxmlElement('w:tcBorders')
            tcPr.append(borders)
        b = borders.find(qn('w:bottom'))
        if b is None:
            b = OxmlElement('w:bottom')
            borders.append(b)
        b.set(qn('w:val'), 'single')
        b.set(qn('w:sz'), '6')
        b.set(qn('w:color'), '000000')


TABLE_ROMAN = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6,
               'VII': 7, 'VIII': 8, 'IX': 9, 'X': 10}


def relabel_tables(doc):
    """'TABLE III.' -> 'Table 3', in captions and in every in-text reference.

    The draft numbers tables in Roman and upper-cases the label because that is
    what IEEE prints. This journal's own articles print "Table 1" in sentence
    case, and this document already renumbers its sections to Arabic, so leaving
    the tables Roman made one document carry two numbering systems.
    """
    def fix(m):
        n = TABLE_ROMAN.get(m.group(2).upper())
        return m.group(0) if n is None else ('%s %d' % (m.group(1).capitalize(), n))

    pat = re.compile(r'\b(TABLE|Table)\s+([IVX]+)\b')
    n_fixed = 0
    for p in doc.paragraphs:
        for r in p.runs:
            if 'able' in r.text or 'ABLE' in r.text:
                new = pat.sub(fix, r.text)
                if new != r.text:
                    r.text = new
                    n_fixed += 1
        # A caption arrives split across runs -- "TABLE", " ", "III." -- so the
        # run-level pass above cannot see it. Those paragraphs carry uniform
        # formatting, so the whole caption is collapsed into its first run.
        whole = p.text
        if pat.search(whole):
            fixed = pat.sub(fix, whole)
            if fixed != whole:
                runs = list(p.runs)
                if runs:
                    runs[0].text = fixed
                    for r in runs[1:]:
                        r.text = ''
                    n_fixed += 1
    for tb in doc.tables:
        for row in tb.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    for r in p.runs:
                        new = pat.sub(fix, r.text)
                        if new != r.text:
                            r.text = new
                            n_fixed += 1
    return n_fixed


def section_roman_map(md_path):
    """{'I': 1, 'II': 2, ...} from the draft's own H2 order.

    The draft numbers its sections in Roman because that is what IEEE prints;
    this build renumbers the headings Arabic. The k-th numbered H2 becomes
    section k, which is exactly the counter postprocess() applies, so the map is
    read off the source rather than guessed.
    """
    out, k = {}, 0
    for line in Path(md_path).read_text(encoding='utf-8').splitlines():
        m = re.match(r'^##\s+([IVXLC]+)\.\s', line)
        if m:
            k += 1
            out[m.group(1)] = k
    return out


def relabel_section_refs(text, roman_to_arabic):
    """'the enumeration of Section IV' -> 'Section 4', to match the headings.

    Until 19 Aug 2026 the Elsevier PDF cited "Section IV" and "Section III" in a
    document whose sections are numbered 1 to 6, because the heading pass
    renumbered and the prose was left alone. An unknown numeral is left as it
    stands rather than guessed at.
    """
    if not roman_to_arabic:
        return text, 0
    n = [0]

    def sub(m):
        got = roman_to_arabic.get(m.group(1))
        if got is None:
            return m.group(0)
        n[0] += 1
        return 'Section %d' % got

    return re.sub(r'\bSection\s+([IVXLC]+)\b', sub, text), n[0]


def number_equation(doc, marker_p, number):
    """Put '(n)' at the right margin of the equation after this marker."""
    el = marker_p._p.getnext()
    while el is not None and el.tag != qn('w:p'):
        el = el.getnext()
    marker_p._p.getparent().remove(marker_p._p)
    if el is None:
        print('   ! equation (%s) had no equation after it' % number)
        return
    p = docx.text.paragraph.Paragraph(el, doc.element.body)
    unwrap_display_math(p)
    pf = p.paragraph_format
    pf.line_spacing = 1.0
    pf.space_before = Pt(6)
    pf.space_after = Pt(6)
    pf.tab_stops.add_tab_stop(Inches(TEXT_WIDTH_IN / 2),
                              WD_TAB_ALIGNMENT.CENTER)
    pf.tab_stops.add_tab_stop(Inches(TEXT_WIDTH_IN), WD_TAB_ALIGNMENT.RIGHT)
    lead = p.add_run()
    lead._r.addprevious(OxmlElement('w:r'))
    tab_run = p.add_run()
    tab_run._r.append(OxmlElement('w:tab'))
    num = p.add_run('(%s)' % number)
    num.font.name = BODY_FONT
    num.font.size = Pt(BODY_PT)
    # a leading tab centres the maths between the two stops
    head = OxmlElement('w:r')
    head.append(OxmlElement('w:tab'))
    p._p.insert(1 if p._p.find(qn('w:pPr')) is not None else 0, head)


if __name__ == '__main__':
    named = [a for a in sys.argv[1:] if a.endswith('.md')]
    try:
        render(named[0] if named else None)
        build_highlights()
    except BuildError as e:
        sys.exit(chr(10) + 'BUILD FAILED: %s' % e)
