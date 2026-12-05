"""Confidence label for each forecast: High, Medium or Low.

It comes from two honest facts, not from a guess:
  1. How far past forecasts for this food and horizon were off. The likely range on each card is learned from those
     past errors, so a narrow range means the food has been forecast well before.
  2. Whether this month's price was recorded in the market (KAMIS) or estimated.

  High    range within 15% of the forecast and a recorded price
  Medium  range within 25%, or a narrow range with an estimated price
  Low     range wider than 25%, or a wider range on an estimated price
"""
import pandas as pd

LEVELS = ["Low", "Medium", "High"]
WORDS = {"en": {"High": "High", "Medium": "Medium", "Low": "Low"},
         "sw": {"High": "Juu", "Medium": "Wastani", "Low": "Chini"},
         "so": {"High": "Sare", "Medium": "Dhexdhexaad", "Low": "Hoose"}}
COLOUR = {"High": "#7ee2a8", "Medium": "#ffc266", "Low": "#ff8a7a"}


def level(row):
    f, lo, hi = row["forecast_price_kes"], row["range_low_kes"], row["range_high_kes"]
    if pd.isna(f) or pd.isna(lo) or pd.isna(hi) or f <= 0:
        return "Low"
    half = (hi - lo) / 2 / f
    score = 2 if half <= 0.15 else (1 if half <= 0.25 else 0)
    if not bool(row.get("origin_price_is_real", False)):
        score -= 1
    return LEVELS[max(score, 0)]


def badge(row):
    lv = level(row)
    return (f'<div style="margin-top:8px;font-size:0.78rem;letter-spacing:0.04em;color:{COLOUR[lv]}">'
            f'● CONFIDENCE: {lv.upper()}</div>')


NOTE = ("Confidence shows how far past forecasts for this food were off (the width of the likely range) and whether "
        "this month's price was recorded in the market or estimated. High: within 15% and recorded. "
        "Medium: within 25%. Low: wider, or estimated with a wide range.")
