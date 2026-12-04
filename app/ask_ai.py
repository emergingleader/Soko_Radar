"""Ask SokoRadar: an AI helper that answers questions in Swahili, Somali or English
using only SokoRadar's own numbers (food price forecasts, jump warnings, drought signal, NDMA livestock prices).

How it works:
  1. From the question, find the counties and foods it is about (sidebar county if none is named).
  2. Collect those numbers from the app into a short data sheet.
  3. Send the question and the data sheet to Claude (Haiku), with instructions to answer only from the sheet.
  4. Show the answer, and the exact numbers it used, under it.

The API key is read from Streamlit secrets (ANTHROPIC_API_KEY). It is never in the code or on GitHub.
Limits: 15 questions per visitor session and 300 per day for the whole app, so the bill cannot run away.
"""
import datetime as dt
import re
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

MODEL = "claude-haiku-5-5"
API_URL = "https://api.anthropic.com/v1/messages"
PER_SESSION = 15
PER_DAY = 300

# words people may use for each food, in English, Swahili and Somali
FOOD_WORDS = {
    "Dry Maize": ["maize", "corn", "mahindi", "galley", "gallay", "unga"],
    "Beans Rosecoco": ["beans", "bean", "maharagwe", "maharage", "digir", "rosecoco"],
    "Sorghum": ["sorghum", "mtama", "masago", "haruur"],
    "Red Irish Potatoes": ["potato", "potatoes", "viazi", "baradho", "waru"],
}
LIVESTOCK_WORDS = ["goat", "goats", "cattle", "cow", "camel", "livestock", "drought", "pasture", "rain",
                   "mbuzi", "ng'ombe", "ngombe", "ngamia", "mifugo", "ukame", "malisho", "mvua",
                   "ri'", "riyo", "ari", "lo'", "geel", "xoolo", "xoolaha", "abaar", "daaq", "roob"]

EXAMPLES = [
    "Bei ya mahindi Kitui mwezi ujao?",
    "Should I sell my goats in Wajir now?",
    "Qiimaha galleyda Garissa ma kor u kacayaa?",
    "Which foods may jump in price in Nairobi?",
]

SYSTEM = """You are Ask SokoRadar, a helper for Kenyan farmers, traders and county officers.
Answer ONLY from the DATA SHEET you are given. Never invent prices, dates or forecasts.
If the data sheet does not have what the user asks, say so plainly and suggest what SokoRadar can answer.
Reply in the same language as the question: Swahili, Somali or English.
Keep it short: at most 4 sentences, plain words, no tables, no markdown headings.
Give prices as KES with the unit, and mention the likely range when you give a forecast.
For a yes or no question like whether to sell or buy, give the signal from the data and the main reason,
and remind the user that the final decision is theirs.
End with one short source line, for example: "Source: SokoRadar forecast from KAMIS market prices"
or "Source: NDMA drought bulletin and satellite pasture data"."""


@st.cache_resource
def _daily_counter():
    return {"day": None, "n": 0}


def _api_key():
    try:
        return st.secrets["ANTHROPIC_API_KEY"]
    except Exception:
        return None


def find_counties(question, counties, default):
    q = question.lower()
    hits = [c for c in counties if re.search(r"\b" + re.escape(c.lower()) + r"\b", q)]
    return hits[:3] or [default]


def find_foods(question):
    q = question.lower()
    return [food for food, words in FOOD_WORDS.items() if any(w in q for w in words)]


def wants_livestock(question):
    q = question.lower()
    return any(w in q for w in LIVESTOCK_WORDS)


def food_sheet(result, counties, foods):
    """Forecast rows for these counties and foods, as short lines."""
    lines = []
    r = result[result["county"].isin(counties) & result["commodity"].isin(foods)].copy()
    if r.empty:
        return lines
    r = r.sort_values(["county", "commodity", "price_type", "horizon"])
    for (county, food, ptype), g in r.groupby(["county", "commodity", "price_type"]):
        first = g.iloc[0]
        unit = "kg"
        now = f"{first['origin_price_kes']:,.0f}" + ("" if bool(first["origin_price_is_real"]) else " (estimate)")
        parts = []
        for _, x in g.iterrows():
            rng = ""
            if pd.notna(x.get("range_low_kes")) and pd.notna(x.get("range_high_kes")):
                rng = f", likely {x['range_low_kes']:,.0f} to {x['range_high_kes']:,.0f}"
            jump = ", WARNING may jump 15%+" if bool(x["alert"]) else ""
            parts.append(f"{pd.Timestamp(x['target_month']):%b %Y}: {x['forecast_price_kes']:,.0f} "
                         f"({x['forecast_change_pct']:+.1f}%{rng}{jump})")
        season = f" Season note: {first['phase_message']}." if isinstance(first.get("phase_message"), str) and first.get("phase_message") else ""
        lines.append(f"- {food}, {county}, {ptype.lower()} price per {unit}: now KES {now} "
                     f"({pd.Timestamp(first['origin_month']):%b %Y}). Forecast: " + "; ".join(parts) + "." + season)
    return lines


