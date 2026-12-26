"""Build IEEE-shaped docx from draft_v8.md / supplement_v8.md via pandoc + python-docx.

Build layer only -- this script never edits the markdown sources.

Author requirements implemented here
------------------------------------
R1  Display equations are real equations, numbered IEEE-style.  Display math
    written as ``$$ ... $$`` is emitted by pandoc as native OMML; each display
    equation paragraph is then relocated into the left cell of a 1x2 borderless
    table whose right cell carries the number "(n)" hard against the column
    edge.  Legacy plain-text indented equations are wrapped the same way so the
    numbering is right even if the text layer has not been converted yet.
    Inline ``$...$`` stays inline OMML.

R2  Figures appear before -- not after -- the paragraph that first refers to
    them.  Each image+caption block is moved to immediately before its first
    textual "Fig. N" mention.  Sub-panel references are normalised to "Fig. 2(a)".

R3  Content tables get IEEE rules: one above the header, one below the header,
    one at the foot, no verticals, no interior horizontals.  Header row bold.
    Caption sits above the table, centred, "TABLE N" on its own line.

Usage:  py -3 build_ieee.py [--no-verify]
"""
import re, sys, io, os, subprocess, shutil, tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')


sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_config as conf          # noqa: E402  every path and name lives there
BuildError = conf.BuildError

# Module-level aliases kept because build_elsevier.py reads b8.PAPER, b8.SCRATCH
# and b8.PANDOC off this module. Renaming them would break that import.
PAPER = conf.PAPER
if not PAPER.is_dir():
    raise BuildError(
        "manuscript directory not found: %s\n"
        "This script builds the .docx from the paper sources, which are not part\n"
        "of the measurement artifact. Set TIGHT_FRAME_PAPER to your paper tree."
        % PAPER)
TPL = conf.IEEE_TEMPLATE
RUNNING_HEAD = conf.RUNNING_HEAD
PANDOC = conf.PANDOC
SCRATCH = conf.SCRATCH
SCRATCH.mkdir(parents=True, exist_ok=True)

import docx
from docx.shared import Inches, Pt, Emu
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn, nsdecls
from docx.oxml import OxmlElement, parse_xml

COL_W = Inches(3.40)      # image width inside the 3.50 in column
FULL_W = Inches(7.20)     # full text width

# true single-column width from the template section: (12240-936-936-288)/2
COL_TWIPS = 5040
FULL_TWIPS = 10368        # full text width, 12240 - 936 - 936
EQ_NUM_TWIPS = 520        # minimum width of the number cell

RULE_SZ = 8               # eighths of a point -> 1.0 pt IEEE rule

# figure number -> list of image paths (stacked panels)
FIGMAP = {
    # Fig. 1 is the CONVENTIONAL pipeline, added so the contribution is read
    # against the arrangement it replaces; everything below it shifted by one.
    1: [conf.FIGURES / 'F1_conventional.png'],
    2: [conf.FIGURES / 'F2_system.png'],
    3: [conf.FIGURES / 'frame_matrix.png',
        conf.FIGURES / 'subframe_erasure.png'],
    # packetisation now carries panel (b), the byte layout of one packet
    4: [conf.FIGURES / 'packetisation.png'],
    5: [conf.FIGURES / 'error_vs_survivors.png'],
    # 6 and 7 were one figure carrying all ten families until 19 Aug 2026. They
    # answer two different questions -- does the law survive contact with signal
    # statistics, and what does a real machine give -- and only the IEEE page
    # limit ever fused them. make_family_figure.py renders both from the same
    # JSONs, so they cannot drift apart in axes or scaling.
    6: [conf.FIGURES / 'error_vs_survivors_synthetic.png'],
    7: [conf.FIGURES / 'error_vs_survivors_bearing.png'],
    8: [conf.FIGURES / 'F7_encoder_energy.png'],
    9: [conf.FIGURES / 'F8_ackwait_arms.png'],
    # the frame against the repetition code as the block turns impulsive;
    # rendered by results/estimator-validation/make_concentration_figure.py
    10: [conf.FIGURES / 'error_vs_kurtosis.png'],
    # block shape, packet energy shares and loss patterns in one figure;
    # rendered by results/estimator-validation/make_block_shape_figure.py
    11: [conf.FIGURES / 'block_shape_and_loss.png'],
    12: [conf.FIGURES / 'code_mechanisms.png'],
    13: [conf.FIGURES / 'code_packet_shares.png'],
}

# The IEEE venue carries a hard 8-page limit and no supplement of its own, so it
# fuses the two pipeline diagrams into one two-panel before/after figure; the
# three figures whose results are #ELSEVIER never reach it at all. Keys here are
# the numbers AFTER renumber_figures() has run, which is why they are
# contiguous: the draft still writes Fig. 1, 3, 4, 5, 6 and 7, and the
# renumberer closes the gap the fused caption leaves. Every path is one FIGMAP
# already names, so no figure is rendered for one venue only and the two builds
# cannot drift apart in what they show.
FIGMAP_VENUE = {
    'ieee': {
        # the two pipeline diagrams left this venue on 25 Dec 2026; the
        # opening figure now shows block shape and loss patterns, and its
        # panel labels are drawn by the figure script
        1: [conf.FIGURES / 'block_shape_and_loss.png'],
        # how the two codes distribute a block with a peak; same script
        2: [conf.FIGURES / 'code_mechanisms.png'],
        3: [conf.FIGURES / 'code_packet_shares.png'],
        4: [conf.FIGURES / 'error_vs_survivors.png'],
        # the synthetic-family panel left this venue on 24 Dec 2026 to make
        # room for the kurtosis figure inside ten pages; its numbers stay in
        # the text and the other venue still prints it
        5: [conf.FIGURES / 'error_vs_survivors_bearing.png'],
        6: [conf.FIGURES / 'error_vs_kurtosis.png'],
    },
}

# The Elsevier text carries the first nine captions only; slots 10 and 11 exist
# for the IEEE venue, and a map with more slots than captions is refused below.
FIGMAP_VENUE['elsevier'] = {k: FIGMAP[k] for k in range(1, 10)}

# Panel labels drawn by the build rather than by the figure scripts, because the
# panels of a fused figure are separate numbered figures in the other venue,
# where an "(a)" baked into the image would be wrong. Keys are venue and the
# RENUMBERED figure number, values one label per stacked panel.
PANEL_LABELS_VENUE = {
    'ieee': {},
}


def figmap_for(venue):
    """The figure -> image map this venue uses, defaulting to the shared one."""
    return FIGMAP_VENUE.get(venue or '', FIGMAP)


def panels_for(venue):
    """The figure -> panel-label map this venue uses; empty for most venues."""
    return PANEL_LABELS_VENUE.get(venue or '', {})


ROMAN = re.compile(r'^(?:[IVXLC]+|S\d+(?:\.\d+)?)\.\s+')

# ---------------------------------------------------------------- helpers ---


def renumber_references(src, where=''):
    """Renumber [n] per venue in citation order, dropping uncited entries.

    Called after the venue conditionals are applied, so each build sees only the
    citations it actually prints. Returns (text, kept, dropped).

    The reference list is recognised by entries that begin a line with "[n] ";
    citations are the same token inline. An entry nothing cites is removed, which
    is how "drop the references we do not compare against" is done -- delete the
    citation and the entry goes with it.
    """
    head, sep, tail = src.partition('## References')
    if not sep:
        return src, 0, 0

    entries, order = {}, []
    for m in re.finditer(r'^\[(\d+)\]\s+(.*)$', tail, re.M):
        entries[int(m.group(1))] = m.group(2).rstrip()

    seen = []
    for m in re.finditer(r'\[(\d+)\]', head):
        n = int(m.group(1))
        if n in entries and n not in seen:
            seen.append(n)

    missing = sorted({int(m.group(1)) for m in re.finditer(r'\[(\d+)\]', head)}
                     - set(entries))
    if missing:
        raise BuildError('%s cites %s with no matching reference entry'
                         % (where, ', '.join('[%d]' % n for n in missing)))

    remap = {old: i + 1 for i, old in enumerate(seen)}
    head = re.sub(r'\[(\d+)\]',
                  lambda m: '[%d]' % remap[int(m.group(1))]
                  if int(m.group(1)) in remap else m.group(0), head)

    lines = ['[%d] %s' % (remap[old], entries[old]) for old in seen]
    body = '\n\n'.join(lines)
    # keep whatever followed the list (highlights block and the like)
    rest = ''
    m_end = re.search(r'^(<!--|##)\s', tail[tail.rfind('\n[') if '\n[' in tail else 0:], re.M)
    trailing = re.split(r'\n(?=<!--\s*#HIGHLIGHTS)', tail, maxsplit=1)
    if len(trailing) == 2:
        rest = '\n' + trailing[1]
    return head + sep + '\n\n' + body + '\n' + rest, len(seen), len(entries) - len(seen)


