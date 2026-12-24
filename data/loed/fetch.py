"""Fetch LoED, the LoRaWAN at the Edge Dataset, used for trace-driven loss.

Source: L. Bhatia, M. Breza, R. Marfievici and J. A. McCann, "LoED: The
LoRaWAN at the Edge Dataset," Proc. Third Workshop on Data Acquisition To
Analysis (DATA '20), 2020; Zenodo record 4121430, doi:10.5281/zenodo.4121430,
Creative Commons Attribution 4.0. Nine LoRaWAN gateways in central London
log every uplink they receive: one CSV per day, one row per reception, with
the device address, the gateway, the CRC status and the frame counter.

The archive is about 400 MB. It is downloaded once into raw/, which is not
committed, and unpacked there.

    py -3 data/loed/fetch.py
"""
import hashlib
import urllib.request
import zipfile
from pathlib import Path

URL = ("https://zenodo.org/api/records/4121430/files/"
       "LoED_LoRaWAN_at_edge_dataset.zip/content")
RAW = Path(__file__).resolve().parent / "raw"
ZIP = RAW / "LoED_LoRaWAN_at_edge_dataset.zip"


def main():
    RAW.mkdir(exist_ok=True)
    if not ZIP.is_file():
        print("download", ZIP.name, "(about 400 MB)", flush=True)
        tmp = ZIP.with_suffix(".part")
        req = urllib.request.Request(URL, headers={"User-Agent": "python-urllib"})
        with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        tmp.rename(ZIP)
    h = hashlib.sha256()
    with open(ZIP, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    (RAW / "sha256.txt").write_text(f"{h.hexdigest()}  {ZIP.name}\n")
    with zipfile.ZipFile(ZIP) as z:
        names = [n for n in z.namelist() if n.endswith(".csv") and "__MACOSX" not in n]
        for n in names:
            dst = RAW / Path(n).name
            if not dst.is_file():
                dst.write_bytes(z.read(n))
    print("ok:", len(names), "daily files, sha256", h.hexdigest()[:16])


if __name__ == "__main__":
    main()
