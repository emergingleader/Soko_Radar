"""Add or correct one month of Kenya's 12-month inflation (KNBS / CBK) in SokoRadar.

Run from the repo folder, with the month and the rate:
    python app/drivers/update_inflation.py 2026-11 7.6

It updates two files:
    app/drivers/sources/cbk_inflation.csv            the source table build_drivers.py reads
    app/raw_data/national_drivers_2006_2024.csv      the file the app reads (only the inflation cell; other cells untouched)
The forecast model only uses months that have prices, so a month ahead of the price data changes no forecast.
"""
import csv
import re
import sys
from pathlib import Path

SRC = Path("app/drivers/sources/cbk_inflation.csv")
NAT = Path("app/raw_data/national_drivers_2006_2024.csv")
COL = "Overall inflation, 12-month (%)"

if len(sys.argv) != 3 or not re.fullmatch(r"\d{4}-\d{2}", sys.argv[1]):
    sys.exit("Use it like this:  python app/drivers/update_inflation.py 2026-11 7.6")
month, rate = sys.argv[1], float(sys.argv[2])
if not 0 <= rate < 50:
    sys.exit(f"{rate} does not look like an inflation rate. Nothing was changed.")


def update(path, key, col, newest_first):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    head, body = rows[0], rows[1:]
    i, j = head.index(key), head.index(col)
    for r in body:
        if r[i] == month:
            old = r[j]
            r[j] = f"{rate:.2f}"
            break
    else:
        old = None
        r = [""] * len(head)
        r[i], r[j] = month, f"{rate:.2f}"
        body.append(r)
    body.sort(key=lambda r: r[i], reverse=newest_first)
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerows([head] + body)
    print(f"  {path}: {month} " + (f"changed from {old} to {rate}" if old else f"added at {rate}"))


print(f"Setting inflation for {month} to {rate}%")
update(SRC, "month", "inflation_12m", newest_first=True)
update(NAT, "Month", COL, newest_first=False)
print("Done. The ticker on the app shows it after you push.")