def renumber_figures(src, where=''):
    """Renumber Fig. N per venue in caption order, and every mention with it.

    The same job renumber_references does for citations, and for the same
    reason: a venue that drops or fuses a caption must not print Fig. 1, 3, 4
    with a hole where Fig. 2 was. Captions are the authority -- the order in
    which "**Fig. N.**" lines survive the venue filter fixes the new numbering --
    and every "Fig. N" or "Figs. N and M" in the body follows.

    Elsevier keeps all nine captions in order, so its map is the identity and
    its document comes out byte-for-byte unchanged. Returns (text, remap).

    A mention of a figure whose caption this venue does not carry is a dangling
    reference and raises, which is the whole point of doing this in the build
    rather than by hand in the draft.
    """
    order = [int(m.group(1))
             for m in re.finditer(r'^\*\*Fig\.\s*(\d+)\.', src, re.M)]
    remap = {old: i + 1 for i, old in enumerate(order)}

    cited = {int(m.group(1)) for m in re.finditer(r'\bFigs?\.\s*(\d+)', src)}
    cited |= {int(m.group(2))
              for m in re.finditer(r'\bFigs\.\s*(\d+)\s+and\s+(\d+)', src)}
    missing = sorted(cited - set(remap))
    if missing:
        raise BuildError('%s mentions %s with no caption in this venue'
                         % (where, ', '.join('Fig. %d' % n for n in missing)))

    if all(k == v for k, v in remap.items()):
        return src, remap

    # Two numbers first: "Figs. 6 and 7" would otherwise have only its first
    # number rewritten. Both passes read the ORIGINAL numbers, and the sentinel
    # keeps a rewritten number from being rewritten again by the second pass.
    def two(m):
        return 'Figs. \x00%d and \x00%d' % (remap[int(m.group(1))],
                                            remap[int(m.group(2))])

    src = re.sub(r'\bFigs\.\s*(\d+)\s+and\s+(\d+)', two, src)
    src = re.sub(r'\b(Figs?\.)\s*(\d+)',
                 lambda m: '%s \x00%d' % (m.group(1), remap[int(m.group(2))]),
                 src)
    src = re.sub(r'^\*\*Fig\.\s*\x00(\d+)\.', r'**Fig. \1.', src, flags=re.M)
    return src.replace('\x00', ''), remap


def normalise_panel_refs(text):
    """'Fig. 2a', 'Fig. 2 (a)', 'Fig.2(a)' -> 'Fig. 2(a)'.  Also Figs. -> Fig."""
    text = re.sub(r'\bFig\.?\s*(\d+)\s*\(\s*([a-d])\s*\)', r'Fig. \1(\2)', text)
    text = re.sub(r'\bFig\.?\s*(\d+)([a-d])\b', r'Fig. \1(\2)', text)
    return text


def strip_eq_number(body):
    """Pull a trailing equation number out of a LaTeX display body.

    Returns (body_without_number, number_or_None).  Only forms that are
    unambiguously a tag are stripped -- \\tag{n}, or a number in parentheses
    separated from the maths by an explicit spacing command.
    """
    m = re.search(r'\\tag\*?\{\s*\(?\s*([0-9]+|S[0-9.]+)\s*\)?\s*\}', body)
    if m:
        return (body[:m.start()] + body[m.end():]).strip(), m.group(1)
    m = re.search(r'(?:\\qquad|\\quad|\\hfill|\\;|\\:|\\,)\s*\(\s*([0-9]+|S[0-9.]+)\s*\)\s*$', body)
    if m:
        return body[:m.start()].rstrip(), m.group(1)
    return body, None


# ------------------------------------------------------------ preprocess ---

def preprocess(md_path, is_supplement, venue=None):
    src = md_path.read_text(encoding='utf-8')
    # One draft, two venues: keep the blocks this one owns and drop the rest.
    # See the venue-conditional section of paper_config.
    if venue:
        src = conf.apply_venue_tags(src, venue, md_path.name)
    else:
        bad = conf.check_venue_tags(src, md_path.name)
        if bad:
            raise BuildError('venue conditionals are malformed:'
                             + chr(10) + '  ' + (chr(10) + '  ').join(bad))
    src = normalise_panel_refs(src)
    figmap = figmap_for(venue)
    panels = panels_for(venue)
    if not is_supplement:
        src, kept, dropped = renumber_references(src, md_path.name)
        print('   references: %d kept, %d dropped as uncited' % (kept, dropped))
        src, fig_remap = renumber_figures(src, md_path.name)
        moved = {k: v for k, v in fig_remap.items() if k != v}
        print('   figures: %d in this venue%s'
              % (len(fig_remap),
                 '' if not moved else ', renumbered '
                 + ', '.join('%d->%d' % kv for kv in sorted(moved.items()))))
        # The images are looked up by the RENUMBERED caption number, so a map
        # carrying more slots than the venue has captions never consults its
        # tail, and the captions that do exist are filled from the wrong end of
        # the list. That is a silent failure and it shipped once, on 20 Aug
        # 2026. renumber_figures already raises on the mirror case, a mention
        # with no caption; this is that guard's other half.
        caps, slots = set(fig_remap.values()), set(figmap)
        if caps != slots:
            raise BuildError(
                '%s: the %s figure map does not match this venue. '
                '%d captions %s against %d image slots %s'
                % (md_path.name, venue or 'default', len(caps), sorted(caps),
                   len(slots), sorted(slots)))
    lines = src.split('\n')
    out = []
    i = 0
    front = {}
    in_table = False
    want_abstract = False     # set by the Abstract heading, cleared by the
                              # paragraph underneath it
    eq_seq = 0
    eq_numbers = []           # (displayed_number, source_number_or_None, kind)

    def eq_label(src_num):
        nonlocal eq_seq
        eq_seq += 1
        if src_num:
            return src_num
        return ('S%d' % eq_seq) if is_supplement else str(eq_seq)

    # --- front matter -------------------------------------------------
    if not is_supplement:
        front['title'] = lines[0].lstrip('# ').strip()
        i = 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        front['authors'] = lines[i].strip(); i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        front['affil'] = lines[i].strip(); i += 1
    else:
        front['title'] = lines[0].lstrip('# ').strip()
        i = 1

    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()

        # ---- display maths: $$ ... $$ (single line or fenced) ---------
        if s.startswith('$$'):
            if s.endswith('$$') and len(s) > 4:          # one-liner
                body = s[2:-2]
                trailing = ''
                block_end = i
            else:                                        # fenced
                buf = [s[2:]]
                j = i + 1
                while j < n and '$$' not in lines[j]:
                    buf.append(lines[j]); j += 1
                if j < n:
                    tail = lines[j]
                    buf.append(tail[:tail.index('$$')])
                    trailing = tail[tail.index('$$') + 2:].strip()
                else:
                    trailing = ''
                body = '\n'.join(buf)
                block_end = min(j, n - 1)
            # number may sit after the closing $$ on the same line
            src_num = None
            mt = re.match(r'^\(?\s*([0-9]+|S[0-9.]+)\s*\)?$', trailing) if trailing else None
            if mt:
                src_num = mt.group(1)
            body, tag_num = strip_eq_number(body)
            src_num = src_num or tag_num
            label = eq_label(src_num)
            eq_numbers.append((label, src_num, 'omml'))
            out.append('')
            out.append('@@EQN@@' + label)
            out.append('')
            out.append('$$' + body.strip() + '$$')
            out.append('')
            i = block_end + 1
            continue

        if s == '---':
            i += 1; continue
        if s.startswith('|'):
            out.append(s); in_table = True; i += 1; continue
        if in_table and not s:
            in_table = False
        if not s:
            out.append(''); i += 1; continue

        # headings
        m = re.match(r'^(#{1,6})\s+(.*)$', s)
        if m:
            lvl, txt = len(m.group(1)), m.group(2).strip()
            if txt.lower() == 'abstract':
                # The heading is dropped because IEEE prints no Abstract
                # heading: it prints the word as a bold lead-in on the
                # paragraph itself.  Which paragraph that is gets settled
                # here, by position, while the heading is still in view.
                want_abstract = not is_supplement
                out.append('@@SKIP@@'); i += 1; continue
            if txt.lower() == 'references':
                out.append(''); out.append('@@REFHEAD@@References'); out.append('')
                i += 1; continue
            # IEEE leaves the acknowledgment unnumbered, like the references,
            # so it takes the same heading style rather than a Roman numeral.
            if txt.lower().rstrip('s') in ('acknowledgment', 'acknowledgement'):
                out.append(''); out.append('@@REFHEAD@@' + txt); out.append('')
                i += 1; continue
            if is_supplement:
                tag = '@@SHEAD1@@' if lvl == 2 else '@@SHEAD2@@'
                out.append(''); out.append(tag + txt); out.append('')
                i += 1; continue
            txt_nonum = ROMAN.sub('', txt)
            out.append(''); out.append('# ' + txt_nonum); out.append('')
            i += 1; continue

        # The abstract itself: the first ordinary paragraph after the
        # heading that was just dropped, in whichever venue arm the filter
        # left behind.  Marking it by position keeps the manuscript's own
        # sentences out of this file, which CLAUDE.md requires and which a
        # wording match cannot honour -- the wording this branch replaces
        # went stale at draft_v19 and the label stopped being printed with
        # nothing anywhere to say so.
        if want_abstract and not s.startswith(('**', '|', '@@', '$$', '>')):
            out.append('@@ABSTRACT@@' + s)
            want_abstract = False
            i += 1; continue

        # abstract / index terms
        if s.startswith('**Index Terms**'):
            b = re.sub(r'^\*\*Index Terms\*\*\s*[-\u2013\u2014]?\s*', '', s)
            out.append(''); out.append('@@INDEX@@' + b); out.append('')
            i += 1; continue

        # figure caption
        if s.startswith('**Fig.'):
            fn = int(re.match(r'\*\*Fig\.\s*(\d+)', s).group(1))
            out.append('')
            labels = panels.get(fn, [])
            for j, p in enumerate(figmap.get(fn, [])):
                if p.exists():
                    lab = labels[j] if j < len(labels) else ''
                    out.append('@@IMG@@' + p.as_posix()
                               + ('|' + lab if lab else ''))
                    out.append('')
            out.append('@@FIGCAP@@' + s.replace('**', ''))
            out.append('')
            i += 1; continue
        if s.startswith('**TABLE') or s.startswith('**Table S'):
            out.append(''); out.append('@@TBLT@@' + s.replace('**', '')); out.append('')
            i += 1; continue

        # reference entry.  The sentinel carries a trailing space: pandoc reads
        # @@REF@@ as a citation, and without the space that citation swallows a
        # leading emphasis marker, so a standard cited by its italic title
        # (ISO 20816-1) rendered with literal asterisks.  strip_sentinel takes
        # the space back off with the rest of the sentinel.
        if re.match(r'^\[\d+\]\s', s):
            out.append('@@REF@@ ' + re.sub(r'^\[\d+\]\s+', '', s))
            i += 1; continue

        # legacy display equation: indented plain-text block in the source
        if line.startswith('    ') and not line.startswith('     |'):
            body = line.strip()
            mnum = re.search(r'\((\d+|S\d+(?:\.\d+)?)\)\s*$', body)
            src_num = None
            if mnum:
                src_num = mnum.group(1)
                body = body[:mnum.start()].rstrip()
            body = re.sub(r' {2,}', '@@SP@@', body)
            label = eq_label(src_num)
            eq_numbers.append((label, src_num, 'text'))
            out.append('')
            out.append('@@EQN@@' + label)
            out.append('')
            out.append('@@EQ@@' + body)
            out.append('')
            i += 1; continue

        out.append(s)
        i += 1

    body = '\n'.join(l for l in out if l != '@@SKIP@@')
    return front, body, eq_numbers


