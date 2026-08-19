"""Export a draft .docx to PDF with a large diagonal DRAFT watermark.

    py -3 make_draft_pdf.py                 # newest draft
    py -3 make_draft_pdf.py draft_v10.docx  # a named one
    py -3 make_draft_pdf.py draft_v10.docx --text CONFIDENTIAL

The watermark is written into a working copy, never into the source document,
so the .docx the author reads and comments in is left byte-identical.

Full-width tables are promoted by inserting continuous section breaks, so this
document has many sections.  A watermark lives in the page header, and a header
that is linked to the previous section inherits it; one that is not does not.
Every section is therefore visited and the shape added wherever the chain is
broken, which is why the script reports how many it placed.
"""
import os
import shutil
import os
import sys
from pathlib import Path

import win32com.client as win32
from win32com.client import constants as C

def _artifact_root(start):
    """The directory holding firmware/ and results/.

    That is the repository root -- `repo/` inside the author's project tree,
    the checkout root anywhere else. Located by marker rather than by counting parents, so moving this
    script cannot silently redirect every path below.
    """
    for _p in (start, *start.parents):
        if (_p / "firmware").is_dir() and (_p / "results").is_dir():
            return _p
    raise SystemExit("cannot find the artifact root above " + str(start))


def _paper_dir():
    """The manuscript directory, which lives OUTSIDE this artifact.

    The artifact holds the measurements and the figure renderers; the .md
    sources, the templates and the built .docx live in the author's paper tree
    beside it. Set TIGHT_FRAME_PAPER to point elsewhere.
    """
    env = os.environ.get("TIGHT_FRAME_PAPER")
    if env:
        return Path(env)
    return _artifact_root(Path(__file__).resolve().parent).parent / "paper"


# This used to be the script's own directory, which was right only while the
# script lived inside the paper tree. It now sits in the artifact, so the
# manuscript has to be located rather than assumed.
PAPER = _paper_dir()
if not PAPER.is_dir():
    raise SystemExit(
        "manuscript directory not found: %s\n"
        "Set TIGHT_FRAME_PAPER to your paper tree." % PAPER
    )

# Word magic numbers, named so the calls below read as prose.
WD_HEADER_PRIMARY, WD_HEADER_FIRST, WD_HEADER_EVEN = 1, 2, 3
MSO_TEXT_EFFECT_1 = 0
MSO_FALSE, MSO_TRUE = 0, -1
WD_RELATIVE_TO_MARGIN = 0
WD_SHAPE_CENTER = -999995
WD_WRAP_NONE = 3
WD_EXPORT_PDF = 17


def add_watermark(header, text, idx):
    """Put one WordArt shape in this header. Returns the shape."""
    shp = header.Shapes.AddTextEffect(
        MSO_TEXT_EFFECT_1, text, 'Calibri', 1, MSO_FALSE, MSO_FALSE, 0, 0)
    # Word identifies its own watermarks by this name; matching it means the
    # Design > Watermark > Remove command can delete ours too.
    shp.Name = 'PowerPlusWaterMarkObject%d' % idx
    shp.TextEffect.NormalizedHeight = False
    shp.Line.Visible = MSO_FALSE
    shp.Fill.Visible = MSO_TRUE
    shp.Fill.Solid()
    shp.Fill.ForeColor.RGB = 0xB4B4B4          # grey, a shade darker than
    shp.Fill.Transparency = 0.35                # Word's default washout
    shp.Rotation = 315                          # 45 degrees, rising to the right
    shp.LockAspectRatio = MSO_FALSE
    # A US Letter page is 612 x 792 pt. Rotated 45 degrees, a shape of width w
    # spans w/sqrt(2) horizontally, so 700 pt reaches about 495 pt across and
    # fills the page corner to corner without overrunning it.
    shp.Height = 195                            # points; ~2.7 in tall
    shp.Width = 700                             # ~9.7 in along the diagonal
    shp.WrapFormat.AllowOverlap = True
    shp.WrapFormat.Side = WD_WRAP_NONE
    shp.WrapFormat.Type = WD_WRAP_NONE
    shp.RelativeHorizontalPosition = WD_RELATIVE_TO_MARGIN
    shp.RelativeVerticalPosition = WD_RELATIVE_TO_MARGIN
    shp.Left = WD_SHAPE_CENTER
    shp.Top = WD_SHAPE_CENTER
    return shp


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    text = 'DRAFT'
    if '--text' in sys.argv:
        text = sys.argv[sys.argv.index('--text') + 1]

    if args:
        src = PAPER / args[0]
    else:
        drafts = sorted(PAPER.glob('draft_v*.docx'),
                        key=lambda p: int(''.join(c for c in p.stem if c.isdigit())))
        src = drafts[-1]
        print('no target named; using the newest draft: %s' % src.name)
    if not src.exists():
        sys.exit('no such file: %s' % src)

    work = PAPER / (src.stem + '_watermarked.docx')
    out = PAPER / (src.stem + '_DRAFT.pdf')
    shutil.copy2(src, work)

    word = win32.gencache.EnsureDispatch('Word.Application')
    word.Visible = False
    word.DisplayAlerts = 0
    doc = None
    try:
        doc = word.Documents.Open(str(work), ReadOnly=False,
                                  AddToRecentFiles=False)
        placed = 0
        for si in range(1, doc.Sections.Count + 1):
            sec = doc.Sections(si)
            for hi in (WD_HEADER_PRIMARY, WD_HEADER_FIRST, WD_HEADER_EVEN):
                hdr = sec.Headers(hi)
                # A linked header already shows the previous section's shape;
                # adding another would stack two watermarks on the same page.
                if si > 1 and hdr.LinkToPrevious:
                    continue
                if hi != WD_HEADER_PRIMARY and not (
                        sec.PageSetup.DifferentFirstPageHeaderFooter
                        or doc.PageSetup.OddAndEvenPagesHeaderFooter):
                    continue
                add_watermark(hdr, text, placed + 1)
                placed += 1

        doc.Save()
        doc.ExportAsFixedFormat(
            OutputFileName=str(out),
            ExportFormat=WD_EXPORT_PDF,
            OpenAfterExport=False,
            OptimizeFor=0,               # print quality
            Range=0,                     # whole document
            Item=0,                      # document contents, not markup
            IncludeDocProps=True,
            KeepIRM=True,
            CreateBookmarks=0,
            DocStructureTags=True,
            BitmapMissingFonts=True,
            UseISO19005_1=False)
        pages = doc.ComputeStatistics(2)   # wdStatisticPages
    finally:
        if doc is not None:
            doc.Close(SaveChanges=0)
        word.Quit()

    print('source     : %s (unmodified)' % src.name)
    print('watermark  : "%s" on %d section header(s)' % (text, placed))
    print('pages      : %d' % pages)
    print('PDF        : %s  (%.1f MB)' % (out.name, out.stat().st_size / 1e6))
    print('working copy kept at %s' % work.name)


if __name__ == '__main__':
    main()
