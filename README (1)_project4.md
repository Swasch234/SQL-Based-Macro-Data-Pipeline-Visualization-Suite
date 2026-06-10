# Macro Data Pipeline & QA Framework

A macroeconomic data ingestion pipeline that fetches economic indicators from FRED and the World Bank, stores them in a local SQLite database, runs automated data quality checks, and prints a data quality report. Reusable charting utilities are included for downstream analysis.

---

## Overview

This pipeline automates the collection, storage, and quality assurance of macroeconomic time-series data from two authoritative sources — the Federal Reserve Economic Data (FRED) API and the World Bank API. All ingested data is persisted to a SQLite database (`macro_pipeline.db`), validated through QA and z-score-based outlier detection routines, and surfaced via a structured data quality report printed to the console.

Three charting helper functions (`plot_trend`, `plot_heatmap`, `plot_scenario_bars`) are defined at the bottom of the script for use in downstream analysis. **Note:** the script does not call these functions itself — running the pipeline does not produce any chart files. Import or invoke them separately to generate visuals.

---

## Features

- Ingests **6 FRED series** and **4 World Bank indicators** with configurable retry logic
- Stores all raw data in a **SQLite database** (`macro_pipeline.db`)
- Automatically builds two QA tables on every run:
  - `qa_checks` — summary statistics per series (row count, nulls, date range, mean, std dev)
  - `outlier_flags` — z-score-based outlier detection (|z| > 3) for every row
- Prints a **data quality report** and outlier summary to the console on completion
- Graceful failure handling: failed series are retried, then skipped, and surfaced in a final summary so one bad series does not abort the run
- Reusable **charting utilities** for trend lines, correlation heatmaps, and scenario bar charts (defined but not invoked by the pipeline)

---

## Data Sources

### FRED Series

| Series ID | Description | Country | Unit |
|---|---|---|---|
| `GDPC1` | Real GDP | USA | Billions USD |
| `INDPRO` | Industrial Production Index | USA | Index |
| `FEDFUNDS` | Federal Funds Rate | USA | % |
| `DTWEXBGS` | Nominal Broad USD Index | USA | Index |
| `CPIAUCSL` | Consumer Price Index (All Urban) | USA | Index |
| `VIXCLS` | CBOE Volatility Index (VIX) | USA | Index |

All FRED series are fetched from `2000-01-01` onward. Rows with null values are dropped before insertion.

### World Bank Indicators

| Indicator | Description | Countries | Unit |
|---|---|---|---|
| `NY.GDP.MKTP.KD.ZG` | GDP Growth Rate | US, CN, JP | % growth |
| `BX.KLT.DINV.CD.WD` | Foreign Direct Investment, net inflows | US | USD |

World Bank requests use `mrv=30`, so only the **30 most recent annual observations** are fetched per indicator/country. Rows with null values are filtered out before insertion.

---

## Database Schema

The script reads from and writes to **`macro_pipeline.db`** (SQLite), created in the working directory on first run.

> **Naming note:** a separate `raw_macro.db` file may exist alongside this project (an earlier schema draft containing an empty `raw_macro` table with an extra `loaded_at` column). The script does **not** use that file. If you want a load timestamp, add a `loaded_at` column to the ingest DataFrames and consolidate on a single database file.

### `raw_macro`
The primary ingestion table. One row per observation. Created implicitly by `pandas.to_sql` (no primary key or uniqueness constraint).

| Column | Description |
|---|---|
| `date` | Observation date (string). FRED rows use full dates (`YYYY-MM-DD`); World Bank rows use years (`YYYY`). |
| `value` | Numeric value |
| `source` | `FRED` or `WorldBank` |
| `country` | Country code as supplied per source (`USA` for FRED rows, `US`/`CN`/`JP` for World Bank rows) |
| `series_id` | FRED series ID or World Bank indicator code |
| `unit` | Unit of measurement |

> **Re-run caveat:** ingestion uses `if_exists='append'` with no deduplication, so **running the script more than once duplicates every row** in `raw_macro` and skews the QA statistics. Delete `macro_pipeline.db` (or the affected rows) before re-running, or add an upsert/delete-and-reload step.

### `qa_checks`
Rebuilt from scratch (`if_exists='replace'`) on every run. One summary row per `(source, series_id, country)` group.

| Column | Description |
|---|---|
| `row_count` | Total rows ingested |
| `null_count` | Number of null values. Because nulls are dropped at ingestion, this is effectively always 0 unless a non-numeric value fails coercion during QA. |
| `min_date` / `max_date` | Date coverage (string comparison; see mixed date formats above) |
| `mean_value` | Group mean |
| `std_dev` | Group standard deviation |

### `outlier_flags`
Rebuilt on every run. Every `raw_macro` row with z-score and flag, computed within each `(source, series_id, country)` group.