# -------------------------------------------------------- docx utilities ---

def add_run_tab(p):
    r = p.add_run()
    r._r.append(OxmlElement('w:tab'))


def set_style(p, name):
    try:
        p.style = name
    except KeyError:
        pass


def strip_sentinel(p, sent):
    remaining = len(sent)
    for r in p.runs:
        if remaining <= 0:
            break
        t = r.text
        take = min(remaining, len(t))
        r.text = t[take:]
        remaining -= take


def bold_label(p, pattern):
    m = re.match(pattern, p.text)
    if not m or not p.runs:
        return
    n = m.end()
    consumed = 0
    for r in p.runs:
        if consumed >= n:
            break
        if consumed + len(r.text) <= n:
            r.font.bold = True
            consumed += len(r.text)
        else:
            head = r.text[:n - consumed]
            tail = r.text[n - consumed:]
            r.text = head
            r.font.bold = True
            new_r = OxmlElement('w:r')
            r._r.addnext(new_r)
            docx.text.run.Run(new_r, p).text = tail
            consumed = n


def insert_paragraph_before(par, text='', style=None):
    new_p = OxmlElement('w:p')
    par._p.addprevious(new_p)
    np = docx.text.paragraph.Paragraph(new_p, par._parent)
    if text:
        np.add_run(text)
    if style:
        set_style(np, style)
    return np


def _borders_xml(top='none', bottom='none', left='none', right='none',
                 insideH='none', insideV='none', sz=RULE_SZ):
    parts = []
    for edge, val in (('top', top), ('left', left), ('bottom', bottom),
                      ('right', right), ('insideH', insideH), ('insideV', insideV)):
        s = sz if val != 'none' else 0
        parts.append('<w:%s w:val="%s" w:sz="%d" w:space="0" w:color="000000"/>'
                     % (edge, val, s))
    return '<w:tblBorders>%s</w:tblBorders>' % ''.join(parts)


# CT_TblPrBase element order, as the ECMA-376 schema requires it
TBLPR_ORDER = ['w:tblStyle', 'w:tblpPr', 'w:tblOverlap', 'w:bidiVisual',
               'w:tblStyleRowBandSize', 'w:tblStyleColBandSize', 'w:tblW',
               'w:jc', 'w:tblCellSpacing', 'w:tblInd', 'w:tblBorders', 'w:shd',
               'w:tblLayout', 'w:tblCellMar', 'w:tblLook', 'w:tblCaption',
               'w:tblDescription']


def insert_tblpr_child(tblPr, el, tag):
    """Insert `el` into tblPr at the position the schema demands."""
    rank = TBLPR_ORDER.index(tag)
    anchor = None
    for child in tblPr:
        name = child.tag
        for i, t in enumerate(TBLPR_ORDER):
            if name == qn(t):
                if i < rank:
                    anchor = child
                break
    if anchor is not None:
        anchor.addnext(el)
    else:
        tblPr.insert(0, el)



# ------------------------------------------------------- float spacing -----


def add_author_footnote(doc, text, anchor_style='Authors'):
    """Move an @@AUTHNOTE@@ paragraph into a real, unnumbered Word footnote.

    IEEE prints the author block at the foot of the first column, not inline
    above the abstract, and the reference-template's own instructions say the
    blank line above the abstract is what sets that footnote. A body paragraph
    in the flow reads as an editing mistake on a submitted PDF.

    Returns True if the footnote was placed.
    """
    from lxml import etree

    fpart = None
    for rel in doc.part.rels.values():
        if rel.reltype.endswith('/footnotes'):
            fpart = rel.target_part
            break
    if fpart is None:
        return False

    root = etree.fromstring(fpart.blob)
    W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    ids = [int(f.get(W + 'id')) for f in root.findall(W + 'footnote')
           if (f.get(W + 'id') or '').lstrip('-').isdigit()]
    new_id = max(ids + [0]) + 1

    fn = etree.SubElement(root, W + 'footnote')
    fn.set(W + 'id', str(new_id))
    para = etree.SubElement(fn, W + 'p')
    pPr = etree.SubElement(para, W + 'pPr')
    st = etree.SubElement(pPr, W + 'pStyle')
    st.set(W + 'val', 'FootnoteText')
    run = etree.SubElement(para, W + 'r')
    rPr = etree.SubElement(run, W + 'rPr')
    sz = etree.SubElement(rPr, W + 'sz')
    sz.set(W + 'val', '16')                      # 8 pt, the IEEE footnote size
    tx = etree.SubElement(run, W + 't')
    tx.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    tx.text = text
    fpart._blob = etree.tostring(root, xml_declaration=True,
                                 encoding='UTF-8', standalone=True)

    # anchor it on the author line, with an empty custom mark so it prints
    # unnumbered the way an IEEE author footnote does
    target = None
    for par in doc.paragraphs:
        if par.style is not None and par.style.name == anchor_style:
            target = par
            break
    if target is None:
        target = doc.paragraphs[0]

    r = OxmlElement('w:r')
    rpr = OxmlElement('w:rPr')
    vanish = OxmlElement('w:vanish')             # the mark itself is not shown
    rpr.append(vanish)
    r.append(rpr)
    ref = OxmlElement('w:footnoteReference')
    ref.set(qn('w:customMarkFollows'), '1')
    ref.set(qn('w:id'), str(new_id))
    r.append(ref)
    target._p.append(r)
    return True


def space_around_floats(doc, pt=6):
    """One empty paragraph above and below every image and every table.

    Word runs a figure or a table hard against the paragraph on either side
    unless something separates them, and in a double-spaced single-column
    manuscript that reads as though the float belongs to the sentence it
    touches. An empty paragraph is used rather than space_before/space_after on
    the neighbours, because the neighbours are ordinary body paragraphs whose
    spacing is set by the body style and would then differ from one another
    depending on what happened to sit next to them.

    Idempotent: a blank paragraph already in place is left alone, so running
    this twice does not open a second gap.
    """
    body = doc.element.body

    def blank(el):
        """True if `el` is a paragraph with no text and no drawing."""
        if el is None or el.tag != qn('w:p'):
            return False
        if el.findall('.//' + qn('w:drawing')) or el.findall('.//' + qn('w:pict')):
            return False
        return not ''.join(el.itertext()).strip()

    def spacer():
        p = OxmlElement('w:p')
        pPr = OxmlElement('w:pPr')
        sp = OxmlElement('w:spacing')
        sp.set(qn('w:before'), '0')
        sp.set(qn('w:after'), '0')
        sp.set(qn('w:line'), str(int(pt * 20)))
        sp.set(qn('w:lineRule'), 'exact')
        pPr.append(sp)
        p.append(pPr)
        return p

    floats = []
    for el in body:
        if el.tag == qn('w:tbl'):
            floats.append(el)
        elif el.tag == qn('w:p') and (el.findall('.//' + qn('w:drawing'))
                                      or el.findall('.//' + qn('w:pict'))):
            floats.append(el)

    n = 0
    for el in floats:
        prev = el.getprevious()
        if prev is not None and not blank(prev):
            el.addprevious(spacer())
            n += 1
        nxt = el.getnext()
        if nxt is not None and not blank(nxt):
            el.addnext(spacer())
            n += 1
    return n


