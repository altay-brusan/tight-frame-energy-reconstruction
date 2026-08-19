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
TITLE = conf.TITLE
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

APPENDIX_HEAD = 'Appendix A. Supplementary Material'
APPENDIX_LEAD = (
    'This appendix carries the derivations, the complete validation tables and '
    'the full bench detail that the body states and points here for proof. Its '
    'sections are numbered S1 to S5 and its equations (S1) onward, so a '
    'reference to Section S2.14 or to (S9) means the same thing here as it does '
    'in the body.')

SUPP_REF_RE = re.compile(
    r'Section (S\d+(?:\.\d+)?) of the supplementary material')


def relink_supplement_refs(body):
    """'Section S2.14 of the supplementary material' -> 'Appendix A, Section S2.14'.

    Exactly two of these exist in the draft. The count is asserted rather than
    trusted: the day a third is written, this build should stop and say so
    rather than ship one citation pointing at a document the Elsevier reader
    never receives.
    """
    body, n = SUPP_REF_RE.subn(r'Appendix A, Section \1', body)
    if n != 2:
        raise BuildError(
            'expected 2 "of the supplementary material" citations in the draft, '
            'rewrote %d -- check the draft before shipping' % n)
    return body


def append_supplement(body, supp_md=None):
    """Concatenate the supplement onto the body as Appendix A.

    preprocess() is called a second time with is_supplement=True. That flag is a
    per-call argument and its equation counter is local to the call, so the two
    numbering schemes -- 1..12 in the body, S1..S47 in the appendix -- coexist in
    one sentinel stream without either half knowing about the other. That is why
    this is a concatenation and not a rewrite.

    The supplement's own front matter is dropped: it carries a byline and a
    roadmap paragraph written for a standalone document, which read wrong once
    bound into the manuscript.
    """
    supp = Path(supp_md or conf.SUPPLEMENT)
    if not supp.is_file():
        raise BuildError('supplement not found: %s' % supp)
    _front, sbody, _eqs = b8.preprocess(supp, True)
    try:
        sbody = sbody[sbody.index('@@SHEAD1@@'):]
    except ValueError:
        raise BuildError('%s has no "## S..." heading; refusing to guess where '
                         'its front matter ends' % supp.name)
    return '%s\n\n# %s\n\n%s\n\n%s' % (
        body.rstrip(), APPENDIX_HEAD, APPENDIX_LEAD, sbody)


def render(md_name=None, *, with_supplement=True, out_dir=None):
    md = Path(md_name) if md_name else conf.current_draft()
    if not md.is_absolute():
        md = PAPER / md
    front, body, eq_numbers = b8.preprocess(md, False, venue='elsevier')


    body = relink_supplement_refs(body)
    if with_supplement:
        body = append_supplement(body)

    dest = Path(out_dir) if out_dir else OUT_DIR
    dest.mkdir(parents=True, exist_ok=True)
    tmp = SCRATCH / 'elsevier_pre.md'
    tmp.write_text(body, encoding='utf-8')
    out = dest / (conf.SLUG + '.docx')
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
    prepend(CORRESPONDING)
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

    # --- tables: legible, not IEEE -------------------------------------
    for tb in d.tables:
        # pandoc's bare docx carries no table styles, so the rules are set
        # directly rather than by naming one that does not exist
        b8.set_table_borders(tb, top='single', bottom='single', left='single',
                             right='single', insideH='single',
                             insideV='single')
        for row in tb.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.line_spacing = 1.0
                    p.paragraph_format.space_before = Pt(2)
                    p.paragraph_format.space_after = Pt(2)
                    for r in p.runs:
                        r.font.name = BODY_FONT
                        r.font.size = Pt(10)

    d.save(str(path))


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
