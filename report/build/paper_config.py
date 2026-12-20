"""
paper_config.py -- every path, name and title the manuscript build reads or writes.

Artifact component: report/build/.

WHY THIS EXISTS.  The paper's title used to live in three places at once: as the
H1 of the draft, as a TITLE constant in build_elsevier.py, and -- because that
constant was also the output filename -- as the name of the file on disk. They
disagreed. So did the two builds' idea of where anything lived. One module now
owns all of it, and the other scripts import it.

THE ONE RULE THAT KEEPS THIS SAFE: this module imports nothing from its own
directory. build_elsevier imports build_ieee, so anything importing back the
other way would close a cycle. The dependency graph is a strict DAG:

    paper_config <- build_ieee <- build_elsevier
          ^              ^              ^
          +-- export_pdf +--- publish --+

All five files must stay in this directory: build_elsevier reaches into
build_ieee for preprocess(), strip_sentinel() and set_table_borders() via a
sys.path insert on its own location.

Invoke:  imported, not run.  `py paper_config.py` prints the resolved paths,
         which is the quickest way to see where a build will read and write.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path


class BuildError(Exception):
    """A build cannot proceed. publish.py maps this to a non-zero exit.

    Raised instead of printing and continuing. Several failures in the original
    scripts printed a complaint and exited 0, which left the author with a
    prompt back and a file on disk that looked freshly built and was not.
    """


# ---------------------------------------------------------------- location --

def artifact_root(start: Path) -> Path:
    """The directory holding firmware/ and results/ -- the repository root.

    Found by marker rather than by counting parents, so moving a script one
    level cannot silently redirect every path below it.
    """
    for p in (start, *start.parents):
        if (p / "firmware").is_dir() and (p / "results").is_dir():
            return p
    raise BuildError("cannot find the artifact root above " + str(start))


BUILD = Path(__file__).resolve().parent
REPO = artifact_root(BUILD)


def paper_dir() -> Path:
    """The manuscript tree, which lives OUTSIDE this repository.

    The repository holds the measurements and the renderers; the .md sources,
    the template and the built submissions live beside it. TIGHT_FRAME_PAPER
    overrides, which is how a second checkout builds against its own paper.
    """
    env = os.environ.get("TIGHT_FRAME_PAPER")
    return Path(env) if env else REPO.parent / "paper"


PAPER = paper_dir()


# ---------------------------------------------------------------- identity --

def read_title(draft: Path | None = None, venue: str | None = None) -> str:
    """The paper's title, read from the draft's H1.

    Not held here as a constant. It used to be, and the copy drifted: the draft
    said one thing, this file another, and the filename a third. The draft is
    the manuscript, so the draft owns the title, and everything else -- the
    on-page title of each build, the filename stem of every output -- follows
    from it.

    THE TWO VENUES NO LONGER SHARE A TITLE. The IEEE build targets Transactions
    on Instrumentation and Measurement, whose scope note asks for the
    contribution in I&M terms; the Elsevier build keeps its telemetry title. The
    H1 is therefore venue-conditional like the abstracts, and `venue` selects
    which one is read. With no venue the first H1 in the file is returned, which
    is the canonical name used for the supplement.
    """
    d = Path(draft) if draft else None
    if d is None:
        try:
            d = current_draft()
        except BuildError:
            return "Untitled"
    text = d.read_text(encoding="utf-8")
    if venue:
        text = apply_venue_tags(text, venue, d.name)
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    raise BuildError("no '# ' title line in %s%s"
                     % (d, " for venue %s" % venue if venue else ""))


def slugify(text: str) -> str:
    """Title -> filename stem: lowercase, underscores, nothing else."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_")


# The IEEE build targets Transactions on Signal and Information Processing
# over Networks (TSIPN) since 20 Dec 2026, after TIM returned the paper as
# reject-and-resubmit. The running head is what a referee sees on every page:
# it said "IEEE Sensors Journal" until 20 Aug 2026 and TIM until 20 Dec 2026.
RUNNING_HEAD = "IEEE Transactions on Signal and Information Processing over Networks"


# ------------------------------------------------------------------ inputs --

DRAFT_RE = re.compile(r"^draft_v(\d+)\.md$")
SUPP_DIR = PAPER / "supplement"
SUPPLEMENT = SUPP_DIR / "supplement.md"
FIGURES = PAPER / "figures"
GUIDELINES = PAPER / "guidelines"
REVIEW = PAPER / "review"


# ----------------------------------------------------------------- outputs --

# The IEEE venue's folder is named for the journal. paper/tim/ is the frozen
# record of the TIM submission and its returns; nothing builds into it.
IEEE_DIR = PAPER / "tsipn"
IEEE_TEMPLATE = IEEE_DIR / "template" / "trans_jour_ieee_canada.docx"
# output paths are built at the bottom, once SLUG is known

# The supplement is built beside its own source, not into a journal folder. It
# is one document serving two venues by different routes -- uploaded alongside
# the IEEE manuscript, and appended into the Elsevier one -- so filing it under
# either would have made it look like that venue's property.

