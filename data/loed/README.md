# LoED, the LoRaWAN at the Edge Dataset

Source: L. Bhatia, M. Breza, R. Marfievici and J. A. McCann, "LoED: The LoRaWAN at the edge
dataset," Proc. Third Workshop on Data: Acquisition To Analysis (DATA '20), 2020, pp. 7-8,
doi:10.1145/3419016.3431491. Data: Zenodo record 4121430, doi:10.5281/zenodo.4121430, licence
CC BY 4.0. Nine LoRaWAN gateways in central London, one CSV per day, one row per received uplink.

`fetch.py` downloads the archive (about 400 MB) into `raw/`, records its SHA-256 in
`raw/sha256.txt` and unpacks the daily files. `raw/` is git-ignored: the data are not
redistributed here.

Used by `results/estimator-validation/lora_trace_loss.py`. The data set records receptions and
not transmissions, so the script infers a loss from a gap in a device's frame counter. Its
header states the three assumptions that inference rests on.
