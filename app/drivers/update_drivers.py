"""Update SokoRadar's monthly drivers on their own (run every week by .github/workflows/update-drivers.yml).

  1. Inflation, 12-month    from the "Key Rates" box on the Central Bank of Kenya site (it follows the KNBS release)
  2. El Nino index (ONI)    from NOAA, the 3-month season centred on the month, as in build_drivers.py
  3. Pasture (NDVI)         from WFP's Kenya NDVI file on HDX, with the same method as update_ndvi.py,
                            adding a month only when all 47 counties have all 3 ten-day readings
  4. Rainfall               from WFP's Kenya CHIRPS rainfall file on HDX. Before writing, it rebuilds the months the
                            app already has and only goes ahead if it matches them (so the numbers never shift)
  5. Shilling (KES per USD) monthly mean of the daily rate, scaled to match the app's CBK figures on the months
                            both have (the same way diesel was scaled to the team file)

Each part checks its numbers and leaves the files as they are if anything looks wrong, so one broken website
never breaks the app. Run it by hand from the repo folder:  python app/drivers/update_drivers.py
"""
import csv
import io
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
RAW = HERE.parent / "raw_data"
NAT = RAW / "national_drivers_2006_2024.csv"
CLIMATE = RAW / "county_climate_chirps_ndvi.csv"
CBK_SRC = HERE / "sources" / "cbk_inflation.csv"
CBK_URL = "https://www.centralbank.go.ke/inflation-rates/"
ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
HDX_API = "https://data.humdata.org/api/3/action/package_show?id=ken-ndvi-subnational"
HDX_RAIN = "https://data.humdata.org/api/3/action/package_show?id=ken-rainfall-subnational"
FX_URL = "https://query1.finance.yahoo.com/v8/finance/chart/KES=X?range=5y&interval=1d"
HEADERS = {"User-Agent": "Mozilla/5.0 (SokoRadar data update; github.com/sirajiali-hub/Soko_Radar)"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
changes, warnings = [], []


def warn(msg):
    warnings.append(msg)
    print(f"::warning::{msg}")


def latest_allowed():
    """No data can be for a month after the current one."""
    t = date.today()
    return f"{t.year}-{t.month:02d}"


def _row(line):
    return next(csv.reader([line]))


def _line(fields):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow(fields)
    return buf.getvalue()


def set_cell(path, key_col, key, col, value, newest_first, fmt="{:.2f}"):
    """Set one cell in a csv, adding the row if the month is new. Every other line stays byte for byte the same."""
    lines = path.read_text(encoding="utf-8").splitlines()
    head = _row(lines[0])
    i, j = head.index(key_col), head.index(col)
    text_value = fmt.format(value) if isinstance(value, float) else str(value)
    for n in range(1, len(lines)):
        f = _row(lines[n])
        if f[i] == key:
            if f[j] == text_value or (f[j] and isinstance(value, float) and abs(float(f[j]) - value) < 1e-9):
                return False
            f[j] = text_value
            lines[n] = _line(f)
            break
    else:
        f = [""] * len(head)
        f[i], f[j] = key, text_value
        lines.append(_line(f))
        lines = [lines[0]] + sorted(lines[1:], key=lambda l: _row(l)[i], reverse=newest_first)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


# ---------------------------------------------------------------- 1. inflation
def update_inflation():
    try:
        html = requests.get(CBK_URL, headers=HEADERS, timeout=60).text
    except requests.RequestException as e:
        return warn(f"Inflation: could not reach the CBK site ({e.__class__.__name__}). Nothing changed.")
    if len(html) < 5000 or "Inflation" not in html:
        return print("Inflation: the CBK site does not allow automatic reading. After KNBS publishes, add it by hand: "
                     "python app/drivers/update_inflation.py <month> <rate>")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    m = re.search(r"Inflation Rate\s*([0-9]+(?:\.[0-9]+)?)\s*%\s*([A-Za-z]{3,9})\.?\s*(\d{4})", text)
    if not m:
        return warn("Inflation: the CBK page layout changed, the rate was not found. Nothing changed.")
    rate, mon, year = float(m.group(1)), MONTHS.get(m.group(2)[:3].lower()), int(m.group(3))
    month = f"{year}-{mon:02d}" if mon else None
    nat = pd.read_csv(NAT)
    last = nat.dropna(subset=["Overall inflation, 12-month (%)"])["Month"].max()
    if not month or not 0 <= rate < 40 or month > latest_allowed():
        return warn(f"Inflation: CBK shows {m.group(0)!r}, which does not look right. Nothing changed.")
    if month < last:
        return print(f"Inflation: CBK still shows {month}; SokoRadar already has {last}.")
    if set_cell(NAT, "Month", month, "Overall inflation, 12-month (%)", rate, newest_first=False):
        set_cell(CBK_SRC, "month", month, "inflation_12m", rate, newest_first=True)
        changes.append(f"inflation {month} {rate}%")
        print(f"Inflation: {month} set to {rate}%")
    else:
        print(f"Inflation: {month} already {rate}%")


# ---------------------------------------------------------------- 2. El Nino index
def update_oni():
    try:
        oni = pd.read_csv(io.StringIO(requests.get(ONI_URL, headers=HEADERS, timeout=60).text), sep=r"\s+")
    except Exception as e:
        return warn(f"ONI: could not read the NOAA file ({e.__class__.__name__}). Nothing changed.")
    centre = {"DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4, "AMJ": 5, "MJJ": 6, "JJA": 7, "JAS": 8, "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12}
    if not {"SEAS", "YR", "ANOM"} <= set(oni.columns):
        return warn("ONI: the NOAA file layout changed. Nothing changed.")
    oni["month"] = oni["YR"].astype(str) + "-" + oni["SEAS"].map(centre).map("{:02d}".format)
    oni = oni.set_index("month")["ANOM"]
    nat = pd.read_csv(NAT)
    todo = nat.loc[(nat["Month"] >= "2025-01") & nat["ONI (El Nino index)"].isna(), "Month"]
    for month in todo:
        if month in oni.index and -4 < oni[month] < 4:
            v = float(oni[month])
            v = (1 if v >= 0 else -1) * int(abs(v) * 10 + 0.5) / 10 + 0.0
            set_cell(NAT, "Month", month, "ONI (El Nino index)", v, newest_first=False, fmt="{:.1f}")
            set_cell(NAT, "Month", month, "ENSO phase", "El Nino" if v >= 0.5 else ("La Nina" if v <= -0.5 else "Neutral"),
                     newest_first=False)
            changes.append(f"ONI {month} {v}")
            print(f"ONI: {month} set to {v}")
    if not len(todo):
        print("ONI: nothing missing")


# ---------------------------------------------------------------- 3. pasture (NDVI)
def update_pasture():
    try:
        res = requests.get(HDX_API, headers=HEADERS, timeout=60).json()["result"]["resources"]
        url = next(r["url"] for r in res if r["url"].lower().endswith(".csv") and "full" in r["url"].lower())
        raw = requests.get(url, headers=HEADERS, timeout=300).text
    except Exception as e:
        return warn(f"Pasture: could not get the NDVI file from HDX ({e.__class__.__name__}). Nothing changed.")
    d = pd.read_csv(io.StringIO(raw))
    if not {"adm_level", "PCODE", "date", "vim", "vim_avg", "n_pixels"} <= set(d.columns):
        return warn("Pasture: the HDX NDVI file layout changed. Nothing changed.")
    a = d[d["adm_level"] == 2]
    a = a.assign(county_pcode=a["PCODE"].str[:5], m=a["date"].str[:7])
    full = a.groupby(["county_pcode", "m"])["date"].nunique().unstack()          # ten-day readings per county and month
    clim = pd.read_csv(CLIMATE)
    pcodes = sorted(clim["county_pcode"].unique())
    last = clim.dropna(subset=["ndvi"])["month"].max()[:7]
    months = [m for m in sorted(full.columns) if m >= last and m <= latest_allowed()
              and full.reindex(pcodes)[m].fillna(0).min() >= 3]
    if not months:
        return print(f"Pasture: no complete new month yet (latest in SokoRadar {last})")

    backup = CLIMATE.read_text(encoding="utf-8")
    lines = backup.splitlines()
    have = {tuple(l.split(",")[:2]) for l in lines[1:]}
    width = len(lines[0].split(","))
    added = [",".join([p, f"{m}-01"] + [""] * (width - 2)) for m in months for p in pcodes if (p, f"{m}-01") not in have]
    if added:
        body = sorted(lines[1:] + added, key=lambda l: tuple(l.split(",")[:2]))
        CLIMATE.write_text("\n".join([lines[0]] + body) + "\n", encoding="utf-8")
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
        f.write(raw)
    subprocess.run([sys.executable, str(HERE / "update_ndvi.py"), f.name, str(CLIMATE), *months], check=True)
    check = pd.read_csv(CLIMATE)
    new = check[check["month"].str[:7].isin(months)]
    if new["ndvi"].isna().any() or not new["ndvi"].between(-0.2, 1).all() or not new["ndvi_pct"].between(10, 300).all():
        CLIMATE.write_text(backup, encoding="utf-8")
        return warn(f"Pasture: new NDVI for {', '.join(months)} failed the checks. Nothing changed.")
    if CLIMATE.read_text(encoding="utf-8") != backup:
        changes.append(f"pasture {', '.join(months)}")


# ---------------------------------------------------------------- 4. rainfall
def _hdx_csv(api):
    res = requests.get(api, headers=HEADERS, timeout=60).json()["result"]["resources"]
    url = next(r["url"] for r in res if r["url"].lower().endswith(".csv") and "full" in r["url"].lower())
    return pd.read_csv(io.StringIO(requests.get(url, headers=HEADERS, timeout=300).text))


def rain_candidates(d):
    """Every reasonable way to turn WFP's 10-day sub-county rainfall into the app's monthly county columns."""
    a = d[d["adm_level"] == 2].sort_values("date")
    a = a.assign(county=a["PCODE"].str[:5], m=a["date"].str[:7])
    g = a.groupby(["PCODE", "county", "m"]).agg(n=("n_pixels", "first"), dek=("date", "nunique"), s=("rfh", "sum"),
                                                  sa=("rfh_avg", "sum"), r1=("r1h", "last"), r1a=("r1h_avg", "last"),
                                                  r3=("r3h", "last"), r3a=("r3h_avg", "last")).reset_index()
    g = g.sort_values(["PCODE", "m"])
    g["s3"] = g.groupby("PCODE")["s"].transform(lambda x: x.rolling(3).sum())
    g["sa3"] = g.groupby("PCODE")["sa"].transform(lambda x: x.rolling(3).sum())
    for x, y in (("s", "sa"), ("r1", "r1a"), ("r3", "r3a"), ("s3", "sa3")):
        g[f"p_{x}"] = 100 * g[x] / g[y]
    cols = ["s", "sa", "r1", "r1a", "r3", "r3a", "s3", "sa3", "p_s", "p_r1", "p_r3", "p_s3"]
    by = g.groupby(["county", "m"])
    agg = {"mean": by[cols].mean(),
           "weighted": g[cols].mul(g["n"], axis=0).groupby([g["county"], g["m"]]).sum().div(by["n"].sum(), axis=0)}
    c = {"rain_dekads": {"count": by["dek"].max()}, "rain_1m_mm": {}, "rain_1m_pct": {}, "rain_3m_pct": {}}
    for k, v in agg.items():
        c["rain_1m_mm"][f"{k} sum of 10-day"] = v["s"]
        c["rain_1m_mm"][f"{k} 1-month total"] = v["r1"]
        for x, y, col in (("s", "sa", "rain_1m_pct"), ("r1", "r1a", "rain_1m_pct"), ("r3", "r3a", "rain_3m_pct"),
                          ("s3", "sa3", "rain_3m_pct")):
            c[col][f"{k} ratio {x}"] = 100 * v[x] / v[y]
            c[col][f"{k} mean % {x}"] = v[f"p_{x}"]
    return c


def update_rain():
    try:
        d = _hdx_csv(HDX_RAIN)
    except Exception as e:
        return warn(f"Rainfall: could not get the rainfall file from HDX ({e.__class__.__name__}). Nothing changed.")
    need = {"adm_level", "PCODE", "date", "n_pixels", "rfh", "rfh_avg", "r1h", "r1h_avg", "r3h", "r3h_avg"}
    if not need <= set(d.columns):
        return warn(f"Rainfall: the HDX rainfall file layout changed (missing {sorted(need - set(d.columns))}). Nothing changed.")
    cand = rain_candidates(d)
    clim = pd.read_csv(CLIMATE)
    clim["m"] = clim["month"].str[:7]
    old = clim[(clim["rain_dekads"] == 3) & (clim["m"] >= "2023-01")].set_index(["county_pcode", "m"])
    if len(old) < 200:
        return warn("Rainfall: too few existing months to check the method against. Nothing changed.")
    pick = {}
    for col, options in cand.items():
        best = None
        for name, series in options.items():
            both = old[[col]].join(series.rename("new").rename_axis(["county_pcode", "m"]), how="inner").dropna()
            if len(both) < 200:
                continue
            err = ((both["new"] - both[col]).abs() / both[col].abs().clip(lower=1)).quantile([0.5, 0.9])
            if best is None or err[0.9] < best[1][0.9]:
                best = (name, err, series)
        if best is None or best[1][0.5] > 0.005 or best[1][0.9] > 0.03:
            got = f"best was '{best[0]}', 90% of months within {best[1][0.9]:.1%}" if best else "no overlap"
            return warn(f"Rainfall: could not match the app's existing {col} ({got}). Nothing changed.")
        pick[col] = best
        print(f"Rainfall: {col} matches the existing data with '{best[0]}' (90% of months within {best[1][0.9]:.2%})")

    pcodes = sorted(clim["county_pcode"].unique())
    full = clim.groupby("m").apply(lambda x: (x["rain_dekads"] == 3).sum() == len(pcodes))
    last_full = full[full].index.max()
    months = sorted(m for m in pick["rain_dekads"][2].index.get_level_values("m").unique()
                    if last_full < m <= latest_allowed())
    months = [m for m in months if all((p, m) in pick["rain_1m_mm"][2].index for p in pcodes)]
    if not months:
        return print(f"Rainfall: nothing new (complete up to {last_full})")
    backup = CLIMATE.read_text(encoding="utf-8")
    lines = backup.splitlines()
    head = lines[0].split(",")
    have = {tuple(l.split(",")[:2]) for l in lines[1:]}
    lines += [",".join([p, f"{m}-01"] + [""] * (len(head) - 2)) for m in months for p in pcodes if (p, f"{m}-01") not in have]
    lines = [lines[0]] + sorted(lines[1:], key=lambda l: tuple(l.split(",")[:2]))
    for n in range(1, len(lines)):
        f = lines[n].split(",")
        key = (f[0], f[1][:7])
        if key[1] in months:
            for col in ("rain_1m_mm", "rain_1m_pct", "rain_3m_pct", "rain_dekads"):
                v = pick[col][2].get(key)
                if v is None or pd.isna(v) or not (0 <= v < 5000):
                    CLIMATE.write_text(backup, encoding="utf-8")
                    return warn(f"Rainfall: {col} for {key} is missing or out of range. Nothing changed.")
                f[head.index(col)] = str(int(v)) if col == "rain_dekads" else repr(float(v))
            lines[n] = ",".join(f)
    CLIMATE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    changes.append(f"rainfall {', '.join(months)}")
    print(f"Rainfall: written for {', '.join(months)}")


# ---------------------------------------------------------------- 5. shilling
def update_fx():
    try:
        r = requests.get(FX_URL, headers=HEADERS, timeout=60).json()["chart"]["result"][0]
        daily = pd.Series(r["indicators"]["quote"][0]["close"], index=pd.to_datetime(r["timestamp"], unit="s")).dropna()
    except Exception as e:
        return warn(f"Shilling: could not get the daily rate ({e.__class__.__name__}). Nothing changed.")
    daily = daily[(daily > 50) & (daily < 400)]
    monthly = daily.resample("MS").mean()
    monthly.index = monthly.index.strftime("%Y-%m")
    monthly = monthly[monthly.index < latest_allowed()]                       # complete months only
    nat = pd.read_csv(NAT).set_index("Month")["KES per USD"].dropna()
    both = pd.concat([nat.rename("cbk"), monthly.rename("new")], axis=1).dropna()
    both = both[both.index >= "2025-01"]
    if len(both) < 6:
        return warn("Shilling: too few months to check against the app's CBK figures. Nothing changed.")
    ratio = both["cbk"] / both["new"]
    scale, spread = ratio.median(), (ratio / ratio.median() - 1).abs().max()
    if not 0.97 < scale < 1.03 or spread > 0.01:
        return warn(f"Shilling: the daily rate does not track the app's CBK figures (scale {scale:.4f}, "
                    f"largest gap {spread:.2%}). Nothing changed.")
    new = monthly[monthly.index > nat.index.max()]
    for month, v in new.items():
        set_cell(NAT, "Month", month, "KES per USD", float(v * scale), newest_first=False, fmt="{!r}")
        changes.append(f"shilling {month} {v * scale:.2f}")
        print(f"Shilling: {month} set to {v * scale:.2f} (scale {scale:.4f}, checked on {len(both)} months)")
    if new.empty:
        print(f"Shilling: nothing new (latest {nat.index.max()})")


for step in (update_inflation, update_oni, update_fx, update_rain, update_pasture):
    try:
        step()
    except Exception as e:                                          # one broken source never stops the others
        warn(f"{step.__name__}: {e.__class__.__name__}: {e}")

print("\nChanged: " + ("; ".join(changes) if changes else "nothing"))
if warnings:
    print(f"{len(warnings)} warning(s), see above")
out = Path(__import__("os").environ.get("GITHUB_OUTPUT", "/dev/null"))
if out.name != "null":
    with open(out, "a", encoding="utf-8") as f:
        f.write(f"summary={'; '.join(changes) or 'nothing'}\n")