| Column | Description |
|---|---|
| `z_score` | Z-score within group (0.0 for constant or single-row series) |
| `flag` | `OUTLIER` (|z| > 3) or `OK` |

Note that z-scores assume roughly stationary data; strongly trending series (e.g. CPI, GDP levels) will mechanically flag their newest/oldest observations. Treat flags as screening signals, not errors.

---

## Retry & Error Handling

Both `ingest_fred()` and `ingest_worldbank()` implement automatic retry logic:

| Setting | Default |
|---|---|
| `MAX_RETRIES` | 3 |
| `RETRY_DELAY` | 5 seconds |

If all retries are exhausted, the series is skipped and added to a `failed_series` list, and a summary of all failures is printed at the end of the run. A World Bank request that succeeds but returns zero data rows is logged as a warning but is **not** counted as a failure.

---

## Visualization Utilities

Three reusable chart functions are defined at the bottom of the script. They are **not executed by the pipeline** — call them yourself after a run:

| Function | Chart Type | Output |
|---|---|---|
| `plot_trend(series, title, ylabel, filename)` | Line chart with filled area | PNG file |
| `plot_heatmap(df, title, filename)` | Correlation heatmap | PNG file |
| `plot_scenario_bars(scenarios, metric, title, filename)` | Bar chart (positive/negative colored) | PNG file |

All charts use a consistent brand palette:

| Key | Color | Hex |
|---|---|---|
| Primary | Teal | `#0F5F6E` |
| Secondary | Orange | `#F4A261` |
| Positive | Green | `#2A9D8F` |
| Negative | Coral | `#E76F51` |

`matplotlib` and `seaborn` are imported only at the bottom of the script, after ingestion completes — but they are still required for the script to finish without error.

---

## Requirements

Install dependencies with:

```bash
pip install pandas requests fredapi matplotlib seaborn
```

| Package | Purpose |
|---|---|
| `pandas` | Data wrangling and SQL I/O |
| `requests` | World Bank API calls |
| `fredapi` | FRED API client |
| `matplotlib` | Chart utilities |
| `seaborn` | Correlation heatmap |
| `sqlite3` | Database storage (standard library) |

---

## Configuration

### FRED API key

A free API key can be obtained at [https://fred.stlouisfed.org/docs/api/api_key.html](https://fred.stlouisfed.org/docs/api/api_key.html).

**Do not hardcode the key in the script.** Read it from an environment variable instead:

```python
import os
fred = Fred(api_key=os.environ['FRED_API_KEY'])
```

```bash
export FRED_API_KEY=your_api_key_here
python Navan_Project4.py
```

If a key has ever been committed to the script or shared, revoke it and generate a new one.

### Adding or removing series

Edit the `FRED_SERIES` and `WB_SERIES` lists:

```python
FRED_SERIES = [
    ('SERIES_ID', 'COUNTRY_CODE', 'unit'),
    ...
]

WB_SERIES = [
    ('INDICATOR_CODE', 'COUNTRY_CODE', 'unit'),
    ...
]
```

---

## Usage

```bash
python Navan_Project4.py
```

The script will:

1. Ingest all FRED series into `raw_macro`
2. Ingest all World Bank indicators into `raw_macro`
3. Build `qa_checks` and `outlier_flags` tables (replaced on every run)
4. Commit and close the database connection
5. Print a full data quality report and outlier summary to the console

Remember: delete or reset `macro_pipeline.db` before repeat runs to avoid duplicate rows in `raw_macro` (see the re-run caveat above).

---

## Known Limitations

- **No idempotency** — re-runs duplicate raw data (append-only inserts, no keys).
- **Mixed date formats** — FRED stores `YYYY-MM-DD`, World Bank stores `YYYY`; date filtering/sorting across sources requires normalization.
- **`null_count` is mostly informational** — nulls are stripped at ingestion, so it rarely deviates from 0.
- **Outlier flags on trending series** — z-scores against the full-period mean over-flag trending indicators.
- **Charts require manual invocation** — the pipeline produces no PNG output on its own.
- **No `__main__` guard** — importing the module triggers a full pipeline run.

---

## Example Console Output

```
=== FRED ingestion ===
  [OK]  Loaded 297 rows: FRED/GDPC1
  [OK]  Loaded 300 rows: FRED/INDPRO
  ...

=== World Bank ingestion ===
  [OK]  Loaded 23 rows: WorldBank/NY.GDP.MKTP.KD.ZG/US
  ...

=== Building QA tables ===
  [OK]  qa_checks built: 10 series.
  [OK]  outlier_flags built: 4 outliers across 1842 rows.

=== Pipeline complete ===
All series loaded successfully.

=== Data Quality Report ===
 source     series_id  country  row_count  null_count  min_date    max_date    mean_value  std_dev
...
```
