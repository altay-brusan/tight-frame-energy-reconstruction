"""Fetch the ten bearing recordings of the Case Western Reserve University
Bearing Data Center that the estimator is validated against.

Source: https://engineering.case.edu/bearingdatacenter/download-data-file .
The 12 kHz drive-end set at motor load 0 hp: one normal baseline and three
fault locations at three fault diameters each. The files are third-party data
with no stated licence, so they are not redistributed here. Each download is
checked against the SHA-256 of the copy the published results were computed
from, and a file that differs is refused.

Cite: K. A. Loparo, "Bearing data center seeded fault test data," Case Western
Reserve University, Cleveland, OH, USA.

    py -3 data/cwru/fetch.py
"""
import hashlib
import urllib.request
from pathlib import Path

BASE = "https://engineering.case.edu/sites/default/files/"
HERE = Path(__file__).resolve().parent
SHA256 = {
    "97.mat": "16bf48babcf1c7ac224bc1a81cd9eafdb27e42d5cf559761907e067e8eeadf3c",
    "105.mat": "f80b0ea04fd06b372a0eaec7c056543ea37e4bb4727a5b173d2a5bacd2aa9cab",
    "118.mat": "b00628f8dd8d1d930af77fa465d1e5cdb385fe259489053f91f3680bda7f640e",
    "130.mat": "35a095307d0971477049b343a1b5981dde465a58fb7f233ad89b035068c1717d",
    "169.mat": "f5448673725c4ea2735fe7d3fe4b16ad82b217eac6b62c4bf351c4549b0a5229",
    "185.mat": "5bea2c60f177215ba3ec4ae287faf745d7e14aed1a12efe9e37b27c27044bafc",
    "197.mat": "fa571b47cd942f9514a920b403fb7c053cd442bb2963a360a96d0f61432f03e9",
    "209.mat": "9f723d6d9d2eba714c6dc50f99321dffa73d8b1e4d3605675b2c2251511eff80",
    "222.mat": "fcc0ee740fa123b1f4683f555458891719efb2857afd9fdee63e8fde0ed14469",
    "234.mat": "ebcbdb96612e8085bbdbf81f0e5e8e8a8d1a693d1ec559c4894f7792771aa9b2",
}


def main():
    for name, want in SHA256.items():
        f = HERE / name
        if not f.is_file():
            print("download", name, flush=True)
            tmp = f.with_suffix(".part")
            req = urllib.request.Request(BASE + name, headers={"User-Agent": "data-fetch/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                tmp.write_bytes(r.read())
            tmp.rename(f)
        got = hashlib.sha256(f.read_bytes()).hexdigest()
        if got != want:
            raise SystemExit(f"{name}: SHA-256 {got} differs from the recorded {want}")
    print("ok:", len(SHA256), "recordings, checksums match")


if __name__ == "__main__":
    main()
