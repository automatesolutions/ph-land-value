# Frozen test fixture

`sample_rdo77_bacolod.csv` is a **20 to 50 row frozen test fixture only**.
It is not production data.

The rows come from BIR RDO 77 (Bacolod City, Negros Occidental) schedules in force,
including `Barangay 1 Zone 1` and `Barangay 17 Zone 3` rows whose `barangay` is null.
Tests build a temporary SQLite index from this file.

Do not treat these 40 rows as a complete zonal schedule. Build a local index
with `scripts/build_index.py` from a CSV, JSON, or Parquet extract of the
official BIR schedules.

The public demo uses a separate frozen sample at
`data/demo_bacolod_manila.csv` (Bacolod City and Manila).
