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

TITLE = ("Reconstruction-Free Signal Energy Estimation From Tight-Frame "
         "Telemetry Under Packet Erasures")


def slugify(text: str) -> str:
    """Title -> filename stem: lowercase, underscores, nothing else."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_")


SLUG = slugify(TITLE)
RUNNING_HEAD = "IEEE Sensors Journal"
CORRESPONDING = "Corresponding author: Altay Brusan (altay.bn@gmail.com)"


# ------------------------------------------------------------------ inputs --

DRAFT_RE = re.compile(r"^draft_v(\d+)\.md$")
SUPPLEMENT = PAPER / "supplement" / "supplement.md"
FIGURES = PAPER / "figures"
GUIDELINES = PAPER / "guidelines"
REVIEW = PAPER / "review"


# ----------------------------------------------------------------- outputs --

IEEE_DIR = PAPER / "ieee"
IEEE_TEMPLATE = IEEE_DIR / "template" / "trans_jour_ieee_canada.docx"
IEEE_DOCX = IEEE_DIR / (SLUG + ".docx")
IEEE_PDF = IEEE_DIR / (SLUG + ".pdf")
IEEE_SUPP_DOCX = IEEE_DIR / (SLUG + "_supplement.docx")
IEEE_SUPP_PDF = IEEE_DIR / (SLUG + "_supplement.pdf")

ELSEVIER_DIR = PAPER / "elsevier"
ELS_DOCX = ELSEVIER_DIR / (SLUG + ".docx")
ELS_PDF = ELSEVIER_DIR / (SLUG + ".pdf")
HIGHLIGHTS = ELSEVIER_DIR / "highlights.docx"

MANIFEST = PAPER / "build_manifest.json"


# ------------------------------------------------------------------- tools --

PANDOC = os.environ.get("PANDOC") or shutil.which("pandoc") or "pandoc"
SCRATCH = Path(os.environ.get("TIGHT_FRAME_SCRATCH")
               or (tempfile.gettempdir() + os.sep + "tight-frame-build"))


# -------------------------------------------------------- draft discovery ---

def find_drafts(paper: Path | None = None) -> list[Path]:
    """Every draft_v<N>.md at the paper ROOT, oldest first.

    Non-recursive by design: a draft that has found its way into ieee/ or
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
