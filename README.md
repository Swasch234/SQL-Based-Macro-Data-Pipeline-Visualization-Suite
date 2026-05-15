# Macro Data Pipeline & QA Framework

A production-grade macroeconomic data ingestion pipeline that fetches economic indicators from FRED and the World Bank, stores them in a local SQLite database, runs automated data quality checks, and generates publication-ready visualizations.

---

## Overview

This pipeline automates the collection, storage, and quality assurance of macroeconomic time-series data from two authoritative sources — the Federal Reserve Economic Data (FRED) API and the World Bank API. All ingested data is persisted to a SQLite database, validated through QA and outlier detection routines, and surfaced via a structured data quality report. Charting utilities are included for trend, correlation, and scenario analysis.

---

## Features

- Ingests **6 FRED series** and **4 World Bank indicators** with configurable retry logic
- Stores all raw data in a **SQLite database** (`macro_pipeline.db`)
- Automatically builds two QA tables:
  - `qa_checks` — summary statistics per series (row count, nulls, date range, mean, std dev)
  - `outlier_flags` — z-score-based outlier detection (|z| > 3) for every row
- Prints a **data quality report** and outlier summary to the console on completion
- Includes reusable **charting utilities** for trend lines, correlation heatmaps, and scenario bar charts
- Graceful failure handling: failed series are skipped and surfaced in a final summary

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

All FRED series are fetched from `2000-01-01` onward.

### World Bank Indicators

| Indicator | Description | Countries | Unit |
|---|---|---|---|
| `NY.GDP.MKTP.KD.ZG` | GDP Growth Rate | US, CN, JP | % growth |
| `BX.KLT.DINV.CD.WD` | Foreign Direct Investment, net inflows | US | USD |

---

## Database Schema

All data is stored in **`macro_pipeline.db`** (SQLite).

### `raw_macro`
The primary ingestion table. One row per observation.

| Column | Description |
|---|---|
| `date` | Observation date (string) |
| `value` | Numeric value |
| `source` | `FRED` or `WorldBank` |
| `country` | Country code (e.g. `USA`, `CN`) |
| `series_id` | FRED series ID or World Bank indicator code |
| `unit` | Unit of measurement |

### `qa_checks`
One summary row per `(source, series_id, country)` group.

| Column | Description |
|---|---|
| `row_count` | Total rows ingested |
| `null_count` | Number of null values |
| `min_date` / `max_date` | Date coverage |
| `mean_value` | Group mean |
| `std_dev` | Group standard deviation |

### `outlier_flags`
Every `raw_macro` row with z-score and flag.

| Column | Description |
|---|---|
| `z_score` | Z-score within group |
| `flag` | `OUTLIER` (|z| > 3) or `OK` |

---

## Retry & Error Handling

Both `ingest_fred()` and `ingest_worldbank()` implement automatic retry logic:

| Setting | Default |
|---|---|
| `MAX_RETRIES` | 3 |
| `RETRY_DELAY` | 5 seconds |

If all retries are exhausted, the series is skipped and added to a `failed_series` list. A summary of all failures is printed at the end of the pipeline run. This ensures a single bad series does not abort the full ingestion run.

---

## Visualization Utilities

Three reusable chart functions are included at the bottom of the script:

| Function | Chart Type | Output |
|---|---|---|
| `plot_trend(series, title, ylabel, filename)` | Line chart with filled area | PNG file |
| `plot_heatmap(df, title, filename)` | Correlation heatmap | PNG file |
| `plot_scenario_bars(scenarios, metric, title, filename)` | Grouped bar chart (positive/negative colored) | PNG file |

All charts use a consistent brand palette:

| Key | Color | Hex |
|---|---|---|
| Primary | Teal | `#0F5F6E` |
| Secondary | Orange | `#F4A261` |
| Positive | Green | `#2A9D8F` |
| Negative | Coral | `#E76F51` |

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
| `matplotlib` | Chart generation |
| `seaborn` | Correlation heatmap |
| `sqlite3` | Database storage (standard library) |

---

## Configuration

Set your FRED API key at the top of the script:

```python
fred = Fred(api_key='your_api_key_here')
```

A free API key can be obtained at [https://fred.stlouisfed.org/docs/api/api_key.html](https://fred.stlouisfed.org/docs/api/api_key.html).

To add or remove series, edit the `FRED_SERIES` and `WB_SERIES` lists:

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
3. Build `qa_checks` and `outlier_flags` tables
4. Commit and close the database connection
5. Print a full data quality report and outlier summary to the console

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
