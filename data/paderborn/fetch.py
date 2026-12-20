"""Fetch the Paderborn bearing subset used by this study and extract only the
recordings it reads.

Source: Paderborn University, Chair of Design and Drive Technology (KAt),
Bearing DataCenter, https://groups.uni-paderborn.de/kat/BearingDataCenter/
Licence: CC BY-NC 4.0, academic use with citation:
  C. Lessmeier, J. K. Kimotho, D. Zimmer and W. Sextro, "Condition monitoring
  of bearing damage in electromechanical drive systems by using motor current
  signals of electric motors: A benchmark data set for data-driven
  classification," PHM Society European Conference, 2016.

Subset: two healthy bearings (K001, K002), two with real outer-race damage
(KA04, KA15) and two with real inner-race damage (KI04, KI14), each under the
four operating settings N15_M07_F10 (reference: 1500 rpm, 0.7 Nm, 1000 N),
N09_M07_F10 (900 rpm), N15_M01_F10 (0.1 Nm) and N15_M07_F04 (400 N). Only
recordings 1 to RECORDINGS of each setting are extracted, to save disk.

Archives and extracted files go to raw/ (git-ignored). The SHA-256 of every
archive is written to raw/sha256.txt and compared on later runs.

    py -3 data/paderborn/fetch.py
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

BASE = "https://groups.uni-paderborn.de/kat/BearingDataCenter/"
BEARINGS = ["K001", "K002", "KA04", "KA15", "KI04", "KI14"]
SETTINGS = ["N15_M07_F10", "N09_M07_F10", "N15_M01_F10", "N15_M07_F04"]
RECORDINGS = 4
RAW = Path(__file__).resolve().parent / "raw"
SEVEN = [Path(r"C:/Program Files/7-Zip/7z.exe"), Path("7z")]


def sevenzip():
    for p in SEVEN:
        if p.is_file() or shutil.which(str(p)):
            return str(p)
    sys.exit("7-Zip not found: it is needed to read the .rar archives")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    RAW.mkdir(exist_ok=True)
    zz = sevenzip()
    sums = {}
    sumfile = RAW / "sha256.txt"
    if sumfile.is_file():
        for line in sumfile.read_text().splitlines():
            h, name = line.split()
            sums[name] = h
    for b in BEARINGS:
        arc = RAW / f"{b}.rar"
        if not arc.is_file():
            print("download", arc.name, flush=True)
            tmp = arc.with_suffix(".part")
            urllib.request.urlretrieve(BASE + arc.name, tmp)
            tmp.rename(arc)
        h = sha256(arc)
        if arc.name in sums and sums[arc.name] != h:
            sys.exit(f"{arc.name}: checksum differs from the recorded one")
        sums[arc.name] = h
        want = [f"{b}/{st}_{b}_{i}.mat" for st in SETTINGS for i in range(1, RECORDINGS + 1)]
        missing = [w for w in want if not (RAW / w).is_file()]
        if missing:
            print("extract", len(missing), "recordings of", b, flush=True)
            subprocess.run([zz, "x", "-y", f"-o{RAW}", str(arc)] + missing,
                           check=True, stdout=subprocess.DEVNULL)
    sumfile.write_text("".join(f"{v}  {k}\n" for k, v in sorted(sums.items())))
    print("ok:", len(BEARINGS), "bearings,", len(SETTINGS), "settings,", RECORDINGS, "recordings each")


if __name__ == "__main__":
    main()