ELSEVIER_DIR = PAPER / "elsevier"
HIGHLIGHTS = ELSEVIER_DIR / "highlights.docx"

MANIFEST = PAPER / "build_manifest.json"



# ------------------------------------------------------- venue conditionals --
#
# One draft serves both venues. Where they genuinely differ -- the abstract
# length band, the keyword vocabulary -- the difference is marked in the
# markdown itself rather than held as a string in a build script, so that both
# versions are visible side by side in the file an author edits.
#
#     <!-- #IEEE -->        ... only in the IEEE build ...     <!-- #END_IEEE -->
#     <!-- #ELSEVIER -->    ... only in the Elsevier build ... <!-- #END_ELSEVIER -->
#
# Untagged text goes to every venue, which is nearly all of the paper. The
# markers are HTML comments, so the draft still renders correctly in any
# markdown viewer and the tags are invisible in it.
#
# Deliberately NOT supported: nesting, and unknown venue names. Both raise.
# A conditional you cannot see the end of is how the wrong half of a document
# ships, and the whole point of this mechanism is that a reader of the markdown
# can see exactly what each venue receives.

# "highlights" is not a venue. It is a recognised tag so that the block is
# dropped from BOTH manuscripts -- the highlights are a separate Elsevier upload,
# not part of any body text -- while read_highlights() pulls it out by name.
VENUES = ("ieee", "elsevier", "highlights")

_TAG_RE = re.compile(r"[ \t]*<!--\s*#(END_)?([A-Za-z_][A-Za-z0-9_]*)\s*-->[ \t]*\n?")


def venue_tags(text: str) -> list[tuple[int, bool, str, int]]:
    """Every marker as (position, is_end, venue, line_number)."""
    out = []
    for m in _TAG_RE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        out.append((m.start(), bool(m.group(1)), m.group(2).lower(), line))
    return out


def check_venue_tags(text: str, where: str = "") -> list[str]:
    """Every structural problem with the conditionals, as readable messages."""
    problems, open_tag = [], None
    for _pos, is_end, venue, line in venue_tags(text):
        if venue not in VENUES:
            problems.append("%s line %d: unknown venue #%s -- expected one of %s"
                            % (where, line, venue.upper(),
                               ", ".join(v.upper() for v in VENUES)))
            continue
        if not is_end:
            if open_tag:
                problems.append(
                    "%s line %d: #%s opened while #%s is still open at line %d "
                    "-- conditionals may not nest"
                    % (where, line, venue.upper(), open_tag[0].upper(), open_tag[1]))
            open_tag = (venue, line)
        else:
            if not open_tag:
                problems.append("%s line %d: #END_%s with nothing open"
                                % (where, line, venue.upper()))
            elif open_tag[0] != venue:
                problems.append("%s line %d: #END_%s closes #%s opened at line %d"
                                % (where, line, venue.upper(),
                                   open_tag[0].upper(), open_tag[1]))
                open_tag = None
            else:
                open_tag = None
    if open_tag:
        problems.append("%s line %d: #%s is never closed"
                        % (where, open_tag[1], open_tag[0].upper()))
    return problems


def apply_venue_tags(text: str, venue: str, where: str = "") -> str:
    """Keep this venue's blocks, drop the others, remove every marker.

    Raises on any structural problem rather than guessing: a mismatched tag
    means someone is about to ship the wrong half of a document.
    """
    venue = venue.lower()
    if venue not in VENUES:
        raise BuildError("unknown venue %r -- expected one of %s"
                         % (venue, ", ".join(VENUES)))
    problems = check_venue_tags(text, where)
    if problems:
        raise BuildError("venue conditionals are malformed:\n  "
                         + "\n  ".join(problems))

    out, pos, drop_from = [], 0, None
    for m in _TAG_RE.finditer(text):
        is_end, tag = bool(m.group(1)), m.group(2).lower()
        if not is_end:
            if tag == venue:
                out.append(text[pos:m.start()])          # keep, drop the marker
            else:
                out.append(text[pos:m.start()])
                drop_from = m.end()                      # skip to the closer
            pos = m.end()
        else:
            if drop_from is not None:
                pos = m.end()                            # discard the block
                drop_from = None
            else:
                out.append(text[pos:m.start()])
                pos = m.end()
    out.append(text[pos:])
    return "".join(out)


# ------------------------------------------------------------------- tools --

PANDOC = os.environ.get("PANDOC") or shutil.which("pandoc") or "pandoc"
SCRATCH = Path(os.environ.get("TIGHT_FRAME_SCRATCH")
               or (tempfile.gettempdir() + os.sep + "tight-frame-build"))


# -------------------------------------------------------- draft discovery ---

