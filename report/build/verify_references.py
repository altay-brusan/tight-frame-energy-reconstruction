#!/usr/bin/env python3
"""verify_references.py — check every DOI in the manuscript against CrossRef.

WHY. A fabricated or misattributed citation is a desk-rejection risk, and IEEE
reviewers do check. This resolves each DOI through the CrossRef REST API and
compares the returned title and year with what the reference list claims, so
that a wrong DOI, a transposed year or an invented entry is caught mechanically
rather than by eye.

It verifies METADATA, not access: it does not download PDFs, most of which sit
behind publisher paywalls. Entries with no DOI (standards, RFCs, technical
reports, some proceedings) cannot be checked this way and are listed for manual
confirmation.

Invoke:  py -3 verify_references.py [draft_v9.md]
Output:  a per-reference verdict, and a non-zero exit status if anything fails.
"""
import json
import re
import os
import sys
import time
import urllib.error
import urllib.request

# CrossRef's polite pool asks for a contact address. None is built in: set the
# environment variable CROSSREF_MAILTO to send one, or leave it unset.
MAILTO = os.environ.get('CROSSREF_MAILTO', '')


def norm(s):
    """Lowercase, strip accents/punctuation so titles compare fairly."""
    s = s.lower()
    s = s.replace('–', '-').replace('—', '-').replace('’', "'")
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def similar(a, b):
    """Token overlap, symmetric enough for a title check."""
    ta, tb = set(norm(a).split()), set(norm(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def crossref(doi):
    req = urllib.request.Request(
        'https://api.crossref.org/works/' + urllib.parse.quote(doi),
        headers={'User-Agent': 'tight-frame-ref-check/1.0'
                 + (' (mailto:%s)' % MAILTO if MAILTO else '')})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)['message']


def main(path='draft_v9.md'):
    src = open(path, encoding='utf-8').read()
    refs = src[src.index('## References'):]
    entries = re.findall(r'^\[(\d+)\]\s+(.+)$', refs, re.M)

    ok = mismatch = nodoi = failed = 0
    problems = []

    for num, text in entries:
        m = re.search(r'10\.\d{4,9}/\S+', text)
        doi = m.group(0).rstrip('.,;)]*') if m else None
        tm = re.search(r'"([^"]+)"', text)
        claim_title = tm.group(1) if tm else None
        ym = re.search(r'\b(19|20)\d{2}\b', text)
        claim_year = int(ym.group(0)) if ym else None

        if not doi:
            nodoi += 1
            problems.append(('NO DOI', num, claim_title or text[:60]))
            print('  [%-2s] NO DOI  - verify by hand: %s' % (num, (claim_title or text)[:62]))
            continue

        try:
            md = crossref(doi)
        except urllib.error.HTTPError as e:
            failed += 1
            problems.append(('DOI NOT FOUND', num, doi))
            print('  [%-2s] *** DOI DOES NOT RESOLVE (%s): %s' % (num, e.code, doi))
            continue
        except Exception as e:
            failed += 1
            problems.append(('LOOKUP ERROR', num, doi))
            print('  [%-2s] lookup error (%s): %s' % (num, type(e).__name__, doi))
            continue

        got_title = (md.get('title') or [''])[0]
        got_year = (md.get('issued', {}).get('date-parts') or [[None]])[0][0]
        sim = similar(claim_title or '', got_title)

        bad = []
        if claim_title and sim < 0.6:
            bad.append('TITLE MISMATCH')
        if claim_year and got_year and abs(claim_year - got_year) > 1:
            bad.append('YEAR %s vs %s' % (claim_year, got_year))

        if bad:
            mismatch += 1
            problems.append((', '.join(bad), num, got_title[:60]))
            print('  [%-2s] *** %s' % (num, ', '.join(bad)))
            print('         claimed : %s (%s)' % ((claim_title or '?')[:66], claim_year))
            print('         crossref: %s (%s)' % (got_title[:66], got_year))
        else:
            ok += 1
            print('  [%-2s] ok  %s (%s)' % (num, got_title[:60], got_year))
        time.sleep(0.2)                       # be polite to the API

    print('\n%d verified, %d mismatched, %d unresolvable, %d without a DOI'
          % (ok, mismatch, failed, nodoi))
    if problems:
        print('\nneeding attention:')
        for kind, num, what in problems:
            print('  [%-2s] %-14s %s' % (num, kind, what))
    return 1 if (mismatch or failed) else 0


if __name__ == '__main__':
    import urllib.parse
    sys.exit(main(*sys.argv[1:]))