def set_table_borders(tb, **kw):
    """Replace the table-level border set, keeping tblPr child order legal."""
    tblPr = tb._tbl.tblPr
    old = tblPr.find(qn('w:tblBorders'))
    if old is not None:
        tblPr.remove(old)
    el = parse_xml(_borders_xml(**kw).replace('<w:tblBorders>',
                                              '<w:tblBorders %s>' % nsdecls('w')))
    insert_tblpr_child(tblPr, el, 'w:tblBorders')


def set_cell_rules(tc, top=False, bottom=False, sz=RULE_SZ):
    """Put explicit horizontal rules on one cell.  Cell-level rules are what
    make the rule reappear when Word repeats a header row over a column break;
    a table-level top border is drawn once only."""
    tcPr = tc.get_or_add_tcPr()
    old = tcPr.find(qn('w:tcBorders'))
    if old is not None:
        tcPr.remove(old)
    parts = []
    if top:
        parts.append('<w:top w:val="single" w:sz="%d" w:space="0" w:color="000000"/>' % sz)
    if bottom:
        parts.append('<w:bottom w:val="single" w:sz="%d" w:space="0" w:color="000000"/>' % sz)
    if not parts:
        return
    el = parse_xml('<w:tcBorders %s>%s</w:tcBorders>' % (nsdecls('w'), ''.join(parts)))
    # tcBorders follows tcW/gridSpan/[hv]Merge and precedes shd/tcMar/vAlign
    anchor = None
    for name in ('w:tcW', 'w:gridSpan', 'w:hMerge', 'w:vMerge'):
        found = tcPr.find(qn(name))
        if found is not None:
            anchor = found
    if anchor is not None:
        anchor.addnext(el)
    else:
        tcPr.insert(0, el)


def row_no_split(tr, header=False):
    """Keep a table row whole across a column break; optionally repeat it."""
    trPr = tr.find(qn('w:trPr'))
    if trPr is None:
        trPr = OxmlElement('w:trPr')
        tr.insert(0, trPr)
    for tag in ('w:cantSplit', 'w:tblHeader'):
        for e in trPr.findall(qn(tag)):
            trPr.remove(e)
    trPr.append(OxmlElement('w:cantSplit'))
    if header:
        trPr.append(OxmlElement('w:tblHeader'))


CHAR_TWIPS = 82          # ~ one 8 pt Times character, bold headers allowed for
CELL_MARGIN = 72         # 0.05 in of breathing room each side of a cell
CELL_PAD = 2 * CELL_MARGIN + 60


def set_table_cell_margins(tb, side=CELL_MARGIN):
    tblPr = tb._tbl.tblPr
    for e in tblPr.findall(qn('w:tblCellMar')):
        tblPr.remove(e)
    el = parse_xml(
        '<w:tblCellMar %s>'
        '<w:top w:w="0" w:type="dxa"/><w:left w:w="%d" w:type="dxa"/>'
        '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="%d" w:type="dxa"/>'
        '</w:tblCellMar>' % (nsdecls('w'), side, side))
    insert_tblpr_child(tblPr, el, 'w:tblCellMar')


def fit_table_columns(tb, total=COL_TWIPS):
    """Content-aware fixed column widths.

    Word's autofit happily splits a word ("Suppl / y") to satisfy its own
    balance.  Give every column at least the width of its longest word, then
    share the slack in proportion to how much text each column carries.
    """
    tbl = tb._tbl
    grid = tbl.tblGrid
    cols = grid.findall(qn('w:gridCol'))
    ncol = len(cols)
    if ncol == 0:
        return
    hard = [CHAR_TWIPS * 2 + CELL_PAD] * ncol
    soft = [CHAR_TWIPS * 2 + CELL_PAD] * ncol

    def span_of(tc):
        tcPr = tc.find(qn('w:tcPr'))
        if tcPr is None:
            return 1
        gs = tcPr.find(qn('w:gridSpan'))
        return int(gs.get(qn('w:val'))) if gs is not None else 1

    spans = []
    for tr in tbl.findall(qn('w:tr')):
        j = 0
        for tc in tr.findall(qn('w:tc')):
            span = span_of(tc)
            text = ''.join(t.text or '' for t in tc.iter(qn('w:t')))
            words = text.split()
            longest = max((len(w) for w in words), default=2)
            if span == 1 and j < ncol:
                hard[j] = max(hard[j], longest * CHAR_TWIPS + CELL_PAD)
                soft[j] = max(soft[j], min(len(text), 26) * CHAR_TWIPS + CELL_PAD)
            elif span > 1 and j + span <= ncol:
                spans.append((j, span, longest * CHAR_TWIPS + CELL_PAD))
            j += span

    # a merged header must not force a word break either
    for j, span, need in spans:
        have = sum(hard[j:j + span])
        if have < need:
            extra = (need - have + span - 1) // span
            for k in range(j, j + span):
                hard[k] += extra

    soft = [max(h, s) for h, s in zip(hard, soft)]
    if sum(hard) > total:                       # cannot help it, scale down
        k = total / float(sum(hard))
        widths = [int(h * k) for h in hard]
    else:
        slack = total - sum(hard)
        want = [s - h for s, h in zip(soft, hard)]
        tw = sum(want)
        if tw <= 0:
            share = slack / float(ncol)
            widths = [int(h + share) for h in hard]
        else:
            k = min(1.0, slack / float(tw))
            widths = [int(h + w * k) for h, w in zip(hard, want)]
            rest = total - sum(widths)
            if rest > 0:                        # spread the remainder evenly
                for i in range(ncol):
                    widths[i] += rest // ncol
    widths[-1] += total - sum(widths)

    for c, w in zip(cols, widths):
        c.set(qn('w:w'), str(w))
    for tr in tbl.findall(qn('w:tr')):
        j = 0
        for tc in tr.findall(qn('w:tc')):
            span = span_of(tc)
            tcPr = tc.get_or_add_tcPr()
            old = tcPr.find(qn('w:tcW'))
            if old is not None:
                tcPr.remove(old)
            w = sum(widths[j:j + span]) or widths[min(j, ncol - 1)]
            tcPr.insert(0, parse_xml('<w:tcW %s w:w="%d" w:type="dxa"/>'
                                     % (nsdecls('w'), w)))
            j += span

    # pin the table width and switch off autofit
    tb.autofit = False                       # writes a schema-legal tblLayout
    tblPr = tbl.tblPr
    for e in tblPr.findall(qn('w:tblW')):
        tblPr.remove(e)
    insert_tblpr_child(tblPr, parse_xml('<w:tblW %s w:w="%d" w:type="dxa"/>'
                                        % (nsdecls('w'), total)), 'w:tblW')
    return sum(hard)


def make_section(base_sectPr, ncols):
    import copy
    el = copy.deepcopy(base_sectPr)
    t = el.find(qn('w:type'))
    if t is None:
        t = OxmlElement('w:type')
        pgsz = el.find(qn('w:pgSz'))
        (pgsz.addprevious(t) if pgsz is not None else el.append(t))
    t.set(qn('w:val'), 'continuous')
    cols = el.find(qn('w:cols'))
    if cols is None:
        cols = OxmlElement('w:cols')
        el.append(cols)
    cols.set(qn('w:num'), str(ncols))
    if ncols == 1:
        cols.attrib.pop(qn('w:space'), None)
    return el


def promote_table_to_fullwidth(doc, tbl_el, caption_el):
    """IEEE wide-table idiom: fence the caption and the table inside a
    continuous one-column section so the table spans both text columns."""
    body = doc.element.body
    base = body.find(qn('w:sectPr'))
    if base is None:
        return False
    first_el = caption_el if caption_el is not None else tbl_el

    p_start = OxmlElement('w:p')
    pPr = OxmlElement('w:pPr')
    pPr.append(make_section(base, 2))
    p_start.append(pPr)
    first_el.addprevious(p_start)

    p_end = OxmlElement('w:p')
    pPr2 = OxmlElement('w:pPr')
    pPr2.append(make_section(base, 1))
    p_end.append(pPr2)
    tbl_el.addnext(p_end)
    return True


# --------------------------------------------------- R1: equation tables ---

