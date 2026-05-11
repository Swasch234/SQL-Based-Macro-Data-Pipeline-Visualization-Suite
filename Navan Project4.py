import requests, sqlite3, pandas as pd, time
from fredapi import Fred
from datetime import datetime

fred = Fred(api_key='5a425e0b9a778c93a257c410bb51cf83')
conn = sqlite3.connect('macro_pipeline.db')

# ── Retry settings ────────────────────────────────────────────────────────────
MAX_RETRIES = 3
RETRY_DELAY = 5  # seconds between retries

failed_series = []  # track failures for summary report


# ── Helpers ───────────────────────────────────────────────────────────────────

def ingest_fred(series_id, country='USA', unit='index'):
    """Fetch a FRED series with retry logic and graceful error handling."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            s = fred.get_series(series_id, observation_start='2000-01-01')
            df = s.reset_index()
            df.columns = ['date', 'value']
            df['source'] = 'FRED'
            df['country'] = country
            df['series_id'] = series_id
            df['unit'] = unit
            df['date'] = df['date'].astype(str)
            df.dropna(subset=['value'], inplace=True)  # skip NaN rows
            df.to_sql('raw_macro', conn, if_exists='append', index=False)
            print(f'  [OK]  Loaded {len(df)} rows: FRED/{series_id}')
            return  # success — exit retry loop
        except ValueError as e:
            # FRED wraps HTTP errors as ValueError (e.g. "Internal Server Error")
            print(f'  [WARN] FRED/{series_id} attempt {attempt}/{MAX_RETRIES} failed: {e}')
            if attempt < MAX_RETRIES:
                print(f'         Retrying in {RETRY_DELAY}s...')
                time.sleep(RETRY_DELAY)
        except Exception as e:
            print(f'  [WARN] FRED/{series_id} attempt {attempt}/{MAX_RETRIES} unexpected error: {e}')
            if attempt < MAX_RETRIES:
                print(f'         Retrying in {RETRY_DELAY}s...')
                time.sleep(RETRY_DELAY)

    # All retries exhausted
    label = f'FRED/{series_id}'
    print(f'  [FAIL] {label} could not be loaded after {MAX_RETRIES} attempts — skipping.')
    failed_series.append(label)


def ingest_worldbank(indicator, country_code='US', unit=''):
    """Fetch a World Bank indicator with retry logic and graceful error handling."""
    url = (f'https://api.worldbank.org/v2/country/{country_code}'
           f'/indicator/{indicator}?format=json&per_page=100&mrv=30')

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(url, timeout=30)
            resp.raise_for_status()
            payload = resp.json()

            # World Bank returns a 2-element list; index 1 is the data
            if not isinstance(payload, list) or len(payload) < 2 or payload[1] is None:
                raise ValueError(f'Unexpected World Bank response format for {indicator}/{country_code}')

            rows = [
                {'source': 'WorldBank', 'country': country_code,
                 'series_id': indicator, 'date': d['date'],
                 'value': d['value'], 'unit': unit}
                for d in payload[1] if d.get('value') is not None
            ]

            if not rows:
                print(f'  [WARN] WorldBank/{indicator}/{country_code}: no data rows returned.')
                return

            pd.DataFrame(rows).to_sql('raw_macro', conn, if_exists='append', index=False)
            print(f'  [OK]  Loaded {len(rows)} rows: WorldBank/{indicator}/{country_code}')
            return  # success

        except (requests.HTTPError, requests.ConnectionError, requests.Timeout) as e:
            print(f'  [WARN] WorldBank/{indicator}/{country_code} attempt {attempt}/{MAX_RETRIES} failed: {e}')
            if attempt < MAX_RETRIES:
                print(f'         Retrying in {RETRY_DELAY}s...')
                time.sleep(RETRY_DELAY)
        except Exception as e:
            print(
                f'  [WARN] WorldBank/{indicator}/{country_code} attempt {attempt}/{MAX_RETRIES} unexpected error: {e}')
            if attempt < MAX_RETRIES:
                print(f'         Retrying in {RETRY_DELAY}s...')
                time.sleep(RETRY_DELAY)

    label = f'WorldBank/{indicator}/{country_code}'
    print(f'  [FAIL] {label} could not be loaded after {MAX_RETRIES} attempts — skipping.')
    failed_series.append(label)


def build_qa_tables(connection):
    """
    Build qa_checks and outlier_flags tables from raw_macro.

    qa_checks   — one summary row per (source, series_id, country):
                  row_count, null_count, min_date, max_date, mean, std_dev

    outlier_flags — every raw_macro row tagged OUTLIER (|z| > 3) or OK,
                    computed per (source, series_id, country) group.
    """
    print('\n=== Building QA tables ===')
    raw = pd.read_sql('SELECT * FROM raw_macro', connection)

    if raw.empty:
        print('  [WARN] raw_macro is empty — skipping QA table build.')
        return

    raw['value'] = pd.to_numeric(raw['value'], errors='coerce')
    group_keys = ['source', 'series_id', 'country']

    # ── qa_checks ─────────────────────────────────────────────────────────────
    qa_rows = []
    for keys, grp in raw.groupby(group_keys):
        src, sid, ctry = keys
        qa_rows.append({
            'source': src,
            'series_id': sid,
            'country': ctry,
            'row_count': len(grp),
            'null_count': grp['value'].isna().sum(),
            'min_date': grp['date'].min(),
            'max_date': grp['date'].max(),
            'mean_value': round(grp['value'].mean(), 6),
            'std_dev': round(grp['value'].std(), 6),
        })

    qa_df = pd.DataFrame(qa_rows)
    qa_df.to_sql('qa_checks', connection, if_exists='replace', index=False)
    print(f'  [OK]  qa_checks built: {len(qa_df)} series.')

    # ── outlier_flags ─────────────────────────────────────────────────────────
    flagged_parts = []
    for keys, grp in raw.groupby(group_keys):
        grp = grp.copy()
        mean = grp['value'].mean()
        std = grp['value'].std()
        # If std is 0 or NaN (constant series), no outliers possible
        if pd.isna(std) or std == 0:
            grp['z_score'] = 0.0
            grp['flag'] = 'OK'
        else:
            grp['z_score'] = ((grp['value'] - mean) / std).round(4)
            grp['flag'] = grp['z_score'].abs().apply(
                lambda z: 'OUTLIER' if z > 3 else 'OK'
            )
        flagged_parts.append(grp)

    outlier_df = pd.concat(flagged_parts, ignore_index=True)
    outlier_df.to_sql('outlier_flags', connection, if_exists='replace', index=False)
    outlier_count = (outlier_df['flag'] == 'OUTLIER').sum()
    print(f'  [OK]  outlier_flags built: {outlier_count} outliers across {len(outlier_df)} rows.')


# ── Series definitions ────────────────────────────────────────────────────────

FRED_SERIES = [
    ('GDPC1', 'USA', 'bn_usd'),
    ('INDPRO', 'USA', 'index'),
    ('FEDFUNDS', 'USA', 'pct'),
    ('DTWEXBGS', 'USA', 'index'),
    ('CPIAUCSL', 'USA', 'index'),
    ('VIXCLS', 'USA', 'index'),
]

WB_SERIES = [
    ('NY.GDP.MKTP.KD.ZG', 'US', 'pct_growth'),
    ('NY.GDP.MKTP.KD.ZG', 'CN', 'pct_growth'),
    ('NY.GDP.MKTP.KD.ZG', 'JP', 'pct_growth'),
    ('BX.KLT.DINV.CD.WD', 'US', 'usd'),
]

# ── Run ingestion ─────────────────────────────────────────────────────────────

print('=== FRED ingestion ===')
for sid, ctry, unit in FRED_SERIES:
    ingest_fred(sid, ctry, unit)

print('\n=== World Bank ingestion ===')
for ind, ctry, unit in WB_SERIES:
    ingest_worldbank(ind, ctry, unit)

# ── Build QA tables before committing ────────────────────────────────────────
build_qa_tables(conn)

conn.commit()
conn.close()

# ── Summary ───────────────────────────────────────────────────────────────────

print('\n=== Pipeline complete ===')
if failed_series:
    print(f'WARNING: {len(failed_series)} series failed to load:')
    for s in failed_series:
        print(f'  - {s}')
else:
    print('All series loaded successfully.')

conn = sqlite3.connect('macro_pipeline.db')

qa = pd.read_sql('SELECT * FROM qa_checks', conn)
print('\n=== Data Quality Report ===')
print(qa.to_string(index=False))

outliers = pd.read_sql("SELECT * FROM outlier_flags WHERE flag='OUTLIER'", conn)
print(f'\n{len(outliers)} outlier records detected:')
print(outliers[['source', 'series_id', 'country', 'date', 'value', 'flag']].to_string())

conn.close()


import matplotlib.pyplot as plt
import seaborn as sns
import pandas as pd

PALETTE = {'primary': '#0F5F6E', 'secondary': '#F4A261',
           'positive': '#2A9D8F', 'negative': '#E76F51'}

def plot_trend(series: pd.Series, title: str, ylabel: str, filename: str):
    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(series.index, series.values, color=PALETTE['primary'], linewidth=2)
    ax.fill_between(series.index, series.values, alpha=0.12, color=PALETTE['primary'])
    ax.set_title(title, fontsize=13, fontweight='bold', color=PALETTE['primary'])
    ax.set_ylabel(ylabel, fontsize=10)
    ax.grid(axis='y', linestyle='--', alpha=0.4)
    plt.tight_layout(); plt.savefig(filename, dpi=150); plt.close()

def plot_heatmap(df: pd.DataFrame, title: str, filename: str):
    fig, ax = plt.subplots(figsize=(10, 6))
    sns.heatmap(df.corr(), annot=True, fmt='.2f', cmap='coolwarm',
                center=0, linewidths=0.5, ax=ax)
    ax.set_title(title, fontsize=13, fontweight='bold')
    plt.tight_layout(); plt.savefig(filename, dpi=150); plt.close()

def plot_scenario_bars(scenarios: dict, metric: str, title: str, filename: str):
    names  = list(scenarios.keys())
    values = [scenarios[n][metric] for n in names]
    colors = [PALETTE['positive'] if v >= 0 else PALETTE['negative'] for v in values]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(names, values, color=colors, edgecolor='white', width=0.5)
    ax.axhline(0, color='black', linewidth=0.8)
    ax.set_title(title, fontsize=13, fontweight='bold')
    plt.tight_layout(); plt.savefig(filename, dpi=150); plt.close()