def find_drafts(paper: Path | None = None) -> list[Path]:
    """Every draft_v<N>.md at the paper ROOT, oldest first.

    Non-recursive by design: a draft that has found its way into tsipn/ or
    elsevier/ is an accident, and must never become a build source.

    Files that look like drafts but do not match draft_v<N>.md -- an editor's
    `draft_v11 (copy).md`, a `draft_vfinal.md` -- are reported and skipped. The
    original code sorted on a regex group without checking the match, so one
    stray save raised AttributeError before any build began.
    """
    p = Path(paper or PAPER)
    good, odd = [], []
    for f in sorted(p.glob("draft_v*.md")):
        m = DRAFT_RE.match(f.name)
        if m:
            good.append((int(m.group(1)), f))
        else:
            odd.append(f.name)
    if odd:
        print("  (ignoring %d file(s) that are not draft_v<N>.md: %s)"
              % (len(odd), ", ".join(odd)))
    return [f for _, f in sorted(good)]


def current_draft(paper: Path | None = None) -> Path:
    """The one draft. Exactly one is expected; more than one is an error.

    Only one draft lives on disk -- git holds the history -- so two present at
    once means a revision was left half-finished: the new one written, the old
    one not yet removed. Building the wrong source silently is worse than
    stopping, because the output looks right.
    """
    ds = find_drafts(paper)
    if not ds:
        raise BuildError(
            "no draft_v<N>.md in %s\n"
            "The build needs one markdown source at the paper root. Set "
            "TIGHT_FRAME_PAPER if the paper tree is elsewhere." % (paper or PAPER))
    if len(ds) > 1:
        raise BuildError(
            "%d drafts present: %s\n"
            "Only one draft is kept on disk; git holds the rest. This usually "
            "means a revision stopped half way -- the new draft was written and "
            "the old one not removed. Commit, delete the old one, and re-run."
            % (len(ds), ", ".join(d.name for d in ds)))
    return ds[0]


def draft_version(paper: Path | None = None) -> int:
    return int(DRAFT_RE.match(current_draft(paper).name).group(1))


# The title and the slug are DERIVED, not declared. Every output filename and
# both on-page titles come from the draft's H1, so there is exactly one place
# the paper is named.
TITLE = read_title()                       # canonical: the supplement's name
SLUG = slugify(TITLE)

# Each venue prints its own title, so each names its own file. A reader picking
# up paper/tsipn/ should not find it named after the Elsevier paper.
IEEE_TITLE = read_title(venue="ieee")
IEEE_SLUG = slugify(IEEE_TITLE)
ELS_TITLE = read_title(venue="elsevier")
ELS_SLUG = slugify(ELS_TITLE)
# The draft owns this line, inside each venue's own block. It is kept here only
# because build_elsevier still imports the name; nothing prints it any more.
CORRESPONDING = "Corresponding author: Altay Brusan (altay.brusan@bogazici.edu.tr)"


IEEE_DOCX = IEEE_DIR / (IEEE_SLUG + ".docx")
IEEE_PDF = IEEE_DIR / (IEEE_SLUG + ".pdf")
SUPP_DOCX = SUPP_DIR / (IEEE_SLUG + "_supplement.docx")
SUPP_PDF = SUPP_DIR / (IEEE_SLUG + "_supplement.pdf")
ELS_DOCX = ELSEVIER_DIR / (ELS_SLUG + ".docx")
ELS_PDF = ELSEVIER_DIR / (ELS_SLUG + ".pdf")


# --------------------------------------------- content read from the draft --

def read_highlights(draft: Path | None = None) -> list[str]:
    """The Elsevier highlights, out of the draft's #HIGHLIGHTS block.

    They are a separate upload rather than part of the manuscript, so the block
    is stripped from both venue builds and read only here. Keeping them in the
    draft means an author edits them beside the abstract they summarise, rather
    than in a Python list inside the measurement repository.
    """
    d = Path(draft) if draft else current_draft()
    text = d.read_text(encoding="utf-8")
    m = re.search(r"<!--\s*#HIGHLIGHTS\s*-->(.*?)<!--\s*#END_HIGHLIGHTS\s*-->",
                  text, re.S)
    if not m:
        raise BuildError("no #HIGHLIGHTS block in %s" % d.name)
    bullets = [ln[2:].strip() for ln in m.group(1).splitlines()
               if ln.startswith("- ")]
    if not bullets:
        raise BuildError("#HIGHLIGHTS block in %s has no '- ' bullets" % d.name)
    return bullets


# ----------------------------------------------------------------- helpers --

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_writable(path: Path) -> bool:
    """True if `path` can be replaced -- absent, or not held open by Word."""
    if not path.exists():
        return True
    try:
        with open(path, "r+b"):
            return True
    except (PermissionError, OSError):
        return False


if __name__ == "__main__":
    print("title    :", TITLE)
    print("slug     :", SLUG)
    print("ieee     :", IEEE_TITLE)
    print("elsevier :", ELS_TITLE)
    print("repo     :", REPO)
    print("paper    :", PAPER, "" if PAPER.is_dir() else "  (MISSING)")
    for name in ("SUPPLEMENT", "FIGURES", "IEEE_TEMPLATE", "IEEE_DIR", "ELSEVIER_DIR"):
        v = globals()[name]
        print("%-9s: %s%s" % (name.lower(), v, "" if v.exists() else "  (MISSING)"))
    print("pandoc   :", PANDOC)
    try:
        print("draft    :", current_draft().name, "(v%d)" % draft_version())
    except BuildError as e:
        print("draft    : ERROR --", e)
