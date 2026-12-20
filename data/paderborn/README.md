# Paderborn bearing data (subset)

Source: Paderborn University, Chair of Design and Drive Technology (KAt), Bearing DataCenter,
https://groups.uni-paderborn.de/kat/BearingDataCenter/ . Licence CC BY-NC 4.0; cite
C. Lessmeier, J. K. Kimotho, D. Zimmer and W. Sextro, PHM Society European Conference 3(1), 2016,
doi:10.36001/phme.2016.v3i1.1577.

`fetch.py` downloads six archives (K001, K002 healthy; KA04, KA15 outer race, real damage;
KI04, KI14 inner race, real damage), records their SHA-256 in `raw/sha256.txt`, and extracts
recordings 1-4 of each of the four settings N15_M07_F10, N09_M07_F10, N15_M01_F10 and
N15_M07_F04. `raw/` is git-ignored: the data are not redistributed here.

Used by `results/estimator-validation/paderborn_validation.py`.
