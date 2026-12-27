# ph-land-value

ph-land-value is a deterministic Philippine land valuation engine and FastAPI service. It prices a lot from official BIR zonal values and published BSP, PSA, and World Bank indices. The math is fixed. There is no LLM guesswork, no web scraping, and no paid API.

The MIT core runs offline on a laptop. It reads local BIR files and a static macro config.

A free demo page is served at `GET /`. Open that URL, pick a sample Bacolod or Manila lot, and read the estimate.

## Commercial IP & Acquisition Inquiries

This repository is the public MIT showcase core. The private commercial Pro layer is a separate package, `ph-land-value-pro`. It is available for strategic IP buyout or commercial licensing.

That private layer covers automated BSP RPPI and PSA regional CPI sync. It also covers nationwide BIR sync and a regression calibration trainer. Bank buyers can license an air-gapped Windows or Docker appliance. Loan committees can license branded PDF reports.

See `COMMERCIAL-LICENSE.md` to request a buyout or a commercial license.

## How we calculate

1. **BIR floor.** We look up the BIR zonal value for the street, barangay, BIR zone, or municipality, and for the land class. That peso-per-sqm figure is the legal floor. The estimate never goes below it.
2. **Time catch-up.** Department Orders age. We grow the zonal value from 1 July of the DO year to the valuation date with 60% BSP RPPI, 30% PSA CPI, and 10% PSA construction-materials prices.
3. **Economic momentum.** We apply a small regional and national growth adjustment: 70% GRDP, 30% GDP, against a 5% trend.
4. **Zonal-to-market gap.** BIR values are tax floors. A published gap range turns them into a market band: `p10`, `p50`, and `p90`.
5. **Site quality.** The caller may pass `M_site` from 0.75 to 1.30. That is a 25% cut to a 30% lift. The default is 1.00.
6. **Fallback.** If the BIR lookup misses, we use the 84-city table, drop MAD outliers, and decay the price after 4 km toward a rural floor over 18 km.
7. **Confidence.** Every result carries a 0 to 100 score from DO age, match tier, and distance.

## Exact math

When a BIR match exists:

```
t0     = 1 July of the Department Order year
M_time = exp(0.60*ln(G_rppi) + 0.30*ln(G_cpi) + 0.10*ln(G_cmpi))
M_econ = clamp(1 + 2*(0.70*g_region + 0.30*g_nation - 5)/100, 0.90, 1.25)
M_gap  = geometric middle of [1.35, 1.90] for commercial land in a city
         or [1.20, 1.55] otherwise
M_site = caller value in [0.75, 1.30], else 1.00

p50 = max(Z_BIR, round_10(Z_BIR * M_time * M_econ * M_gap_mid * M_site))
p10 = max(Z_BIR, round_10(Z_BIR * M_time * M_econ * M_gap_low * M_site))
p90 = max(Z_BIR, round_10(Z_BIR * M_time * M_econ * M_gap_high * M_site))
```

`G_*` compounds the published year-on-year rates month by month. A month key beats a quarter key, and a quarter key beats a year key. If the Department Order year cannot be read, `M_time` stays 1.00.

When the BIR lookup misses:

```
1. Take the five nearest fallback cities.
2. Drop any log price more than 3 scaled MADs from the median. Always keep the closest city.
3. Average the rest in log space, weighted by 1 / (distance_km + 3)^2.
4. keep = max(0.10, exp(-max(0, d0 - 4) / 18))
5. Blend toward the rural floor (PHP 300 to 2,500) or the town-center floor (PHP 1,500 to 6,000).
```

Confidence starts at 100 and subtracts:

| Factor | Deduction |
|---|---|
| DO age | 5 per year, cap 45. Unreadable year takes 45. |
| Match tier | street 0, barangay 5, zone 10, municipality 20, fallback 25 |
| Class fallback | +5, tier total cap 25 |
| Distance | BIR: 0.5 per km past 8 km, cap 15. Fallback: 1 per km, cap 30. No coordinates: full cap. |

## Visualization

The engine is a fixed pipeline. Each box is a published input or a computed step.

```mermaid
flowchart TD
  Q[Lot query] --> L{BIR lookup}
  L -->|street, barangay, zone, municipality| Z[Z_BIR legal floor]
  L -->|miss| F[84-city fallback]
  Z --> T[M_time]
  T --> E[M_econ]
  E --> G[M_gap band]
  G --> S[M_site]
  S --> P[p10 / p50 / p90]
  F --> P
  P --> C[Confidence 0 to 100]
```

Lookup walks the tightest match first. A miss at one tier drops to the next.

```mermaid
flowchart LR
  S[Street] --> B[Barangay]
  B --> Z[Zone label]
  Z --> M[Municipality]
  M --> F[Static fallback]
```

Sample lot: Bacolod City, Barangay 7, Lacson Street, commercial CR, 27 December 2026. The frozen RDO 77 fixture sets the BIR floor at PHP 50,000 per sqm.

| Step | Value |
|---|---|
| BIR floor `Z_BIR` | PHP 50,000 / sqm |
| `M_time` | 1.1818 |
| `M_econ` | 1.0062 |
| `M_gap` | 1.6016 urban commercial |
| `M_site` | 1.00 |
| `p10` | PHP 80,260 / sqm |
| `p50` | PHP 95,220 / sqm |
| `p90` | PHP 112,960 / sqm |
| 150 sqm at `p50` | PHP 14,283,000 |
| Confidence | 85, high |

Price band for that sample, scaled to `p90`:

```
BIR floor  PHP  50,000  ##################
p10        PHP  80,260  ############################
p50        PHP  95,220  ##################################
p90        PHP 112,960  ########################################
```

