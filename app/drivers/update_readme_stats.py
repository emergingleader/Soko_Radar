"""Writes a small table of live numbers into README.md, between <!-- stats:start --> and <!-- stats:end -->.
Run by the weekly Update drivers job, or by hand from the repo folder:  python app/drivers/update_readme_stats.py"""
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "app" / "raw_data"
README = ROOT / "README.md"
START, END = "<!-- stats:start -->", "<!-- stats:end -->"


def month(m):
    return pd.Timestamp(str(m)[:7] + "-01").strftime("%B %Y")


def drought_counties():
    c = pd.read_csv(RAW / "county_climate_chirps_ndvi.csv")
    k = pd.read_csv(RAW / "counties.csv")[["county", "pcode", "asal"]]
    c["month"] = pd.to_datetime(c["month"])
    c = c.dropna(subset=["ndvi"])
    c["cm"] = c["month"].dt.month
    base = c[c["month"].dt.year <= 2024].groupby(["county_pcode", "cm"])["ndvi"].agg(lo="min", hi="max")
    c = c.join(base, on=["county_pcode", "cm"])
    c["vci"] = ((c["ndvi"] - c["lo"]) / (c["hi"] - c["lo"]) * 100).clip(0, 100)
    c = c.sort_values(["county_pcode", "month"])
    c["vci3"] = c.groupby("county_pcode")["vci"].transform(lambda s: s.rolling(3).mean())
    c = c.merge(k, left_on="county_pcode", right_on="pcode").dropna(subset=["vci3"])
    last = c[c["month"] == c["month"].max()]
    dry = last[(last["asal"] == "Arid") & (last["vci3"] < 35)].sort_values("vci3")
    return c["month"].max(), ", ".join(f"{r.county} ({r.vci3:.0f})" for r in dry.itertuples()) or "none"


def main():
    p = pd.read_csv(RAW / "prices_after_2024.csv")
    rec = p[p["flag"].astype(str).str.startswith("Observed")]
    last_p = rec["month"].max()
    n_rec = rec.loc[rec["month"] == last_p, "county"].nunique()
    nat = pd.read_csv(RAW / "national_drivers_2006_2024.csv")
    inf = nat.dropna(subset=["Overall inflation, 12-month (%)"]).iloc[-1]
    fx = nat.dropna(subset=["KES per USD"]).iloc[-1]
    pasture_month, dry = drought_counties()

    table = "\n".join([
        f"_Updated automatically on {date.today():%d %B %Y}._", "", "| | |", "|---|---|",
        f"| Food prices recorded up to | {month(last_p)} ({n_rec} counties with market prices that month) |",
        f"| Forecasts | 47 counties, 1 to 3 months ahead, with a likely range and a confidence label |",
        f"| Inflation (KNBS) | {inf['Overall inflation, 12-month (%)']:.1f}% in {month(inf['Month'])} |",
        f"| Shilling | KES {fx['KES per USD']:.2f} per US$ in {month(fx['Month'])} |",
        f"| Pasture data up to | {pasture_month:%B %Y} |",
        f"| Arid counties in drought (pasture index below 35) | {dry} |",
    ])
    text = README.read_text(encoding="utf-8")
    block = f"{START}\n{table}\n{END}"
    if START in text and END in text:
        text = text[:text.index(START)] + block + text[text.index(END) + len(END):]
    else:
        lines = text.split("\n")
        at = next((i + 1 for i, l in enumerate(lines) if l.startswith("**Live app:**")), 3)
        lines[at:at] = ["", "## Live numbers", "", block]
        text = "\n".join(lines)
    README.write_text(text, encoding="utf-8")
    print(table)


if __name__ == "__main__":
    main()
