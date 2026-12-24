# IEEE 802.15.4g industrial packet traces

Source: P. Tuset-Peiro, R. D. Gomes, P. Thubert, E. Cuerva, E. Egusquiza and X. Vilajosana,
"A dataset to evaluate IEEE 802.15.4g SUN for dependable low-power wireless communications in
industrial scenarios," Data 5(3) 64, 2020, doi:10.3390/data5030064, and the repository
https://github.com/wine-uoc/wisun_traces . The repository carries no licence file, so the files
are not redistributed here.

`fetch.py` downloads the eleven per-node files into `raw/` and records their SHA-256 in
`raw/sha256.txt`. `raw/` is git-ignored.

Used by `results/estimator-validation/trace_driven_loss.py`. That script makes three assumptions
the data article does not state, and its header repeats them: a transmission is received when
its RSSI field is present, the three physical layers follow each other in the order SUN-FSK,
SUN-OQPSK, SUN-OFDM within a transmit cycle, and `pkt_retry` indexes the three cycles of a
minute. Minutes with no reception cannot be told from node outages and are excluded.