```mermaid
flowchart LR
  Z["BIR floor 50000"] --> P10["p10 80260"]
  P10 --> P50["p50 95220"]
  P50 --> P90["p90 112960"]
```

The estimate stays at or above the BIR floor. `p50` is the middle of the published gap. Confidence is 85 because the match is a 2023 street row with coordinates.

## Quickstart

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
.venv\Scripts\python examples\bacolod_demo.py
.venv\Scripts\python -m uvicorn core.api:app --port 8080
```

On macOS or Linux, use `.venv/bin/python`.

Open `http://127.0.0.1:8080/` for the sample lot page. API docs stay at `/docs`.

Estimate a lot:

```bash
curl -X POST http://127.0.0.1:8080/v1/estimate \
  -H "Content-Type: application/json" \
  -d "{\"municipality\":\"Bacolod\",\"barangay\":\"Barangay 7\",\"street\":\"Lacson Street\",\"land_class\":\"CR\",\"lat\":10.6765,\"lon\":122.9509}"
```

On Windows PowerShell, run the same request as one line, or use a backtick for each line break.

Look up a zonal value:

```bash
curl "http://127.0.0.1:8080/v1/zonal/lookup?municipality=Bacolod&barangay=Barangay%207&land_class=residential"
```

The demo and tests build a temporary SQLite index from `tests/fixtures/sample_rdo77_bacolod.csv`. That file is a frozen 40-row fixture, not production data.

Build a local index from CSV or JSON:

```bash
.venv\Scripts\python scripts\build_index.py --source tests\fixtures\sample_rdo77_bacolod.csv
```

Parquet ingest needs `pyarrow` once:

```bash
.venv\Scripts\python -m pip install -e ".[ingest]"
.venv\Scripts\python scripts\build_index.py --source data\entries_in_force.parquet
```

The generated `data/bir_zonal.sqlite` stays out of git. Production reads it with the standard library. `pyarrow` is not a runtime dependency. Point `PHLV_MACRO_FILE` at your own static macro JSON when you replace the sample.

Validate a deploy:

```bash
.venv\Scripts\python scripts\validate_deploy.py
```

## Free demo deploy

The public demo is one URL on Render Free or Google Cloud Run. Both stay at $0 on the free tier.

The image uses Python 3.12. It starts `uvicorn` on `0.0.0.0` and `${PORT:-8000}`. Health checks hit `/v1/health`.

If `data/bir_zonal.sqlite` is absent, startup loads `data/demo_bacolod_manila.csv`. That file is a frozen 35-row sample for Bacolod City and Manila.

Render:

1. Create a free Web Service from this repository.
2. Keep `render.yaml` so the plan stays `free`.
3. Open the service URL. The demo page is `/`.

Cloud Run:

```bash
gcloud run deploy ph-land-value-demo --source . --allow-unauthenticated --region us-central1
```

Use the Cloud Run free tier. Do not attach paid always-on CPU.

## Data

| File | Role |
|---|---|
| BIR zonal values | CC0-1.0 extract of BIR Department Order schedules, 1,603 cities and municipalities. Source: [BetterGov PH / BIR](https://huggingface.co/datasets/bettergovph/bir-zonal-values). Check [bir.gov.ph/zonal-values](https://www.bir.gov.ph/zonal-values) before any tax filing. |
| `data/macro_indices.sample.json` | Sample BSP RPPI, PSA CPI/CMWPI, PSA GRDP, and GDP growth, with publication dates. |
| `data/reference_prices_fallback.csv` | 84-city PHP/sqm fallback. Used only when the BIR lookup misses or the index is absent. These are not zonal values. |
| `data/demo_bacolod_manila.csv` | Frozen 35-row sample for the public demo. Not a full zonal schedule. |

Works of the Philippine government carry no copyright under RA 8293 section 176. That section asks for agency approval before commercial exploitation of the government work itself. This repository is MIT. The private Pro package is commercial. See `LICENSE` and `COMMERCIAL-LICENSE.md`.

## Free vs Pro

| Capability | Free MIT core | Commercial Pro |
|---|---|---|
| Deterministic BIR + macro formula | Yes | Yes |
| FastAPI `/v1/estimate`, `/v1/zonal/lookup`, `/v1/health` | Yes | Yes |
| SQLite / JSON BIR lookup, null-barangay and city-name safeguards | Yes | Yes |
| 84-city MAD + 4 km / 18 km fallback | Yes | Yes |
| 0 to 100 confidence score | Yes | Yes |
| Local CSV / JSON / Parquet index builder | Yes | Yes |
| Automated BSP RPPI and PSA regional CPI sync | No | Private Pro |
| Nationwide BIR sync and diff tracker | No | Private Pro |
| Air-gapped Windows / Docker bank appliance | No | Private Pro |
| Branded loan-committee PDF reports | No | Private Pro |
| Ridge / Huber closed-sales calibration | No | Private Pro |

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/` | Sample demo page for Bacolod City and Manila |
| GET | `/docs` | OpenAPI docs for the JSON API |
| POST | `/v1/estimate` | Returns `p10`, `p50`, `p90`, BIR floor, match tier, multipliers, and confidence |
| GET | `/v1/zonal/lookup` | Returns the matched BIR zonal value and Department Order |
| GET | `/v1/health` | Reports index, macro file, and fallback-table status |

A missing or corrupt BIR index never returns HTTP 500. The service falls back to the 84-city table and lowers the confidence score.

## Limits

This is an auditable estimate. It is not a licensed appraisal, a BIR ruling, or a tax assessment. Zonal values are a legal floor, not a sale price. For any filing, read the current Department Order.

Contributions to the MIT core are welcome.
