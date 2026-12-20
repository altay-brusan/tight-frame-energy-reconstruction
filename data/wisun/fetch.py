"""Fetch the IEEE 802.15.4g industrial packet traces used for trace-driven loss.

Source: P. Tuset-Peiro, X. Vilajosana et al., Universitat Oberta de Catalunya
(WINE group), https://github.com/wine-uoc/wisun_traces . Eleven nodes in an
industrial warehouse, 99 days; every minute each node sends one packet number
three times on each of three IEEE 802.15.4g physical layers (SUN-FSK,
SUN-OQPSK, SUN-OFDM), without acknowledgment. A row of data_<node>.csv is one
(pkt_number, pkt_retry) transmission that at least one physical layer
received; an empty RSSI column means that layer lost it, and a missing row
means all three did.

Cite: P. Tuset-Peiro, R. D. Gomes, P. Thubert, E. Cuerva, E. Egusquiza and X.
Vilajosana, "A dataset to evaluate IEEE 802.15.4g SUN for dependable low-power
wireless communications in industrial scenarios," Data 5(3) 64, 2020,
doi:10.3390/data5030064, and the repository. The repository carries no licence file; the files are not
redistributed here.

    py -3 data/wisun/fetch.py
"""
import hashlib
import urllib.request
from pathlib import Path

NODES = ["5653", "55ad", "55e4", "5599", "55dd", "5565", "560b", "5632", "55b3", "5563", "630a"]
BASE = "https://raw.githubusercontent.com/wine-uoc/wisun_traces/master/"
RAW = Path(__file__).resolve().parent / "raw"


def main():
    RAW.mkdir(exist_ok=True)
    lines = []
    for nd in NODES:
        f = RAW / f"data_{nd}.csv"
        if not f.is_file():
            print("download", f.name, flush=True)
            tmp = f.with_suffix(".part")
            urllib.request.urlretrieve(BASE + f.name, tmp)
            tmp.rename(f)
        lines.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n")
    (RAW / "sha256.txt").write_text("".join(lines))
    print("ok:", len(NODES), "nodes")


if __name__ == "__main__":
    main()
