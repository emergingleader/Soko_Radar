"""Keeps SokoRadar's temperatures current with ERA5 data from Open-Meteo (free, no key). Run every week by the
Update drivers job, or by hand from the repo folder:  python app/drivers/update_temperature.py

The station readings (Kenya Meteorological Department, via NOAA) stop in August 2025. This script:
  1. Fills every month after a county's last station month with ERA5 from Open-Meteo, adjusted to that station:
     it compares both on the months they overlap and adds the typical gap, so the numbers line up.
  2. Fills Mandera and Isiolo, which have no station within 150 km, with ERA5 for the whole period since 2005.
Station rows are never changed. Only complete months are written. If anything looks wrong it changes nothing.
"""
import json
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

RAW = Path(__file__).resolve().parents[1] / "raw_data"
FILE = RAW / "county_temperature_stations.csv"
API = "https://archive-api.open-meteo.com/v1/archive"
ERA5 = "ERA5 estimate (Open-Meteo)"
HOT_C = 35
COLS = ["county", "month", "station", "station_km", "tmean_c", "tmax_c", "hot_days_35c", "days_with_data"]


def fetch(points, start, end):
    """Daily max and mean temperature for a list of (county, lat, lon), a few places per request, slowly,
    because Open-Meteo's free plan limits how much can be asked per minute."""
    out = []
    for i in range(0, len(points), 3):
        chunk = points[i:i + 3]
        params = {"latitude": ",".join(f"{p[1]:.4f}" for p in chunk),
                  "longitude": ",".join(f"{p[2]:.4f}" for p in chunk),
                  "start_date": start, "end_date": end, "timezone": "Africa/Nairobi",
                  "daily": "temperature_2m_max,temperature_2m_mean"}
        for attempt in range(6):
            try:
                r = requests.get(API, params=params, timeout=120)
                if r.status_code == 429:                   # too many requests: wait a minute and try again
                    print("  Open-Meteo asks us to slow down, waiting 65 seconds...")
                    time.sleep(65)
                    continue
                r.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 5:
                    raise
                time.sleep(15 * (attempt + 1))
        else:
            raise SystemExit("Open-Meteo kept refusing (too many requests). Try again in an hour. Nothing was changed.")
        data = r.json()
        data = data if isinstance(data, list) else [data]
        for (county, _, _), d in zip(chunk, data):
            day = d["daily"]
            out.append(pd.DataFrame({"county": county, "date": pd.to_datetime(day["time"]),
                                     "tmax": day["temperature_2m_max"], "tmean": day["temperature_2m_mean"]}))
        print(f"  {min(i + 3, len(points))}/{len(points)} places")
        time.sleep(8)
    return pd.concat(out).dropna()


def monthly(daily, shift_max=None, shift_mean=None):
    d = daily.copy()
    if shift_max is not None:
        d["tmax"] += d["county"].map(shift_max).fillna(0)
        d["tmean"] += d["county"].map(shift_mean).fillna(0)
    d["month"] = d["date"].dt.strftime("%Y-%m")
    m = d.groupby(["county", "month"]).agg(tmean_c=("tmean", "mean"), tmax_c=("tmax", "mean"),
                                           hot_days_35c=("tmax", lambda x: int((x >= HOT_C).sum())),
                                           days_with_data=("tmax", "count")).reset_index()
    return m.assign(station=ERA5, station_km=0)


def main():
    if not FILE.exists():
        raise SystemExit(f"Missing {FILE}. Run get_station_temperature.py first.")
    t = pd.read_csv(FILE)
    stations = t[t["station"] != ERA5]
    k = pd.read_csv(RAW / "counties.csv")[["county", "center_lat", "center_lon"]]
    this_month = date.today().strftime("%Y-%m")
    end = (date.today() - timedelta(days=6)).isoformat()            # ERA5 arrives about 5 days late

    have = stations.groupby("county")["month"].max()
    with_station = [(r.county, r.center_lat, r.center_lon) for r in k.itertuples() if r.county in have.index]
    without = [(r.county, r.center_lat, r.center_lon) for r in k.itertuples() if r.county not in have.index]

    print(f"Getting ERA5 for {len(with_station)} counties with a station, from 2024 (takes a few minutes)...")
    recent = fetch(with_station, "2024-01-01", end)
    raw_m = monthly(recent)
    both = raw_m.merge(stations[["county", "month", "tmax_c", "tmean_c"]], on=["county", "month"],
                       suffixes=("_era5", "_stn"))
    gap = both.assign(dmax=both["tmax_c_stn"] - both["tmax_c_era5"], dmean=both["tmean_c_stn"] - both["tmean_c_era5"])
    g = gap.groupby("county").agg(dmax=("dmax", "median"), dmean=("dmean", "median"), n=("dmax", "count"))
    g = g[g["n"] >= 6]
    if g.empty or g["dmax"].abs().max() > 8:
        raise SystemExit(f"ERA5 does not line up with the stations (largest gap {g['dmax'].abs().max():.1f}°C). "
                         "Nothing was changed.")
    adj = monthly(recent, g["dmax"].to_dict(), g["dmean"].to_dict())
    adj = adj[adj["county"].isin(g.index)]
    adj = adj[adj.apply(lambda r: r["month"] > have[r["county"]], axis=1)]

    print(f"Getting ERA5 since 2005 for counties with no station: {', '.join(c for c, _, _ in without) or 'none'}")
    full = monthly(fetch(without, "2005-01-01", end)) if without else pd.DataFrame(columns=COLS)

    new = pd.concat([adj, full])
    new = new[(new["month"] < this_month) & (new["days_with_data"] >= 25)]
    if not new["tmax_c"].between(10, 45).all():
        raise SystemExit("Some ERA5 temperatures are outside 10 to 45°C. Nothing was changed.")
    new[["tmean_c", "tmax_c"]] = new[["tmean_c", "tmax_c"]].round(1)
    out = pd.concat([stations, new[COLS]]).sort_values(["county", "month"])
    old = pd.read_csv(FILE)
    out.to_csv(FILE, index=False)
    added = len(out) - len(old)
    print(f"Saved. ERA5 months now: {len(new)} ({added:+d} rows), latest month {new['month'].max()}.")
    print("Station adjustment (°C added to ERA5 daytime highs), first 5:", json.dumps(g["dmax"].round(1).head().to_dict()))


if __name__ == "__main__":
    main()