def livestock_sheet(raw, counties):
    """Drought signal and NDMA livestock prices for arid counties named in the question."""
    lines = []
    try:
        import pastoral
        vci = pastoral.load_vci(raw)
    except Exception:
        return lines
    arid = set(vci.loc[vci["asal"] == "Arid", "county"])
    lv_path = Path(raw) / "ndma_livestock.csv"
    lv = pd.read_csv(lv_path) if lv_path.exists() else pd.DataFrame()
    for county in counties:
        if county not in arid:
            continue
        g = vci[vci["county"] == county].sort_values("month")
        now, prev = g["vci3"].iloc[-1], g["vci3"].iloc[-2]
        _, signal, why = pastoral.herder_signal(now, prev, None, None)
        lines.append(f"- {county} drought signal ({g['month'].iloc[-1]:%b %Y}): {signal}. Pasture index "
                     f"{now:.0f}/100 (below 35 is drought), last month {prev:.0f}. {why}")
        if not lv.empty:
            x = lv[(lv["county"] == county) & lv["goat_kes"].notna()].sort_values("month")
            if not x.empty:
                last = x.iloc[-1]
                bits = [f"goat KES {last['goat_kes']:,.0f}"]
                if pd.notna(last.get("cattle_kes")):
                    bits.append(f"cattle KES {last['cattle_kes']:,.0f}")
                if pd.notna(last.get("camel_kes")):
                    bits.append(f"camel KES {last['camel_kes']:,.0f}")
                if pd.notna(last.get("maize_kes_kg")):
                    bits.append(f"maize KES {last['maize_kes_kg']:,.0f} per kg")
                lines.append(f"- {county} NDMA livestock prices ({last['month']}): " + ", ".join(bits) + ".")
    return lines


def build_sheet(question, result, raw, default_county):
    counties = find_counties(question, sorted(result["county"].unique()), default_county)
    foods = find_foods(question)
    livestock = wants_livestock(question)
    # a livestock question with no food named gets only livestock data; otherwise all four foods by default
    lines = [] if (livestock and not foods) else food_sheet(result, counties, foods or list(FOOD_WORDS))
    if livestock or not lines:
        lines += livestock_sheet(raw, counties)
    if not lines:                     # e.g. a livestock question about a county without NDMA data
        lines = food_sheet(result, counties, list(FOOD_WORDS))
    if not lines:
        lines = [f"- No SokoRadar data found for {', '.join(counties)}."]
    head = f"DATA SHEET (SokoRadar, {dt.date.today():%d %b %Y}). Counties: {', '.join(counties)}."
    return head + "\n" + "\n".join(lines)


def ask_claude(key, question, sheet):
    r = requests.post(
        API_URL,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 350, "system": SYSTEM,
              "messages": [{"role": "user", "content": f"{sheet}\n\nQUESTION: {question}"}]},
        timeout=40,
    )
    if r.status_code != 200:
        raise RuntimeError(f"AI service error {r.status_code}: {r.text[:200]}")
    data = r.json()
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()


def ask_tab(result, raw, county):
    st.subheader("Ask SokoRadar")
    st.caption("Ask about food prices or livestock in Swahili, Somali or English. "
               "Answers come only from SokoRadar's forecasts, NDMA bulletins and satellite data.")

    key = _api_key()
    if "ask_history" not in st.session_state:
        st.session_state.ask_history = []
        st.session_state.ask_count = 0

    cols = st.columns(2)
    picked = None
    for i, ex in enumerate(EXAMPLES):
        if cols[i % 2].button(ex, key=f"ask_ex_{i}", use_container_width=True):
            picked = ex

    for turn in st.session_state.ask_history:
        with st.chat_message("user"):
            st.write(turn["q"])
        with st.chat_message("assistant", avatar=":material/eco:"):
            st.write(turn["a"])
            with st.expander("Numbers this answer used"):
                st.text(turn["sheet"])

    typed = st.chat_input("Uliza / Weydii / Ask a question")
    question = (typed or picked or "").strip()
    if not question:
        if not key:
            st.info("The AI is not switched on yet. Add ANTHROPIC_API_KEY in the app's Streamlit secrets. "
                    "Until then, questions show the numbers SokoRadar would use.")
        return
    question = question[:300]

    sheet = build_sheet(question, result, raw, county)
    counter = _daily_counter()
    today = dt.date.today().isoformat()
    if counter["day"] != today:
        counter["day"], counter["n"] = today, 0

    if not key:
        answer = "The AI is not switched on yet, so here are the numbers SokoRadar has for your question."
    elif st.session_state.ask_count >= PER_SESSION:
        answer = f"You have asked {PER_SESSION} questions in this visit. Please come back later."
    elif counter["n"] >= PER_DAY:
        answer = "Ask SokoRadar has reached today's limit. Please try again tomorrow."
    else:
        with st.spinner("Thinking..."):
            try:
                answer = ask_claude(key, question, sheet)
                st.session_state.ask_count += 1
                counter["n"] += 1
            except Exception:
                answer = "Sorry, the AI could not answer just now. The numbers SokoRadar has are below."
    st.session_state.ask_history.append({"q": question, "a": answer, "sheet": sheet})
    st.rerun()
