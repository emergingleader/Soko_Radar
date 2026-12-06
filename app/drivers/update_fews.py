"""Monthly goat, cattle and maize prices from NDMA's county markets, read from the FEWS NET Data Warehouse.

NDMA collects these prices for its county drought bulletins and shares them with FEWS NET, whose public API
serves them as data. This script adds them to app/raw_data/ndma_livestock.csv:
  * new county months become new rows;
  * empty cells in existing rows get filled;
  * a value already in the file is never changed. If FEWS NET disagrees with it by more than 2%,
    the difference is printed so it can be checked by hand.

Weekly run (GitHub Actions):   python app/drivers/update_fews.py
One time history backfill:      python app/drivers/update_fews.py --since 2006-01-01
Test with a downloaded file:    python app/drivers/update_fews.py --file fews.csv
"""
import argparse
import csv
import io
import os
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "app" / "raw_data" / "ndma_livestock.csv"
API = "https://fdw.fews.net/api/marketpricefacts.csv"
SOURCE = "FEWS NET Data Warehouse (NDMA market prices)"

# FEWS NET product name -> our column, and the range a real price must fall in (KES)
PRODUCTS = {
    "Goats (Local Quality)": ("goat_kes", 300, 30000),
    "Cattle (Male, 2-3 years old, Local Quality)": ("cattle_kes", 2000, 200000),
    "Maize Grain (White)": ("maize_kes_kg", 5, 300),
}
# NDMA market names that differ from our county names. admin_1 in the feed is sometimes wrong, so we go by market.
MARKET_TO_COUNTY = {
    "Embu-Mbeere": "Embu",
    "Nyeri-Kieni": "Nyeri",
    "Tharaka Nithi": "Tharaka-Nithi",
}
TOLERANCE = 0.02


def months_ago(n):
    d = date.today().replace(day=1)
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    return f"{y}-{m + 1:02d}-01"


def download(since):
    url = f"{API}?country_code=KE&start_date={since}"
    print(f"Downloading FEWS NET Kenya prices since {since} ...")
    r = requests.get(url, timeout=300, headers={"User-Agent": "SokoRadar data update"})
    r.raise_for_status()
    if "period_date" not in r.text.split("\n", 1)[0]:
        raise ValueError("FEWS NET did not return a price table")
    return pd.read_csv(io.StringIO(r.text), low_memory=False)


def ndma_prices(raw, counties):
    f = raw[raw["source_organization"].astype(str).str.contains("NDMA", na=False)
            & raw["product"].isin(PRODUCTS)
            & raw["value"].notna()].copy()
    if "status" in f:
        f = f[f["status"].fillna("Collected") == "Collected"]
    f["county"] = f["market"].replace(MARKET_TO_COUNTY)
    unknown = sorted(set(f["county"]) - set(counties))
    if unknown:
        print("Skipped markets with no matching county:", ", ".join(unknown))
        f = f[f["county"].isin(counties)]
    f["month"] = f["period_date"].astype(str).str[:7]
    f["col"] = f["product"].map(lambda p: PRODUCTS[p][0])
    lo = f["product"].map(lambda p: PRODUCTS[p][1])
    hi = f["product"].map(lambda p: PRODUCTS[p][2])
    bad = f[(f["value"] < lo) | (f["value"] > hi)]
    for _, b in bad.iterrows():
        print(f"Out of range, skipped: {b['county']} {b['month']} {b['col']} = {b['value']}")
    f = f.drop(bad.index)
    p = f.groupby(["county", "month", "col"])["value"].mean().unstack("col")
    return p


def fmt(col, v):
    return f"{round(v):.1f}" if col != "maize_kes_kg" else f"{round(v, 1):.1f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=months_ago(18), help="first month to fetch, YYYY-MM-DD")
    ap.add_argument("--file", help="read a downloaded FEWS NET csv instead of the API")
    a = ap.parse_args()

    counties = set(pd.read_csv(ROOT / "app" / "raw_data" / "counties.csv")["county"])
    try:
        raw = pd.read_csv(a.file, low_memory=False) if a.file else download(a.since)
    except Exception as e:
        print(f"FEWS NET not reachable ({e}). Nothing changed; next week's run will try again.")
        return
    if a.file:
        raw = raw[raw["period_date"].astype(str) >= a.since[:10]]
    new = ndma_prices(raw, counties)
    if new.empty:
        print("No NDMA prices in the download. Nothing changed.")
        return

    with open(OUT, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    head, body = rows[0], rows[1:]
    ix = {c: i for i, c in enumerate(head)}
    have = {(r[ix["county"]], r[ix["month"]]): r for r in body}

    filled, added, differ = 0, 0, []
    for (county, month), vals in new.iterrows():
        row = have.get((county, month))
        is_new = row is None
        if is_new:
            row = [""] * len(head)
            row[ix["county"]], row[ix["month"]], row[ix["source"]] = county, month, SOURCE
        touched = False
        for col, v in vals.items():
            if pd.isna(v):
                continue
            cur = row[ix[col]]
            if cur == "":
                row[ix[col]] = fmt(col, v)
                touched = True
            elif abs(float(cur) / v - 1) > TOLERANCE:
                differ.append(f"{county} {month} {col}: file {float(cur):,.0f}, FEWS NET {v:,.0f}")
        if is_new:
            body.append(row)
            have[(county, month)] = row
            added += 1
        elif touched:
            filled += 1
            if SOURCE not in row[ix["source"]]:
                row[ix["source"]] = row[ix["source"]] + "; gaps filled from " + SOURCE

    if added or filled:
        body.sort(key=lambda r: (r[ix["county"]], r[ix["month"]]))
        with open(OUT, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(head)
            w.writerows(body)

    n_counties = len({r[ix["county"]] for r in body})
    print(f"Added {added} new county months, filled gaps in {filled}. The file now covers {n_counties} counties, "
          f"latest month {max(r[ix['month']] for r in body)}.")
    if differ:
        print(f"{len(differ)} values in the file differ from FEWS NET by more than 2% (kept the file's value):")
        for d in differ:
            print("  " + d)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"fews=livestock +{added} rows\n")


if __name__ == "__main__":
    sys.exit(main())