EQ_TBL_XML = (
    '<w:tbl %s>'
    '<w:tblPr>'
    '<w:tblW w:w="{W}" w:type="dxa"/>'
    '<w:tblInd w:w="0" w:type="dxa"/>'
    '<w:tblBorders>'
    '<w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
    '</w:tblBorders>'
    '<w:tblLayout w:type="fixed"/>'
    '<w:tblCellMar>'
    '<w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>'
    '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/>'
    '</w:tblCellMar>'
    '<w:tblLook w:val="0000"/>'
    '</w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="{L}"/><w:gridCol w:w="{R}"/></w:tblGrid>'
    '<w:tr>'
    '<w:tc><w:tcPr><w:tcW w:w="{L}" w:type="dxa"/>'
    '<w:vAlign w:val="center"/></w:tcPr><w:p/></w:tc>'
    '<w:tc><w:tcPr><w:tcW w:w="{R}" w:type="dxa"/>'
    '<w:vAlign w:val="center"/></w:tcPr><w:p/></w:tc>'
    '</w:tr>'
    '</w:tbl>'
) % nsdecls('w')


def is_display_math(p):
    return p._p.find(qn('m:oMathPara')) is not None


def wrap_equation(doc, eq_p, number):
    """Move `eq_p` into the left cell of a fresh borderless 1x2 table and put
    "(number)" right-aligned in the right cell."""
    # the number cell is only as wide as the label needs, so that long
    # equations keep every twip of the 3.50 in column that is left over
    num_w = max(EQ_NUM_TWIPS, 130 * len('Eq. (%s)' % number))
    xml = EQ_TBL_XML.replace('{W}', str(COL_TWIPS)) \
                    .replace('{L}', str(COL_TWIPS - num_w)) \
                    .replace('{R}', str(num_w))
    tbl_el = parse_xml(xml)
    eq_p._p.addprevious(tbl_el)
    tbl = docx.table.Table(tbl_el, eq_p._parent)

    # left cell: relocate the equation paragraph itself (keeps native OMML)
    left = tbl.cell(0, 0)
    placeholder = left._tc.find(qn('w:p'))
    left._tc.append(eq_p._p)                     # lxml move, not copy
    if placeholder is not None:
        left._tc.remove(placeholder)
    set_style(eq_p, 'Equation')
    eq_p.paragraph_format.first_line_indent = Emu(0)
    eq_p.paragraph_format.left_indent = Emu(0)
    eq_p.paragraph_format.space_before = Pt(3)
    eq_p.paragraph_format.space_after = Pt(3)
    if not is_display_math(eq_p):
        eq_p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # right cell: the number, hard against the column edge
    right = tbl.cell(0, 1)
    np = right.paragraphs[0]
    set_style(np, 'Equation')
    np.paragraph_format.first_line_indent = Emu(0)
    np.paragraph_format.space_before = Pt(3)
    np.paragraph_format.space_after = Pt(3)
    np.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    np.add_run('Eq. (%s)' % number)   # author's convention: annotate the
                                     # equation itself, not a bare number
    return tbl


def wrap_all_equations(doc):
    """Find every @@EQN@@ marker, wrap the paragraph that follows it."""
    body = doc.element.body
    wrapped, omml, plain = [], 0, 0
    markers = []
    for el in list(body):
        if el.tag != qn('w:p'):
            continue
        p = docx.text.paragraph.Paragraph(el, doc)
        if p.text.startswith('@@EQN@@'):
            markers.append((el, p.text[len('@@EQN@@'):].strip()))
    for marker_el, number in markers:
        # first following sibling paragraph with content is the equation
        eq_el = marker_el.getnext()
        while eq_el is not None and (
                eq_el.tag != qn('w:p') or
                (not docx.text.paragraph.Paragraph(eq_el, doc).text.strip()
                 and eq_el.find(qn('m:oMathPara')) is None)):
            eq_el = eq_el.getnext()
        marker_el.getparent().remove(marker_el)
        if eq_el is None:
            print('   ! equation marker (%s) had no equation after it' % number)
            continue
        eq_p = docx.text.paragraph.Paragraph(eq_el, doc)
        if is_display_math(eq_p):
            omml += 1
        else:
            plain += 1
        tbl = wrap_equation(doc, eq_p, number)
        wrapped.append((number, 'OMML' if is_display_math(eq_p) else 'text'))
        _EQ_TABLES.add(id(tbl._tbl))
    return wrapped, omml, plain


_EQ_TABLES = set()


# ------------------------------------------------- R2: figure relocation ---


# ------------------------------------ R6: captions and cross-reference fields
# Author's request: numbers should be Word fields, not typed text, so that the
# body updates itself if a caption is renumbered.  Bookmarks are placed on the
# NUMBER inside each caption; every in-text mention becomes a REF field aimed at
# the matching bookmark.  Equation numbers live in the right-hand cell of their
# borderless table and are bookmarked there.

def _field_runs(instr, cached):
    """Build the five runs of one field, in document order.

    The cached result (the number) is kept so the value is visible before Word
    recalculates, and so that any later pass reading paragraph .text still sees
    "Fig. 3" rather than an empty string."""
    def _el(tag, **kw):
        e = OxmlElement(tag)
        for k, v in kw.items():
            e.set(qn(k), v)
        return e
    runs = []
    r = OxmlElement('w:r'); r.append(_el('w:fldChar', **{'w:fldCharType': 'begin'}))
    runs.append(r)
    r = OxmlElement('w:r')
    it = OxmlElement('w:instrText'); it.set(qn('xml:space'), 'preserve'); it.text = instr
    r.append(it); runs.append(r)
    r = OxmlElement('w:r'); r.append(_el('w:fldChar', **{'w:fldCharType': 'separate'}))
    runs.append(r)
    r = OxmlElement('w:r')
    t = OxmlElement('w:t'); t.text = cached; r.append(t); runs.append(r)
    r = OxmlElement('w:r'); r.append(_el('w:fldChar', **{'w:fldCharType': 'end'}))
    runs.append(r)
    return runs


def _split_run_at(par, run, offset):
    """Split `run` at character `offset`, returning the run holding the tail.
    Formatting is copied by cloning the run element, so the caption keeps its
    bold label."""
    import copy
    head, tail = run.text[:offset], run.text[offset:]
    run.text = head
    new_r = copy.deepcopy(run._r)
    for t in new_r.findall(qn('w:t')):
        new_r.remove(t)
    t = OxmlElement('w:t'); t.set(qn('xml:space'), 'preserve'); t.text = tail
    new_r.append(t)
    run._r.addnext(new_r)
    return new_r


def _bookmark_number(par, name, bid, number):
    """Fence ONLY the number inside a caption, never the whole paragraph.

    A REF field reproduces everything its bookmark spans, so a bookmark around
    the caption would make each in-text mention repeat the entire caption."""
    txt = par.text
    i = txt.find(number)
    if i < 0:
        return False
    # walk the runs to find the one containing that offset
    pos = 0
    for run in list(par.runs):
        n = len(run.text or '')
        if pos <= i < pos + n:
            local = i - pos
            if local > 0:
                run = _split_run_at(par, run, local)          # number starts this run
                target = run
            else:
                target = run._r
            target_r = target if not hasattr(target, '_r') else target._r
            # trim anything after the number into its own run
            rt = target_r.findall(qn('w:t'))
            cur = ''.join(x.text or '' for x in rt)
            if len(cur) > len(number):
                from docx.text.run import Run
                _split_run_at(par, Run(target_r, par), len(number))
            st = OxmlElement('w:bookmarkStart')
            st.set(qn('w:id'), str(bid)); st.set(qn('w:name'), name)
            en = OxmlElement('w:bookmarkEnd'); en.set(qn('w:id'), str(bid))
            target_r.addprevious(st)
            target_r.addnext(en)
            return True
        pos += n
    return False


def add_cross_references(doc):
    """Bookmark every caption, then turn in-text mentions into REF fields."""
    bid = 9000
    marks = {}
    for par in doc.paragraphs:
        t = par.text.strip()
        m = re.match(r'^Fig\.\s*(\d+)\.', t)
        if m:
            name = '_Ref_Fig%s' % m.group(1)
            if _bookmark_number(par, name, bid, m.group(1)):
                marks[('fig', m.group(1))] = name
                bid += 1
            continue
        m = re.match(r'^TABLE\s+([IVX]+)\.', t)
        if m:
            name = '_Ref_Tab%s' % m.group(1)
            if _bookmark_number(par, name, bid, m.group(1)):
                marks[('tab', m.group(1))] = name
                bid += 1

    pat = re.compile(r'\b(?:Fig\.\s*(\d+)|Table\s+([IVX]+))\b')
    converted = 0
    for par in doc.paragraphs:
        if re.match(r'^(Fig\.\s*\d+\.|TABLE\s+[IVX]+\.)', par.text.strip()):
            continue                                    # never rewrite a caption
        for run in list(par.runs):
            m = pat.search(run.text or '')
            if not m:
                continue
            key = ('fig', m.group(1)) if m.group(1) else ('tab', m.group(2))
            name = marks.get(key)
            if not name:
                continue
            num = m.group(1) or m.group(2)
            label = 'Fig. ' if key[0] == 'fig' else 'Table '
            tail = run.text[m.end():]
            run.text = run.text[:m.start()] + label      # keep the label as text

            # insert the field, then the remainder, immediately after this run
            anchor = run._r
            if tail:
                tr = OxmlElement('w:r')
                tt = OxmlElement('w:t'); tt.set(qn('xml:space'), 'preserve')
                tt.text = tail; tr.append(tt)
                anchor.addnext(tr)
            for el in reversed(_field_runs(' REF %s \\h ' % name, num)):
                anchor.addnext(el)
            converted += 1
    return len(marks), converted


