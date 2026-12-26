"""
export_pdf.py -- turn a .docx into a .pdf at any path.

Artifact component: report/build/.

WHY THIS IS ITS OWN MODULE.  The only converter in the project was
make_draft_pdf.py, which globbed drafts out of the paper root, forced its output
back there, and stamped a DRAFT watermark on every page. A submission needs the
opposite: a clean PDF written beside its .docx in a journal folder whose entire
contents get uploaded. Watermarking is gone, make_draft_pdf.py with it, and the
conversion now takes explicit paths.

Input:   a .docx that Word can open.
Output:  a .pdf wherever the caller asks.
Invoke:  from publish.py, or `py export_pdf.py <docx> [-o <pdf>]`.

REQUIRES MICROSOFT WORD, through pywin32. That is not a free choice: the IEEE
build already depends on Word to relink its running heads, and the alternative
converters render OMML display equations differently, so a LibreOffice PDF would
disagree with the .docx an editor receives. A PDF that disagrees with its source
is worse than no PDF.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_config as conf                                    # noqa: E402

BuildError = conf.BuildError

WD_EXPORT_PDF = 17
WD_STAT_PAGES = 2


def _win32():
    """Import pywin32 at call time, not import time.

    publish.py --no-pdf must work on a machine without Word, and this module is
    imported unconditionally.
    """
    try:
        import win32com.client as win32
        return win32
    except ImportError:
        raise BuildError(
            "PDF export needs Microsoft Word through pywin32.\n"
            "  py -m pip install pywin32\n"
            "Or pass --no-pdf to build the .docx only.")


class WordSession:
    """One Word instance for a batch of exports.

    publish.py produces three PDFs. Starting Word three times costs three
    startups and gives three chances for a COM dispatch to fail; the session is
    opened once and closed in a finally, even when an export raises.
    """

    def __init__(self):
        self.word = None

    def __enter__(self):
        win32 = _win32()
        try:
            self.word = win32.gencache.EnsureDispatch('Word.Application')
        except Exception as e:                                  # noqa: BLE001
            raise BuildError('could not start Word through COM: %s' % e)
        self.word.Visible = False
        self.word.DisplayAlerts = 0
        return self

    def __exit__(self, *exc):
        if self.word is not None:
            try:
                self.word.Quit()
            except Exception:                                   # noqa: BLE001
                pass
            self.word = None
        return False

    def export(self, src, out=None):
        return docx_to_pdf(src, out, session=self)


def docx_to_pdf(src, out=None, *, session=None):
    """Export `src` to `out`. The source is opened read-only and never modified.

    out defaults to src with a .pdf suffix, which is what makes an arbitrary
    destination free: the caller passes a full path and nothing here rebuilds
    one from the paper root.

    Returns a dict of path, pages and bytes, which publish.py records in the
    build manifest.
    """
    src = Path(src)
    if not src.is_file():
        raise BuildError('no such document: %s' % src)
    out = Path(out) if out else src.with_suffix('.pdf')
    out.parent.mkdir(parents=True, exist_ok=True)
    if not conf.is_writable(out):
        raise BuildError('%s is open -- close it and run again' % out)

    own_session = session is None
    ctx = WordSession() if own_session else None
    word = ctx.__enter__().word if own_session else session.word
    try:
        doc = word.Documents.Open(str(src), ReadOnly=True)
        try:
            # The build writes w:updateFields, which asks Word to recalculate on
            # open. With DisplayAlerts off the prompt is suppressed but the
            # update is not guaranteed, and a stale cross-reference baked into a
            # PDF cannot be fixed afterwards.
            doc.Fields.Update()

            doc.ExportAsFixedFormat(
                OutputFileName=str(out),
                ExportFormat=WD_EXPORT_PDF,
                OpenAfterExport=False,
                OptimizeFor=0,                  # print quality
                IncludeDocProps=True,
                CreateBookmarks=0,
                # Word attaches one MathML file to the PDF for every equation
                # when it writes structure tags, and a reader then lists
                # hundreds of attachments. No venue asks for a tagged PDF.
                DocStructureTags=False)
            pages = int(doc.ComputeStatistics(WD_STAT_PAGES))
        finally:
            doc.Close(SaveChanges=0)
    finally:
        if own_session:
            ctx.__exit__(None, None, None)

    strip_attachments(out)
    restored = restore_full_resolution(out, src)
    return {'path': out, 'pages': pages, 'bytes': out.stat().st_size,
            'images_restored': restored}


def strip_attachments(pdf):
    """Remove every file embedded in the PDF. Returns how many were removed.

    The export above no longer produces any; this is the guard for a Word
    version that attaches them regardless.
    """
    try:
        import fitz
    except ImportError:
        raise BuildError('checking the PDF for attachments needs PyMuPDF: '
                         'py -m pip install pymupdf')
    doc = fitz.open(str(pdf))
    names = list(doc.embfile_names())
    for name in names:
        doc.embfile_del(name)
    if names:
        tmp = Path(str(pdf) + '.tmp')
        doc.save(str(tmp), garbage=3, deflate=True)
        doc.close()
        tmp.replace(pdf)
        print('   attachments removed from the PDF: %d' % len(names))
    else:
        doc.close()
    return len(names)


def restore_full_resolution(pdf, docx):
    """Put the .docx's own pictures back into the PDF Word exported.

    WHY.  TIM's Reviewer 1 called the figures blurred (24 Sep 2026). The figure
    files are 300 to 400 dpi and the .docx carries them unchanged, but Word's
    PDF export downsamples every picture to 200 ppi, and re-encoded one of them
    as JPEG, whatever the document's no-compression setting says. The layout
    Word produced is right and only the pixels are wrong, so each image in the
    PDF is swapped for the .docx picture it was made from, in place.

    Matching is by content, not by order: every PDF image is compared with
    every .docx picture of the same aspect ratio, scaled down to the PDF
    image's size, and the closest wins. A PDF image with no close match is left
    alone and reported, so a picture this cannot place never becomes a wrong
    one. Returns the number of images replaced.
    """
    import io
    import zipfile
    try:
        import fitz
        import numpy as np
        from PIL import Image
    except ImportError:
        raise BuildError('restoring full-resolution figures needs PyMuPDF, '
                         'numpy and Pillow: py -m pip install pymupdf numpy pillow')

    with zipfile.ZipFile(str(docx)) as z:
        media = [z.read(n) for n in z.namelist()
                 if n.startswith('word/media/')
                 and n.lower().endswith(('.png', '.jpg', '.jpeg'))]
    if not media:
        return 0
    cands = []
    for raw in media:
        im = Image.open(io.BytesIO(raw)).convert('L')
        cands.append((raw, im))

    doc = fitz.open(str(pdf))
    done, replaced = set(), 0
    for page in doc:
        for info in page.get_images(full=True):
            xref = info[0]
            if xref in done:
                continue
            done.add(xref)
            pix = fitz.Pixmap(doc, xref)
            if pix.alpha or pix.n not in (1, 3):
                pix = fitz.Pixmap(fitz.csRGB, pix)
            small = Image.frombytes('RGB' if pix.n >= 3 else 'L',
                                    (pix.width, pix.height), pix.samples).convert('L')
            a = np.asarray(small, dtype=float)
            best, best_err = None, None
            for raw, im in cands:
                if im.width <= small.width:
                    continue
                if abs(im.width / im.height - small.width / small.height) > 0.01:
                    continue
                b = np.asarray(im.resize(small.size, Image.LANCZOS), dtype=float)
                err = float(np.mean(np.abs(a - b)))
                if best_err is None or err < best_err:
                    best, best_err = raw, err
            if best is None or best_err > 12.0:
                print('   figure resolution: PDF image %dx%d left as exported '
                      '(no .docx picture matches it)' % (small.width, small.height))
                continue
            page.replace_image(xref, stream=best)
            replaced += 1
    if replaced:
        tmp = Path(str(pdf) + '.tmp')
        doc.save(str(tmp), garbage=3, deflate=True)
        doc.close()
        tmp.replace(pdf)
    else:
        doc.close()
    return replaced


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='export a .docx to .pdf')
    ap.add_argument('src')
    ap.add_argument('-o', '--out')
    a = ap.parse_args()
    try:
        r = docx_to_pdf(a.src, a.out)
    except BuildError as e:
        sys.exit('EXPORT FAILED: %s' % e)
    print('%s  (%d pages, %.1f MB)' % (r['path'], r['pages'], r['bytes'] / 1e6))
