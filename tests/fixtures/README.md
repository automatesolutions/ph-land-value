# Frozen test fixture

`sample_rdo103_agusan_del_norte.csv` is a **20 to 50 row frozen test fixture only**.
It is not production data.

The rows come from BIR RDO 103 (Butuan City, Agusan del Norte) schedules in force,
including Cabadbaran `POBLACION 1-12` rows whose `barangay` is null. Tests build a
temporary SQLite index from this file.

Do not treat these 31 rows as a complete zonal schedule. Build the production
index with `pro/bir_sync.py` from the CC0-1.0 BetterGov extract of the official
BIR workbooks.