def force_field_update(doc):
    """Ask Word to recalculate every field when the document is opened."""
    settings = doc.settings.element
    if settings.find(qn('w:updateFields')) is None:
        e = OxmlElement('w:updateFields'); e.set(qn('w:val'), 'true')
        settings.append(e)
    keep_full_resolution_pictures(doc)


# Elements that CT_Settings places AFTER w:doNotAutoCompressPictures. Word is
# strict about the order of settings children, so the new element goes before
# the first of these that is present.
_AFTER_NO_COMPRESS = ('w:forceUpgrade', 'w:captions', 'w:readModeInkLockDown',
                      'w:smartTagType', 'w:schemaLibrary', 'w:shapeDefaults',
                      'w:doNotEmbedSmartTags', 'w:decimalSymbol',
                      'w:listSeparator')


def keep_full_resolution_pictures(doc):
    """Stop Word downsampling the figures when it saves or exports the PDF.

    TIM's Reviewer 1 called the figures blurred (TIM-26-10279, 24 Sep 2026).
    The source PNGs are 300 to 400 dpi, but the submitted PDF carried every
    figure at 200 ppi and one of them re-encoded as JPEG: Word compresses
    pictures to its default target resolution unless the document carries
    w:doNotAutoCompressPictures."""
    settings = doc.settings.element
    if settings.find(qn('w:doNotAutoCompressPictures')) is not None:
        return
    e = OxmlElement('w:doNotAutoCompressPictures')
    for tag in _AFTER_NO_COMPRESS:
        later = settings.find(qn(tag))
        if later is not None:
            later.addprevious(e)
            return
    settings.append(e)


def relocate_figures(doc, fig_blocks):
    """Move each image+caption block to just before the paragraph that first
    mentions 'Fig. N'.  Returns a report list."""
    body = doc.element.body
    report = []
    block_elems = set()
    for els in fig_blocks.values():
        for e in els:
            block_elems.add(id(e))

    for n in sorted(fig_blocks):
        els = fig_blocks[n]
        # "Figs. 3 and 4" is the only place IEEE Fig. 3 is mentioned, and
        # a pattern anchored on "Fig." with the period sees neither number
        # in it. renumber_figures already handles this form; without it here
        # the figure is reported as unmentioned and left at the end of the
        # document, detached from the paragraph that reads it.
        pat = re.compile(r'\bFigs?\.\s*0*%d\b(?!\d)'
                         r'|\bFigs\.\s*\d+\s+and\s+0*%d\b(?!\d)'
                         % (n, n))
        children = list(body)
        ref_idx = None
        for idx, el in enumerate(children):
            if el.tag != qn('w:p') or id(el) in block_elems:
                continue
            t = docx.text.paragraph.Paragraph(el, doc).text
            if not t.strip():
                continue
            if pat.search(t):
                ref_idx = idx
                break
        if ref_idx is None:
            report.append((n, None, 'no textual reference found; left in place'))
            continue
        ref_el = children[ref_idx]
        first_block_idx = min(children.index(e) for e in els)
        if first_block_idx < ref_idx:
            report.append((n, ref_idx, 'already before first reference (block at %d)'
                           % first_block_idx))
            continue
        for e in els:
            ref_el.addprevious(e)                  # lxml move preserves order
        new_idx = list(body).index(els[0])
        report.append((n, ref_idx, 'moved from %d to %d, immediately before ref'
                       % (first_block_idx, new_idx)))
    return report


# ---------------------------------------------------- R3: table dressing ---

def merge_spanning_header(tb):
    """Table III: merge the paired build headers and the stub cell.
    Returns the number of header rows."""
    if len(tb.rows) < 2:
        return 1
    hdr, sub = tb.rows[0], tb.rows[1]
    if len(hdr.cells) != 7:
        return 1
    if hdr.cells[2].text.strip() or sub.cells[1].text.strip().lower() != 'cycles':
        return 1
    for a, b in ((1, 2), (3, 4), (5, 6)):
        hdr.cells[a].merge(hdr.cells[b])
    for c in tb.rows[0].cells:
        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    hdr.cells[0].merge(sub.cells[0])
    return 2


def style_content_table(tb, header_rows=1):
    """IEEE rules: above header, below header, at foot.  No verticals, no
    interior horizontals.  Header row bold."""
    set_table_borders(tb, top='single', bottom='single',
                      left='none', right='none',
                      insideH='none', insideV='none')
    set_table_cell_margins(tb)

    trs = tb._tbl.findall(qn('w:tr'))
    for i, tr in enumerate(trs):
        is_hdr = i < header_rows
        row_no_split(tr, header=is_hdr)
        if is_hdr:
            # cell-level rules so the rules travel with a repeated header row
            for tc in tr.findall(qn('w:tc')):
                set_cell_rules(tc, top=(i == 0), bottom=(i == header_rows - 1))

    for r in range(min(header_rows, len(tb.rows))):
        for cell in tb.rows[r].cells:
            for par in cell.paragraphs:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in par.runs:
                    run.font.bold = True

    for row in tb.rows:
        for cell in row.cells:
            for par in cell.paragraphs:
                par.paragraph_format.first_line_indent = Emu(0)
                par.paragraph_format.space_before = Pt(1)
                par.paragraph_format.space_after = Pt(1)
                for r in par.runs:
                    r.font.size = Pt(8)

    return fit_table_columns(tb)


def format_table_caption(p):
    """'TABLE I. Title text' -> 'TABLE I' / 'Title text', centred, small caps
    (the Table Title style already carries small caps and 8 pt)."""
    text = ''.join(r.text for r in p.runs).strip()
    m = re.match(r'^((?:TABLE|Table)\s+(?:[IVXLC]+|S?\d+))\.?\s*(.*)$', text)
    if not m:
        return text
    label, title = m.group(1).upper(), m.group(2).strip().rstrip('.')
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    p.add_run(label)
    brk = p.add_run()
    brk._r.append(OxmlElement('w:br'))
    p.add_run(title)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Emu(0)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    return label


def pull_caption_to_table(doc, tbl_el):
    """Ensure the 'TABLE n' caption sits immediately above its table."""
    prev = tbl_el.getprevious()
    hops = 0
    while prev is not None and hops < 6:
        if prev.tag == qn('w:p'):
            pp = docx.text.paragraph.Paragraph(prev, doc)
            head = pp.runs[0].text.strip() if pp.runs else ''
            t = pp.text.strip()
            if re.match(r'^(TABLE|Table)\s+(?:[IVXLC]+|S?\d+)\.?$', head) or \
               re.match(r'^(TABLE|Table)\s+(?:[IVXLC]+|S?\d+)[.\s]', t):
                if prev.getnext() is not tbl_el:
                    tbl_el.addprevious(prev)
                return prev
            if t:
                return None
        elif prev.tag == qn('w:tbl'):
            return None
        prev = prev.getprevious()
        hops += 1
    return None


def separate_adjacent_tables(doc):
    """Word merges tables that touch; keep an empty paragraph between them and
    guarantee a paragraph after a table that would otherwise end the body."""
    body = doc.element.body
    n = 0
    for el in list(body):
        if el.tag != qn('w:tbl'):
            continue
        nxt = el.getnext()
        if nxt is None or nxt.tag == qn('w:tbl') or nxt.tag == qn('w:sectPr'):
            sep = OxmlElement('w:p')
            el.addnext(sep)
            p = docx.text.paragraph.Paragraph(sep, doc)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.space_before = Pt(0)
            for r in p.runs:
                r.font.size = Pt(2)
            n += 1
    return n


# ------------------------------------------------------------ postprocess ---

