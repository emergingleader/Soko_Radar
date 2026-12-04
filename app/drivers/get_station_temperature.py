"""Download real measured temperatures from Kenya Meteorological Department weather stations (shared through NOAA GSOD).

For each county it finds the nearest active KMD station within 150 km of the county centre, downloads its daily readings
from 2005 on, and saves monthly figures to app/raw_data/county_temperature_stations.csv:
    county, month, station, station_km, tmean_c, tmax_c, hot_days_35c, days_with_data

Run from the repo folder:  python get_station_temperature.py
Free, no account or key. Downloads 8 files at a time and keeps them in ~/sokoradar_gsod_cache,
so if it stops, run it again and it carries on where it left off.
"""
import io
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd
import requests

STATIONS_URL = "https://www.ncei.noaa.gov/pub/data/noaa/isd-history.csv"
DAILY_URL = "https://www.ncei.noaa.gov/data/global-summary-of-the-day/access/{year}/{sid}.csv"
COUNTIES = Path("app/raw_data/counties.csv")
OUT = Path("app/raw_data/county_temperature_stations.csv")
FIRST_YEAR = 2005
MAX_KM = 150
HOT_C = 35
CACHE = Path.home() / "sokoradar_gsod_cache"
_local = threading.local()


def km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


def get(url):
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    for attempt in range(3):
        try:
            r = _local.s.get(url, timeout=30)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.text
        except requests.RequestException:
            time.sleep(3 * (attempt + 1))
    return None


def kenya_stations():
    s = pd.read_csv(io.StringIO(get(STATIONS_URL)), dtype=str)
    s = s[(s["CTRY"] == "KE") & s["LAT"].notna() & s["LON"].notna()].copy()
    s["LAT"], s["LON"] = s["LAT"].astype(float), s["LON"].astype(float)
    s = s[s["END"].astype(int) >= int(f"{date.today().year - 1}0101")]          # still reporting
    s["sid"] = s["USAF"] + s["WBAN"]
    return s


def to_c(f):
    f = pd.to_numeric(f, errors="coerce")
    return ((f.where(f < 9000)) - 32) * 5 / 9                                    # 9999.9 means missing


def year_file(sid, year):
    """One station year, from the cache if already downloaded (past years never change)."""
    f = CACHE / f"{sid}_{year}.csv"
    if f.exists() and year < date.today().year:
        return f.read_text(encoding="utf-8") or None
    text = get(DAILY_URL.format(year=year, sid=sid))
    f.write_text(text or "", encoding="utf-8")
    return text


def station_months(sid):
    CACHE.mkdir(exist_ok=True)
    years = range(FIRST_YEAR, date.today().year + 1)
    with ThreadPoolExecutor(8) as pool:
        texts = list(pool.map(lambda y: year_file(sid, y), years))
    parts = [pd.read_csv(io.StringIO(t), usecols=["DATE", "TEMP", "MAX"]) for t in texts if t]
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts)
    d["month"] = pd.to_datetime(d["DATE"]).dt.to_period("M").dt.to_timestamp()
    d["tmean_c"], d["tmax_c"] = to_c(d["TEMP"]), to_c(d["MAX"])
    d["hot"] = d["tmax_c"] >= HOT_C
    return d.groupby("month").agg(tmean_c=("tmean_c", "mean"), tmax_c=("tmax_c", "mean"),
                                  hot_days_35c=("hot", "sum"), days_with_data=("tmean_c", "count")).reset_index()


def main():
    counties = pd.read_csv(COUNTIES)
    print("Getting the list of Kenyan weather stations from NOAA...")
    st = kenya_stations()
    print(f"  {len(st)} active stations in Kenya")

    picks = []
    for _, c in counties.iterrows():
        d = st.assign(km=[km(c["center_lat"], c["center_lon"], a, b) for a, b in zip(st["LAT"], st["LON"])])
        near = d[d["km"] <= MAX_KM].sort_values("km")
        if near.empty:
            print(f"  {c['county']:<16} no station within {MAX_KM} km, skipped")
        else:
            n = near.iloc[0]
            picks.append((c["county"], n["sid"], n["STATION NAME"], round(n["km"])))
            print(f"  {c['county']:<16} {n['STATION NAME']} ({round(n['km'])} km)")

    rows, cache = [], {}
    for i, (county, sid, name, dist) in enumerate(picks, 1):
        print(f"Downloading {i}/{len(picks)}: {name} for {county}...")
        if sid not in cache:
            cache[sid] = station_months(sid)
        m = cache[sid]
        if not m.empty:
            rows.append(m.assign(county=county, station=name, station_km=dist))
    if not rows:
        raise SystemExit("No temperature data came back. Check your internet and try again.")
    out = pd.concat(rows)[["county", "month", "station", "station_km", "tmean_c", "tmax_c", "hot_days_35c", "days_with_data"]]
    out = out[out["days_with_data"] >= 15].round({"tmean_c": 1, "tmax_c": 1})                              # skip months with too few readings
    out["month"] = out["month"].dt.strftime("%Y-%m")
    out.to_csv(OUT, index=False)
    print(f"\nSaved {len(out):,} county months for {out['county'].nunique()} counties to {OUT}")
    print(out[out["month"] == out["month"].max()].sort_values("tmax_c", ascending=False).head(8).to_string(index=False))


if __name__ == "__main__":
    main()
