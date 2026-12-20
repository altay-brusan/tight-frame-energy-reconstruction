"""
publish.py -- one command, both journal submissions, from one draft.

Artifact component: report/build/.

    py publish.py                    build everything from the current draft
    py publish.py --only ieee        or elsevier
    py publish.py --no-pdf           .docx only; does not need Word for export
    py publish.py --no-verify        skip the Word statistics pass
    py publish.py --check            preflight only, build nothing

WHAT IT PRODUCES

    paper/tsipn/<slug>.docx  .pdf             manuscript (IEEE TSIPN)
    paper/supplement/<slug>_supplement.docx  .pdf
    paper/elsevier/<slug>.docx  .pdf          manuscript
    paper/elsevier/highlights.docx
    paper/build_manifest.json

One draft feeds both venues. The supplement is a SEPARATE document: neither
manuscript contains it and neither refers to it, and both venues take it as an
upload alongside. It is built beside its own source rather than into a journal
folder because it is not either venue's property. Nothing in any of the three
folders is hand-made, and deleting them and re-running is a supported operation
-- it is how you check that.

WHY PREFLIGHT COMES FIRST.  Several failures in the original scripts printed a
complaint and let the run exit 0: a missing template, a non-zero pandoc, a target
held open in Word. The author gets a prompt back and a file on disk that looks
freshly built and is not. Everything checkable is checked up front, all failures
are reported together rather than one per run, and a real failure exits non-zero.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_config as conf                                     # noqa: E402

BuildError = conf.BuildError

EXIT_OK, EXIT_USAGE, EXIT_BUILD, EXIT_PREFLIGHT = 0, 1, 2, 3


# ------------------------------------------------------------- preflight ---

def preflight(want_pdf=True):
    """Collect every reason this run cannot succeed, then report them together."""
    bad = []

    try:
        draft = conf.current_draft()
    except BuildError as e:
        bad.append(str(e))
        draft = None

    if not conf.SUPPLEMENT.is_file():
        bad.append('supplement not found: %s' % conf.SUPPLEMENT)
    if not conf.IEEE_TEMPLATE.is_file():
        bad.append('IEEE template not found: %s' % conf.IEEE_TEMPLATE)

    try:
        subprocess.run([conf.PANDOC, '--version'], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        bad.append('pandoc not runnable as %r -- set the PANDOC env var'
                   % conf.PANDOC)

    # A submission whose figures are missing is worse than no submission, so the
    # figures FIGMAP names are checked here rather than warned about mid-build.
    try:
        sys.path.insert(0, str(conf.BUILD))
        import build_ieee as b8
        maps = [b8.FIGMAP] + list(b8.FIGMAP_VENUE.values())
        for figmap in maps:
            for _n, paths in sorted(figmap.items()):
                for p in paths:
                    if not Path(p).is_file():
                        bad.append('figure missing: %s' % p)
    except BuildError as e:
        bad.append('build_ieee did not import: %s' % e)

    # The supplement is a separate document, but a referee reads it beside
    # Tables III and IV all the same. It was a measurement round behind until
    # 19 Aug 2026, so a relapse must stop the build rather than reach them.
    if conf.SUPPLEMENT.is_file():
        stale = conf.SUPPLEMENT.read_text(encoding='utf-8')
        for marker in ('2026-08-14', '14 August 2026 bench', 'exp1-encoder-energy'):
            if marker in stale and 'voided' not in stale[
                    max(0, stale.index(marker) - 400):stale.index(marker) + 400]:
                bad.append('supplement still cites %r outside a "voided" note '
                           '-- reconcile it against the 17 Aug records first'
                           % marker)

    # The supplement is standalone as of 19 Aug 2026: the manuscript neither
    # contains it nor points at it. A citation written back into the draft would
    # send a referee to a document this build does not put in front of them.
    if draft is not None and 'of the supplementary material' in draft.read_text(
            encoding='utf-8'):
        bad.append('%s cites the supplementary material -- the supplement is a '
                   'standalone document the manuscript does not refer to'
                   % draft.name)

    # Only the targets this run will actually write. A PDF held open in a reader
    # does not block a --no-pdf run, and refusing one for that reason stopped a
    # build that would have succeeded.
    targets = [conf.IEEE_DOCX, conf.SUPP_DOCX, conf.ELS_DOCX, conf.HIGHLIGHTS]
    if want_pdf:
        targets += [conf.IEEE_PDF, conf.SUPP_PDF, conf.ELS_PDF]
    for target in targets:
        if not conf.is_writable(target):
            bad.append('locked by another program, close it: %s' % target)

    if want_pdf:
        try:
            import export_pdf
            with export_pdf.WordSession():
                pass
        except BuildError as e:
            bad.append(str(e))

    return draft, bad


# -------------------------------------------------------------- manifest ---

def git_facts(repo: Path) -> dict:
    """HEAD, whether the tree is dirty, and which build files differ from it.

    A manifest recording only the SHA would claim a provenance the working copy
    may not have. The per-file hashes below answer the question even when the
    honest answer is "an uncommitted edit that hashed to this".
    """
    def g(*args):
        r = subprocess.run(['git', '-C', str(repo), *args],
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    head = g('rev-parse', 'HEAD')
    if head is None:
        return {'git_head': None, 'reason': 'git unavailable or not a repository'}
    dirty = g('status', '--porcelain') or ''
    rel = str(conf.BUILD.relative_to(repo)).replace('\\', '/')
    return {
        'git_head': head,
        'git_head_short': head[:7],
        'git_dirty': bool(dirty),
        'git_dirty_build_files': sorted(
            line[3:] for line in dirty.splitlines() if rel in line),
    }


def write_manifest(draft: Path, outputs: list[dict]) -> Path:
    scripts = {p.name: conf.sha256(p)
               for p in sorted(conf.BUILD.glob('*.py'))}
    figures = {p.name: conf.sha256(p)
               for p in sorted(conf.FIGURES.glob('*.png'))}
    man = {
        'schema': 1,
        'built_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'title': conf.TITLE,
        'slug': conf.SLUG,
        'sources': {
            'draft': {'name': draft.name, 'version': conf.draft_version(),
                      'sha256': conf.sha256(draft), 'bytes': draft.stat().st_size},
            'supplement': {'name': conf.SUPPLEMENT.name,
                           'sha256': conf.sha256(conf.SUPPLEMENT),
                           'bytes': conf.SUPPLEMENT.stat().st_size},
            'template': {'name': conf.IEEE_TEMPLATE.name,
                         'sha256': conf.sha256(conf.IEEE_TEMPLATE)},
            'figures': figures,
        },
        'scripts': dict(repo=str(conf.REPO), sha256=scripts, **git_facts(conf.REPO)),
        'outputs': outputs,
    }
    with open(conf.MANIFEST, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(man, fh, indent=2)
        fh.write('\n')
    return conf.MANIFEST


# ----------------------------------------------------------------- build ---

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--only', choices=('ieee', 'elsevier', 'supplement'),
                    help='build one target only')
    ap.add_argument('--no-pdf', action='store_true')
    ap.add_argument('--no-verify', action='store_true')
    ap.add_argument('--check', action='store_true',
                    help='preflight only; build nothing')
    a = ap.parse_args(argv)

    want_pdf = not a.no_pdf
    draft, bad = preflight(want_pdf)
    if bad:
        print('PREFLIGHT FAILED -- nothing was built:')
        for b in bad:
            print('  * ' + b)
        return EXIT_PREFLIGHT
    print('preflight ok: %s, supplement, template, pandoc%s'
          % (draft.name, ', Word' if want_pdf else ''))
    if a.check:
        return EXIT_OK

    import build_ieee as b8
    import build_elsevier as bel
    verify = not a.no_verify
    outputs = []

    def record(path):
        outputs.append({'path': str(Path(path).relative_to(conf.PAPER)).replace('\\', '/'),
                        'sha256': conf.sha256(path),
                        'bytes': Path(path).stat().st_size})

    try:
        if a.only in (None, 'ieee'):
            print('\n=== IEEE manuscript ===')
            record(b8.build(draft, conf.IEEE_DOCX.name, False, verify,
                            out_dir=conf.IEEE_DIR, strict=True))

        # Its own step, and its own folder. The supplement is a document in its
        # own right that the two venues consume differently.
        if a.only in (None, 'supplement'):
            print('\n=== Supplement ===')
            record(b8.build(conf.SUPPLEMENT, conf.SUPP_DOCX.name, True,
                            verify, out_dir=conf.SUPP_DIR, strict=True))

        if a.only in (None, 'elsevier'):
            print('\n=== Elsevier ===')
            record(bel.render(draft, out_dir=conf.ELSEVIER_DIR))
            bel.build_highlights(out_dir=conf.ELSEVIER_DIR)
            record(conf.HIGHLIGHTS)

        if want_pdf:
            print('\n=== PDF ===')
            import export_pdf
            pairs = []
            if a.only in (None, 'ieee'):
                pairs += [(conf.IEEE_DOCX, conf.IEEE_PDF)]
            if a.only in (None, 'supplement'):
                pairs += [(conf.SUPP_DOCX, conf.SUPP_PDF)]
            if a.only in (None, 'elsevier'):
                pairs += [(conf.ELS_DOCX, conf.ELS_PDF)]
            with export_pdf.WordSession() as w:
                for src, out in pairs:
                    r = w.export(src, out)
                    print('   %-58s %2d pages' % (out.name, r['pages']))
                    record(out)
    except BuildError as e:
        print('\nBUILD FAILED: %s' % e)
        return EXIT_BUILD

    man = write_manifest(draft, outputs)
    print('\n=== built from %s ===' % draft.name)
    for o in outputs:
        print('   %-72s %7.2f MB' % (o['path'], o['bytes'] / 1e6))
    print('   %s' % man.relative_to(conf.PAPER))
    print('\nCommit this. Do not push -- the manuscript is unpublished.')
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