def postprocess(docx_path, front, is_supplement):
    global _EQ_TABLES
    _EQ_TABLES = set()
    d = docx.Document(str(docx_path))

    # 1. front matter at the very top
    first = d.paragraphs[0]
    insert_paragraph_before(first, '', 'Text')
    insert_paragraph_before(first, front['title'], 'Title')
    if not is_supplement:
        insert_paragraph_before(first, front['authors'] + ', ' + front['affil'], 'Authors')
        insert_paragraph_before(first, '', 'Normal')

    # 2. walk paragraphs, strip sentinels, collect figure blocks
    figs_placed, imgs_missing = [], []
    fig_blocks, pending_imgs = {}, []
    abstract = None
    for p in list(d.paragraphs):
        txt = p.text
        if not txt.strip() and not p.runs:
            continue
        if txt.startswith('@@IMG@@'):
            spec, _, label = txt[len('@@IMG@@'):].strip().partition('|')
            path = Path(spec.strip())
            label = label.strip()
            for r in list(p.runs):
                r._r.getparent().remove(r._r)
            p.style = d.styles['Normal']
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Emu(0)
            p.paragraph_format.keep_with_next = True
            if path.exists():
                from PIL import Image as PILImage
                with PILImage.open(path) as im:
                    w, h = im.size
                run = p.add_run()
                run.add_picture(str(path), width=COL_W)
                if label:
                    lr = p.add_run()
                    lr.add_break()
                    lr.add_text(label)
                    lr.bold = True
                figs_placed.append((path.name, round(COL_W.inches * h / w, 2)))
            else:
                imgs_missing.append(str(path))
            pending_imgs.append(p._p)
            continue
        if txt.startswith('@@FIGCAP@@'):
            strip_sentinel(p, '@@FIGCAP@@'); set_style(p, 'Figure Caption')
            p.paragraph_format.first_line_indent = Emu(0)
            p.paragraph_format.space_after = Pt(6)
            bold_label(p, r'^(Fig\.\s*\d+\.)')
            m = re.match(r'^Fig\.\s*(\d+)', p.text)
            if m:
                # One blank line after every figure, author's instruction. It is
                # made part of the figure BLOCK so that it travels with the image
                # and caption when the block is relocated to its first citation,
                # rather than being left behind wherever the source happened to
                # define the figure.
                blank = d.add_paragraph()
                blank.paragraph_format.space_after = Pt(0)
                blank.paragraph_format.first_line_indent = Emu(0)
                p._p.addnext(blank._p)
                # ...and one BEFORE the image, so the figure is not glued to the
                # paragraph above it.  Both blanks belong to the block so they
                # travel with it when it is relocated to its first citation.
                block = pending_imgs + [p._p, blank._p]
                if pending_imgs:
                    lead = d.add_paragraph()
                    lead.paragraph_format.space_after = Pt(0)
                    lead.paragraph_format.first_line_indent = Emu(0)
                    pending_imgs[0].addprevious(lead._p)
                    block = [lead._p] + block
                fig_blocks[int(m.group(1))] = block
            pending_imgs = []
            continue
        if txt.startswith('@@TBLT@@'):
            strip_sentinel(p, '@@TBLT@@'); set_style(p, 'Table Title')
            format_table_caption(p)
            continue
        if txt.startswith('@@SHEAD1@@'):
            strip_sentinel(p, '@@SHEAD1@@'); set_style(p, 'Reference Head')
            continue
        if txt.startswith('@@SHEAD2@@'):
            strip_sentinel(p, '@@SHEAD2@@'); set_style(p, 'Text')
            p.paragraph_format.first_line_indent = Emu(0)
            p.paragraph_format.space_before = Pt(6)
            for r in p.runs:
                r.font.bold = True
            continue
        if txt.startswith('@@REF@@'):
            strip_sentinel(p, '@@REF@@ '); set_style(p, 'References'); continue
        if txt.startswith('@@REFHEAD@@'):
            strip_sentinel(p, '@@REFHEAD@@'); set_style(p, 'Reference Head'); continue
        if txt.startswith('@@ABSTRACT@@'):
            strip_sentinel(p, '@@ABSTRACT@@'); set_style(p, 'Abstract')
            if p.runs:
                p.runs[0].text = 'Abstract\u2014' + p.runs[0].text.lstrip()
            abstract = p.text.strip()
            continue
        if txt.startswith('@@INDEX@@'):
            strip_sentinel(p, '@@INDEX@@'); set_style(p, 'IndexTerms')
            if p.runs:
                p.runs[0].text = 'Index Terms\u2014' + p.runs[0].text.lstrip()
            continue
        if txt.startswith('@@EQ@@'):
            strip_sentinel(p, '@@EQ@@')
            set_style(p, 'Equation')
            full = ''.join(r.text for r in p.runs).replace('@@SP@@', '   ')
            for r in list(p.runs):
                r._r.getparent().remove(r._r)
            p.add_run(full)
            continue
        if txt.startswith('@@EQN@@'):
            continue                      # handled by wrap_all_equations
        st = p.style.name if p.style is not None else ''
        if st in ('Body Text', 'First Paragraph', 'Compact', 'Normal',
                  'Body Text1', 'Body Text2'):
            set_style(p, 'Text')

    # 3. the abstract paragraph must carry its label
    #
    # IEEE TIM sent the submission back on 25 Aug 2026 for exactly this: the
    # abstract printed as ordinary body text while the Index Terms paragraph
    # beside it carried its label.  The cause was a match on the abstract's
    # first words, which draft_v19 rewrote.  A build that cannot find the
    # paragraph now stops instead of shipping an unlabelled one.
    if not is_supplement and abstract is None:
        raise BuildError(
            'no abstract paragraph found: nothing carried the @@ABSTRACT@@ '
            'sentinel, so neither the label nor the Abstract style was '
            'applied.  preprocess() sets that sentinel on the paragraph under '
            'the Abstract heading -- check the draft still has a "## Abstract" '
            'heading and that this venue leaves a paragraph under it.')

    # 4. R3 -- content tables (done before equation wrapping so that
    #    d.tables holds content tables only)
    table_report = []
    for tb in d.tables:
        try:
            hdr_rows = merge_spanning_header(tb) if not is_supplement else 1
        except Exception as e:
            print('   ! header merge skipped:', e); hdr_rows = 1
        need = style_content_table(tb, hdr_rows)
        cap = pull_caption_to_table(d, tb._tbl)
        if cap is not None:
            cp = docx.text.paragraph.Paragraph(cap, d)
            cap_txt = cp.runs[0].text.strip() if cp.runs else cp.text.strip()
        else:
            cap_txt = '(no caption found)'
        width = 'single column'
        if need > COL_TWIPS and promote_table_to_fullwidth(d, tb._tbl, cap):
            fit_table_columns(tb, FULL_TWIPS)
            if cap is not None:
                docx.text.paragraph.Paragraph(cap, d).alignment = \
                    WD_ALIGN_PARAGRAPH.CENTER
            width = 'full width (spans both columns)'
        # Keep the table in one piece.  A content table that straddles a
        # column boundary gets its header row repeated by Word, which reads as
        # a duplicated header rather than as the courtesy it is.  keepNext on
        # every row but the last moves the whole table to the next column
        # instead; Word still breaks it if it genuinely cannot fit.
        for row in tb.rows[:-1]:
            for cell in row.cells:
                for para in cell.paragraphs:
                    pr = para._p.get_or_add_pPr()
                    if pr.find(qn('w:keepNext')) is None:
                        pr.append(OxmlElement('w:keepNext'))

        # a blank line under the rule, so the body text that follows is not
        # butted up against the table's bottom border
        tail = d.add_paragraph()
        tail.paragraph_format.space_after = Pt(0)
        tail.paragraph_format.first_line_indent = Emu(0)
        tb._tbl.addnext(tail._p)
        ncols = len(tb._tbl.tblGrid.findall(qn('w:gridCol')))
        table_report.append((len(tb.rows), ncols, hdr_rows, cap_txt, width))

    # 5. R2 -- figure relocation
    fig_report = relocate_figures(d, fig_blocks)

    # 6. R1 -- equation wrapping
    eq_wrapped, n_omml, n_plain = wrap_all_equations(d)

    # 7. hygiene
    n_sep = separate_adjacent_tables(d)

    # R6 runs last, after relocation has finished matching on plain text
    n_marks, n_refs = add_cross_references(d)
    force_field_update(d)
    print('   -- R6 cross-references --')
    print('   caption bookmarks: %d   in-text REF fields: %d' % (n_marks, n_refs))
    for _p in list(d.paragraphs):
        if _p.text.startswith('@@AUTHNOTE@@'):
            _note = _p.text[len('@@AUTHNOTE@@'):].strip()
            if add_author_footnote(d, _note):
                print('   author block placed as a first-column footnote')
            else:
                print('   WARNING: no footnotes part; author block left inline')
                _p.text = _note
                break
            _p._p.getparent().remove(_p._p)
            break

    n_gap = space_around_floats(d)
    print('   spacing: %d blank line(s) opened around figures and tables' % n_gap)
    d.save(str(docx_path))
    n_hdr = relink_running_heads(docx_path)
    print('   -- R7 running heads --')
    print('   sections relinked to the first: %d' % n_hdr)
    return dict(figs_placed=figs_placed, imgs_missing=imgs_missing,
                fig_report=fig_report, table_report=table_report,
                eq_wrapped=eq_wrapped, n_omml=n_omml, n_plain=n_plain,
                n_sep=n_sep, abstract=abstract)


# ------------------------------------------------------ Word verification ---

def verify_with_word(path):
    try:
        import win32com.client as w32
    except ImportError:
        print('   (pywin32 not available -- skipping Word verification)')
        return None
    app = None
    try:
        app = w32.DispatchEx('Word.Application')
        app.Visible = False
        app.DisplayAlerts = False
        doc = app.Documents.Open(str(path), ReadOnly=True, AddToRecentFiles=False)
        pages = doc.ComputeStatistics(2)      # wdStatisticPages
        words = doc.ComputeStatistics(0)
        n_om = doc.OMaths.Count
        disp = inl = 0
        for k in range(1, n_om + 1):
            try:
                if doc.OMaths(k).Type == 0:   # wdOMathDisplay = 0
                    disp += 1
                else:                         # wdOMathInline = 1
                    inl += 1
            except Exception:
                pass
        res = dict(pages=pages, words=words, omaths=n_om, omath_display=disp,
                   omath_inline=inl, tables=doc.Tables.Count,
                   inline_shapes=doc.InlineShapes.Count)
        doc.Close(False)
        return res
    except Exception as e:
        print('   (Word verification failed: %s)' % e)
        return None
    finally:
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass


