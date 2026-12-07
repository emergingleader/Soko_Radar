"""
SokoRadar: EPRA pump price updater

Downloads the full pump price table from EPRA's website (all towns, all
periods), keeps the towns SokoRadar needs, fixes overlapping price periods
(mid cycle revisions), and saves a clean CSV. Run it once a month after
EPRA's review on the 14th. There is nothing to edit by hand. EPRA's page only shows about the
last year, so each run keeps the older rows already in the CSV and adds the
new cycle on top, building up the full history over time.

Output: epra_pump_prices.csv in the same folder as this script.
"""

from io import StringIO
from pathlib import Path
import sys

import pandas as pd
import requests

URL = "https://www.epra.go.ke/pump-prices"
OUT_FILE = Path(__file__).with_name("epra_pump_prices.csv")

# Towns SokoRadar shows. Pastoral counties first, then major market towns.
TOWNS = [
    "Garissa", "Wajir", "Mandera", "Isiolo", "Marsabit", "Moyale", "Lodwar",
    "Nairobi", "Mombasa", "Kisumu", "Nakuru", "Eldoret",
]


def fetch_table() -> pd.DataFrame:
    headers = {"User-Agent": "Mozilla/5.0 (SokoRadar price updater)"}
    resp = requests.get(URL, headers=headers, timeout=60)
    resp.raise_for_status()
    tables = pd.read_html(StringIO(resp.text))
    for t in tables:
        cols = [str(c).strip().lower() for c in t.columns]
        if "town" in cols and any("super" in c for c in cols):
            return t
    sys.exit("Could not find the pump price table on the EPRA page. "
             "The page layout may have changed.")


def clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=lambda c: str(c).strip())
    rename = {}
    for c in df.columns:
        lc = c.lower()
        if lc == "from":
            rename[c] = "from_date"
        elif lc == "to":
            rename[c] = "to_date"
        elif lc == "town":
            rename[c] = "town"
        elif "super" in lc or "pms" in lc:
            rename[c] = "super_pms"
        elif "diesel" in lc or "ago" in lc:
            rename[c] = "diesel_ago"
        elif "kerosene" in lc or "ik" in lc:
            rename[c] = "kerosene_ik"
    df = df.rename(columns=rename)[
        ["from_date", "to_date", "town", "super_pms", "diesel_ago", "kerosene_ik"]
    ]

    df["town"] = df["town"].astype(str).str.strip()
    df["from_date"] = pd.to_datetime(df["from_date"], dayfirst=True, errors="coerce")
    df["to_date"] = pd.to_datetime(df["to_date"], dayfirst=True, errors="coerce")
    for c in ["super_pms", "diesel_ago", "kerosene_ik"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["from_date", "to_date", "town"]).drop_duplicates()

    # Keep only SokoRadar towns (case insensitive match)
    wanted = {t.lower() for t in TOWNS}
    found = set(df["town"].str.lower())
    missing = sorted(t for t in TOWNS if t.lower() not in found)
    if missing:
        print("Not found on EPRA's table (check spelling):", ", ".join(missing))
    df = df[df["town"].str.lower().isin(wanted)].copy()

    # Fix overlapping periods: when EPRA revises prices mid cycle
    # (for example 15-04-2026 and 16-04-2026 both ending 14-05-2026),
    # the earlier row ends the day before the revision starts.
    df = df.sort_values(["town", "from_date"]).reset_index(drop=True)
    next_from = df.groupby("town")["from_date"].shift(-1)
    overlap = next_from.notna() & (next_from <= df["to_date"])
    df.loc[overlap, "to_date"] = next_from[overlap] - pd.Timedelta(days=1)
    df["revised_mid_cycle"] = overlap

    # Month label for the app (the month the cycle starts in)
    df["cycle_month"] = df["from_date"].dt.to_period("M").astype(str)
    return df.sort_values(["from_date", "town"], ascending=[False, True])


def merge_with_history(new: pd.DataFrame) -> pd.DataFrame:
    """EPRA's page only shows about the last year, so keep older rows
    from the existing CSV and add or update rows from today's download."""
    if not OUT_FILE.exists():
        return new
    old = pd.read_csv(OUT_FILE, parse_dates=["from_date", "to_date"])
    both = pd.concat([old, new], ignore_index=True)
    both = both.drop_duplicates(subset=["town", "from_date"], keep="last")
    return both.sort_values(["from_date", "town"], ascending=[False, True])


def main():
    raw = fetch_table()
    df = merge_with_history(clean(raw))

    # Warn if a town is missing from EPRA's latest cycle (it happens,
    # e.g. Mombasa was left out of the 15-10-2026 list)
    latest = df["from_date"].max()
    in_latest = set(df.loc[df["from_date"] == latest, "town"])
    gaps = [t for t in TOWNS if t not in in_latest]
    if gaps:
        print("Missing from EPRA's latest cycle (app should show last known price):",
              ", ".join(gaps))

    out = df.copy()
    out["from_date"] = out["from_date"].dt.strftime("%Y-%m-%d")
    out["to_date"] = out["to_date"].dt.strftime("%Y-%m-%d")
    out.to_csv(OUT_FILE, index=False)

    print(f"Saved {len(out)} rows for {out['town'].nunique()} towns to {OUT_FILE}")
    print(f"Latest EPRA cycle starts: {latest:%d-%m-%Y}")
    print(df[df["from_date"] == latest][["town", "super_pms", "diesel_ago", "kerosene_ik"]]
          .to_string(index=False))


if __name__ == "__main__":
    main()
