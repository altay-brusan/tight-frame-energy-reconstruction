#!/usr/bin/env python3
"""check_language.py — hold the manuscript to rulebook A5 and A5b.

WHY. Two of the author's standing rules govern prose rather than content, and
neither can be checked by reading:

  A5   no defensive or apologetic sentences, and NO ANTICIPATION OF A REFEREE.
       The rhetorical-question form counts: "A reader may ask", "One might
       object", "A reviewer will notice". A paper is not a response letter.
       A1 separately bans the first person.

  A5b  plain sentences, on the model of the target journal. Its two sample
       articles run 22.3 and 27.9 words to the sentence. The targets are no body
       sentence over 45 words, under a tenth over 35, and one idea to a
       sentence, with semicolons splicing two independent claims made full
       stops.

Both rules were added on 20 Aug 2026 after a language pass found the mean
already inside the sample band at 26.9 words while a quarter of sentences ran
past 35 and the longest reached 100. The MEAN was never the defect; the TAIL
was. This script measures the tail, because a mean will not show it.

WHAT IT DOES NOT DO. It does not rewrite. Splitting a sentence can separate a
number from the condition that governs it, which A5b explicitly does not
license, so every split is a judgement made by hand. This reports; a person
edits.

Counting: inline math collapses to one token, display-math lines, table rows and
figure and table captions are excluded, and only the body between the first
numbered section and the references is measured. Front matter is governed by A4
instead, which caps the abstract at 150-250 words.

Invoke:  py -3 check_language.py [draft_v19.md] [--list] [--over N]
Output:  the measured bands against the targets, the offending sentences with
         their line numbers under --list, and a non-zero exit status if a hard
         target is missed.
"""
import argparse
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_config as conf                                   # noqa: E402

# --- A5b targets -------------------------------------------------------------
HARD_CAP = 45          # no body sentence may exceed this
SOFT_CAP = 35          # and under a tenth may exceed this
SOFT_SHARE = 0.10
SAMPLE_MEANS = (22.3, 27.9)      # the two target-journal articles

# --- A5 / A1: constructions that must not appear ----------------------------
BANNED = [
    (r'\ba reader (?:may|might|will|could)\b', 'A5 anticipating a reader'),
    (r'\ba reviewer (?:may|might|will|would|could)\b', 'A5 anticipating a reviewer'),
    (r'\ba referee (?:may|might|will|would|could)\b', 'A5 anticipating a referee'),
    (r'\bone (?:might|may) (?:ask|object|wonder)\b', 'A5 rhetorical anticipation'),
    (r'\bit (?:might|may) be (?:said|objected|argued)\b', 'A5 rhetorical anticipation'),
    (r'\bwe claim no\b', 'A5 defensive concession'),
    (r'\b(?:we|our|us)\b', 'A1 first person'),
]

MATHY = re.compile(r'^\s*(\\|\$|[A-Za-z]\s*=)')


def body_sentences(path):
    """(words, line_number, text) for every prose sentence in the body."""
    lines = Path(path).read_text(encoding='utf-8').split('\n')
    try:
        start = next(i for i, l in enumerate(lines) if re.match(r'^##\s+[IVX]+\.', l))
        end = next(i for i, l in enumerate(lines) if l.startswith('## References'))
    except StopIteration:
        raise conf.BuildError('cannot find the body of %s: expected a "## I." '
                              'heading and a "## References" heading' % path)

    out = []
    for i in range(start, end):
        l = lines[i]
        if (not l.strip() or l.startswith('#') or l.startswith('|')
                or l.startswith('**Fig') or l.startswith('**TABLE')
                or l.startswith('*') or MATHY.match(l)):
            continue
        txt = re.sub(r'\$[^$]*\$', 'X', l)                    # inline math -> 1 token
        for s in re.split(r'(?<=[.!?])\s+', txt):
            s = s.strip()
            if len(s.split()) > 3:
                out.append((len(s.split()), i + 1, s))
    return out


def banned_hits(path):
    text = Path(path).read_text(encoding='utf-8')
    body = text[text.find('## I.'):text.find('## References')]
    hits = []
    for pat, why in BANNED:
        for m in re.finditer(pat, body, re.I):
            line = body.count('\n', 0, m.start()) + text[:text.find('## I.')].count('\n') + 1
            hits.append((why, m.group(0), line))
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('draft', nargs='?', help='default: the one draft on disk')
    ap.add_argument('--list', action='store_true', help='print the offending sentences')
    ap.add_argument('--over', type=int, default=None, help='list sentences over N words')
    a = ap.parse_args(argv)

    path = Path(a.draft) if a.draft else conf.current_draft()
    if not path.is_absolute():
        path = conf.PAPER / path

    if not path.is_file():
        print('no such draft: %s' % path)
        return 2

    try:
        sents = body_sentences(path)
    except conf.BuildError as e:
        print(str(e))
        return 2
    if not sents:
        print('no body sentences found in %s' % path.name)
        return 2
    w = [n for n, _, _ in sents]
    over_hard = [s for s in sents if s[0] > HARD_CAP]
    over_soft = [s for s in sents if s[0] > SOFT_CAP]
    share = len(over_soft) / len(sents)
    semis = [s for s in sents if ';' in s[2]]
    hits = banned_hits(path)

    print('%s — rulebook A5 and A5b' % path.name)
    print('  body sentences   %d' % len(sents))
    print('  mean words       %.1f          target band %.1f-%.1f (the sample articles)'
          % (statistics.mean(w), *SAMPLE_MEANS))
    print('  median           %d' % statistics.median(w))
    print('  longest          %d' % max(w))

    ok_hard = not over_hard
    ok_soft = share <= SOFT_SHARE
    ok_a5 = not hits
    print('  over %d words     %-4d         target 0                     %s'
          % (HARD_CAP, len(over_hard), 'PASS' if ok_hard else 'FAIL'))
    print('  over %d words     %-4d (%4.1f%%)  target under %.0f%%            %s'
          % (SOFT_CAP, len(over_soft), 100 * share, 100 * SOFT_SHARE,
             'PASS' if ok_soft else 'over'))
    print('  semicolons       %-4d         review each: A5b makes a splice a full stop'
          % len(semis))
    print('  A5 / A1          %-4d         target 0                     %s'
          % (len(hits), 'PASS' if ok_a5 else 'FAIL'))

    if hits:
        print('\nA5 / A1 violations:')
        for why, frag, line in hits:
            print('  line %-5d %-28s %r' % (line, why, frag))

    if a.list or a.over is not None:
        cap = a.over if a.over is not None else HARD_CAP
        rows = sorted([s for s in sents if s[0] > cap], key=lambda s: -s[0])
        print('\n%d sentence(s) over %d words:' % (len(rows), cap))
        for n, line, s in rows:
            print('\n  [%3d w  line %d]  %s' % (n, line, re.sub(r'\s+', ' ', s)))

    if not (ok_hard and ok_a5):
        print('\nA hard target is missed. Split by hand: a split that separates a '
              'number from the condition governing it is not licensed by A5b.')
        return 1
    if not ok_soft:
        print('\nHard targets met. The %d-word band is over its share; the remaining '
              'cases are usually ones where splitting would cost a qualification.'
              % SOFT_CAP)
    return 0


if __name__ == '__main__':
    sys.exit(main())