# ------------------------------------------------------------------ build ---

def relink_running_heads(path):
    """Make every section inherit the first section's header and footer.

    Promoting a table to full width costs a pair of continuous section breaks,
    and a new section does not inherit a header unless it is linked: Word gives
    it whatever the reference template carried.  That is how three different
    running heads reached one document, two of them the template's own
    "REPLACE THIS LINE WITH YOUR PAPER IDENTIFICATION NUMBER" placeholder.

    This runs through Word rather than through the XML, having been written
    twice the other way first.  python-docx's is_linked_to_previous setter
    deletes the shared header part and leaves the other sections' references
    dangling, which Word reports as a corrupt file.  Removing the reference
    elements by hand avoids that, but python-docx orders the body-level sectPr
    LAST while it governs the FIRST section, so skipping index 0 strips the one
    section whose header the others were supposed to inherit -- the whole
    document then shows the template placeholder.  Word's object model knows
    which sectPr governs which section, so the linking is done there.
    """
    import win32com.client as w32
    word = w32.gencache.EnsureDispatch('Word.Application')
    word.Visible = False
    word.DisplayAlerts = 0
    doc = None
    n = 0
    try:
        doc = word.Documents.Open(str(path), ReadOnly=False,
                                  AddToRecentFiles=False)
        for i in range(2, doc.Sections.Count + 1):
            for hf in (doc.Sections(i).Headers, doc.Sections(i).Footers):
                for k in (1, 2, 3):           # primary, first page, even pages
                    if not hf(k).LinkToPrevious:
                        hf(k).LinkToPrevious = True
                        n += 1
        # Section 1 already carries the journal name plus a PAGE field, so it is
        # left alone unless it still holds the template's placeholder line.  The
        # text is swapped through Find so the page-number field survives; setting
        # Range.Text would overwrite the field along with the words.
        hdr = doc.Sections(1).Headers(1)
        if 'REPLACE THIS LINE' in hdr.Range.Text.upper():
            f = hdr.Range.Find
            f.ClearFormatting(); f.Replacement.ClearFormatting()
            f.Text = '> REPLACE THIS LINE WITH YOUR PAPER IDENTIFICATION ' \
                     'NUMBER (DOUBLE-CLICK HERE TO EDIT) <'
            f.Replacement.Text = RUNNING_HEAD
            f.Forward = True
            f.Wrap = 1                     # wdFindContinue
            f.Execute(Replace=2)           # wdReplaceAll
        doc.Save()
    finally:
        if doc is not None:
            doc.Close(SaveChanges=-1)
        word.Quit()
    return n


def build(md_name, out_name, is_supplement, verify=True, *,
          src_dir=None, out_dir=None, title=None, strict=False):
    """Build one .docx.

    src_dir and out_dir default to PAPER, so the original three-argument call
    behaves exactly as before. md_name may be an absolute Path, in which case
    src_dir is ignored -- that is how publish.py points at
    paper/supplement/supplement.md without moving it.

    strict=True turns the soft failures hard. A missing template, a non-zero
    pandoc and a locked target each used to print a complaint and let the run
    exit 0, which is how an author ends up submitting a file that was never
    rebuilt. publish.py sets it; a bare `py build_ieee.py` does not, because
    someone iterating on prose wants the .docx even with the running heads
    unlinked.
    """
    md = Path(md_name)
    md = md if md.is_absolute() else (Path(src_dir) if src_dir else PAPER) / md
    # The supplement carries no venue conditionals; the draft does.
    front, body, eq_numbers = preprocess(
        md, is_supplement, venue=None if is_supplement else 'ieee')
    tmp = SCRATCH / (md.stem + '_pre.md')
    tmp.write_text(body, encoding='utf-8')
    dest = Path(out_dir) if out_dir else PAPER
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / out_name
    if not conf.is_writable(final):
        if strict:
            raise BuildError('%s is open in Word -- close it and run again' % final)
        # The target is open in Word.  This used to divert quietly to
        # <name>_new.docx, which is genuinely dangerous: the intended file
        # keeps its OLD timestamp and content, the author opens it, and the
        # build looks like it silently reverted.  Shout instead.
        final = dest / out_name.replace('.docx', '_new.docx')
        print('')
        print('  ' + '!' * 66)
        print('  !! %s IS LOCKED - CLOSE IT IN WORD' % out_name)
        print('  !! this build went to %s INSTEAD.' % final.name)
        print('  !! %s still holds its PREVIOUS content.' % out_name)
        print('  ' + '!' * 66)
        print('')

    # Build to a staging name and move it into place only once every stage has
    # succeeded.  postprocess() saves the document BEFORE relink_running_heads()
    # runs, so without staging a Word failure leaves a half-finished submission
    # on disk carrying a fresh timestamp -- indistinguishable from a good one.
    # The staging file must keep a .docx extension: Word refuses to open a .tmp.
    out = dest / (final.stem + '.building.docx')
    if out.exists():
        out.unlink()

    if not TPL.is_file():
        raise BuildError(
            'IEEE template not found: %s\n'
            'Without it pandoc produces an unstyled document, and the original '
            'code let that failure exit 0.' % TPL)
    cmd = [PANDOC, str(tmp), '-f', 'markdown+pipe_tables+tex_math_dollars',
           '-t', 'docx', '--reference-doc', str(TPL), '-o', str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise BuildError('pandoc failed on %s:\n%s' % (md.name, r.stderr[:2000]))
    if r.stderr.strip():
        print('  pandoc warnings:', r.stderr.strip()[:500])
    rep = postprocess(out, front, is_supplement)

    if not is_supplement:
        print('   -- front matter --')
        # the label is glued to the first word, so the token count is the
        # abstract's own word count -- IEEE's ceiling is 250
        print('   abstract: labelled %r, %d words'
              % (rep['abstract'][:9], len(rep['abstract'].split())))

    for n, h in rep['figs_placed']:
        print('   img %-28s height at column width = %s in' % (n, h))
    for m in rep['imgs_missing']:
        print('   MISSING IMAGE:', m)

    print('   -- R1 equations --')
    print('   display equations wrapped in numbered borderless tables: %d'
          % len(rep['eq_wrapped']))
    print('      native OMML: %d    plain-text fallback: %d'
          % (rep['n_omml'], rep['n_plain']))
    print('      numbers: %s' % ', '.join('(%s)' % a for a, _ in rep['eq_wrapped']))
    seq = [lbl for lbl, src, kind in eq_numbers]
    expect = [('S%d' % (i + 1)) if is_supplement else str(i + 1)
              for i in range(len(seq))]
    bad = [(a, b) for a, b in zip(seq, expect) if a != b]
    if bad:
        print('      ! source numbering deviates from document order: %s' % bad[:8])

    print('   -- R2 figure placement --')
    for n, ref_idx, note in rep['fig_report']:
        print('   Fig. %d: first reference at body index %s -- %s'
              % (n, ref_idx, note))

    print('   -- R3 tables --')
    for i, (nr, nc, hr, cap, wd) in enumerate(rep['table_report'], 1):
        print('   table %d: %dx%d, %d header row(s), caption %r, %s'
              % (i, nr, nc, hr, cap, wd))
    if rep['n_sep']:
        print('   inserted %d separator paragraph(s) between adjacent tables'
              % rep['n_sep'])

    if verify:
        v = verify_with_word(out)
        if v:
            print('   -- Word COM verification --')
            print('   pages=%d  words=%d  OMaths=%d (display=%d, inline=%d)  '
                  'tables=%d  inline shapes=%d'
                  % (v['pages'], v['words'], v['omaths'], v['omath_display'],
                     v['omath_inline'], v['tables'], v['inline_shapes']))

    # Every stage succeeded: move the staging file into place. Until this line
    # the previous good submission is still the one on disk.
    os.replace(out, final)
    print('   -> %s' % final)
    return final


if __name__ == '__main__':
    do_verify = '--no-verify' not in sys.argv

    # Naming the target matters: each built .docx is a document the author reads
    # and comments in, and rebuilding everything on every run once destroyed
    # those comments. With no argument the one draft is built, plus the
    # supplement, which is what publish.py does properly.
    named = [a for a in sys.argv[1:] if a.endswith('.md')]
    try:
        if not named:
            draft = conf.current_draft()
            named = [draft.name]
            print('no target named; building %s' % draft.name)

        for src in named:
            src_path = Path(src)
            if not src_path.is_absolute():
                src_path = PAPER / src
            if not src_path.exists():
                raise BuildError('no such source: %s' % src_path)
            build(src_path, src_path.stem + '.docx',
                  src_path.stem.startswith('supplement'), do_verify)
            print()

        if not any(Path(n).stem.startswith('supplement') for n in named):
            build(conf.SUPPLEMENT, conf.SUPPLEMENT.stem + '.docx', True, do_verify)
    except BuildError as e:
        sys.exit(chr(10) + 'BUILD FAILED: %s' % e)
