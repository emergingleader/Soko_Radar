"""Ask SokoRadar: an AI helper that answers questions in Swahili, Somali or English
using only SokoRadar's own numbers (food price forecasts, jump warnings, drought signal, NDMA livestock prices).

How it works:
  1. From the question, find the counties and foods it is about (sidebar county if none is named).
  2. Collect those numbers from the app into a short data sheet.
  3. Send the question and the data sheet to Claude (Haiku), with instructions to answer only from the sheet.
  4. Show the answer, and the exact numbers it used, under it.

The API key is read from Streamlit secrets (ANTHROPIC_API_KEY). It is never in the code or on GitHub.
Without a key (the free mode), answers come from sentence templates in Swahili, Somali and English filled with
SokoRadar's numbers, so it costs nothing. With a key, Claude writes the answer instead.
Limits for the paid mode: 15 questions per visitor session and 300 per day; after that it falls back to free mode.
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

ARID = ["Baringo", "Garissa", "Isiolo", "Mandera", "Marsabit", "Samburu", "Tana River", "Turkana", "Wajir"]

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
    counties = find_counties(question, sorted(set(result["county"]) | set(ARID)), default_county)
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


# ---------------------------------------------------------------- free answers (no paid AI needed)
# Understands the question with keyword rules and answers from sentence templates filled with SokoRadar's numbers.

SO_HINTS = ["qiimaha", "waa", "maxay", "imisa", "sidee", "iyo", "xoolaha", "galley", "digir", "masago", "baradho",
            "ri'", "riyo", "geel", "abaar", "daaq", "ma ", "kor u", "iibi", "suuqa", "bisha"]
SW_HINTS = ["bei", "mwezi", "ujao", "mahindi", "maharagwe", "mtama", "viazi", "mbuzi", "ngombe", "ng'ombe",
            "ngamia", "mifugo", "nini", "je ", "gani", "kwa", "niuze", "nauze", "kupanda", "itapanda", "ukame", "sasa"]
JUMP_WORDS = ["jump", "spike", "alert", "warning", "rise", "go up", "panda", "kupanda", "tahadhari",
              "kor u kac", "digniin", "kici"]
WHOLESALE_WORDS = ["wholesale", "jumla", "jumlo"]

FOOD_NAME = {
    "en": {"Dry Maize": "Dry maize", "Beans Rosecoco": "Beans (rosecoco)", "Sorghum": "Sorghum", "Red Irish Potatoes": "Irish potatoes"},
    "sw": {"Dry Maize": "Mahindi", "Beans Rosecoco": "Maharagwe", "Sorghum": "Mtama", "Red Irish Potatoes": "Viazi"},
    "so": {"Dry Maize": "Galley", "Beans Rosecoco": "Digir", "Sorghum": "Masago", "Red Irish Potatoes": "Baradho"},
}
PRICE_TYPE = {"en": {"Retail": "retail", "Wholesale": "wholesale"},
              "sw": {"Retail": "rejareja", "Wholesale": "jumla"},
              "so": {"Retail": "tafaariiq", "Wholesale": "jumlo"}}
MONTHS = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
          "sw": ["Jan", "Feb", "Machi", "Apr", "Mei", "Juni", "Julai", "Ago", "Sep", "Okt", "Nov", "Des"],
          "so": ["Jan", "Feb", "Maarso", "Abriil", "Maajo", "Juun", "Luulyo", "Agoosto", "Sebt", "Okt", "Nof", "Dis"]}
T = {
    "en": {
        "now": "{food} in {county} ({ptype}): KES {now} per kg now ({m0}).",
        "fc": " SokoRadar expects about KES {f} in {m1}, likely between {lo} and {hi}.",
        "jump": " Warning: it may jump 15% or more.",
        "src_food": "Source: SokoRadar forecast from KAMIS market prices.",
        "jumps": "In {county}, SokoRadar warns that these may jump 15% or more next month: {list}.",
        "no_jumps": "No food in {county} has a jump warning for next month.",
        "signal": "{county} ({m}): {signal}. {why} The pasture index is {v}/100 (drought is below 35).",
        "goat": " NDMA prices ({m}): goat KES {goat}{more}.",
        "decide": " The final decision is yours.",
        "src_lv": "Source: NDMA drought bulletins and satellite pasture data.",
        "not_arid": "SokoRadar has drought and livestock data for the arid counties only: {list}.",
        "none": "SokoRadar has no numbers for that yet. Ask about maize, beans, sorghum or potato prices in any county, "
                "or goats and drought in the arid counties.",
    },
    "sw": {
        "now": "{food} {county} ({ptype}): KES {now} kwa kilo sasa ({m0}).",
        "fc": " SokoRadar inatarajia karibu KES {f} mwezi {m1}, kati ya {lo} na {hi}.",
        "jump": " Tahadhari: bei inaweza kupanda kwa asilimia 15 au zaidi.",
        "src_food": "Chanzo: utabiri wa SokoRadar, bei za soko za KAMIS.",
        "jumps": "Katika {county}, SokoRadar inaonya kwamba bei hizi zinaweza kupanda kwa asilimia 15 au zaidi mwezi ujao: {list}.",
        "no_jumps": "Hakuna chakula {county} chenye tahadhari ya kupanda bei mwezi ujao.",
        "signal": "{county} ({m}): {signal}. {why} Kipimo cha malisho ni {v}/100 (ukame ni chini ya 35).",
        "goat": " Bei za NDMA ({m}): mbuzi KES {goat}{more}.",
        "decide": " Uamuzi ni wako.",
        "src_lv": "Chanzo: taarifa za ukame za NDMA na data ya satelaiti.",
        "not_arid": "SokoRadar ina data ya ukame na mifugo kwa kaunti kame pekee: {list}.",
        "none": "SokoRadar haina takwimu hizo bado. Uliza kuhusu bei ya mahindi, maharagwe, mtama au viazi katika kaunti yoyote, "
                "au mbuzi na ukame katika kaunti kame.",
    },
    "so": {
        "now": "{food} {county} ({ptype}): KES {now} kiiloodii hadda ({m0}).",
        "fc": " SokoRadar waxay filaysaa qiyaastii KES {f} bisha {m1}, inta u dhaxaysa {lo} iyo {hi}.",
        "jump": " Digniin: qiimuhu wuu kor u kici karaa boqolkiiba 15 ama ka badan.",
        "src_food": "Xigasho: saadaasha SokoRadar, qiimaha suuqa KAMIS.",
        "jumps": "{county}, SokoRadar waxay ka digaysaa in qiimaha kuwan uu kor u kici karo boqolkiiba 15 ama ka badan bisha soo socota: {list}.",
        "no_jumps": "{county} ma jirto cunto digniin qiime kor u kac ah leh bisha soo socota.",
        "signal": "{county} ({m}): {signal}. {why} Cabbirka daaqa waa {v}/100 (abaartu waa ka hooseysa 35).",
        "goat": " Qiimaha NDMA ({m}): ri' KES {goat}{more}.",
        "decide": " Go'aanka adigaa iska leh.",
        "src_lv": "Xigasho: warbixinta abaarta NDMA iyo xogta dayax-gacmeedka.",
        "not_arid": "SokoRadar waxay xog abaar iyo xoolo u haysaa gobollada qallalan oo keliya: {list}.",
        "none": "SokoRadar xogtaas weli ma hayso. Weydii qiimaha galleyda, digirta, masagada ama baradhada gobol kasta, "
                "ama riyaha iyo abaarta gobollada qallalan.",
    },
}
SIGNAL = {"Sell early": {"en": "Sell early", "sw": "Uza mapema", "so": "Iibi goor hore"},
          "Watch closely": {"en": "Watch closely", "sw": "Fuatilia kwa makini", "so": "Si dhow ula soco"},
          "Hold animals": {"en": "Hold animals", "sw": "Shikilia mifugo", "so": "Hay xoolaha"}}
WHY = {"Sell early": {"en": "Pasture is in drought and getting worse, so selling weaker animals now protects income.",
                      "sw": "Malisho yako katika ukame na hali inazidi kuwa mbaya, kwa hivyo kuuza mifugo dhaifu sasa kunalinda mapato.",
                      "so": "Daaqu abaar buu ku jiraa wuuna sii xumaanayaa, sidaas darteed iibinta xoolaha liita hadda waxay ilaalisaa dakhliga."},
       "Watch closely": {"en": "Pasture is under pressure, so plan which animals to sell if it gets worse.",
                         "sw": "Malisho yako hatarini, kwa hivyo panga mifugo utakayouza hali ikizidi kuwa mbaya.",
                         "so": "Daaqu wuu yaraanayaa, ee qorshee xoolaha aad iibin lahayd haddii xaaladdu xumaato."},
       "Hold animals": {"en": "Pasture is normal or better, so there is no need to sell early.",
                        "sw": "Malisho ni mazuri, kwa hivyo hakuna haja ya kuuza mapema.",
                        "so": "Daaqu waa fiican yahay, looma baahna in hore wax loo iibiyo."}}


def detect_lang(question):
    q = " " + question.lower() + " "
    so = sum(h in q for h in SO_HINTS)
    sw = sum(h in q for h in SW_HINTS)
    if so > sw and so > 0:
        return "so"
    if sw > 0:
        return "sw"
    return "en"


def _month(ts, lang):
    ts = pd.Timestamp(ts)
    return f"{MONTHS[lang][ts.month - 1]} {ts.year}"


def _food_answer(result, county, foods, ptype, lang):
    t = T[lang]
    out = []
    for food in foods:
        g = result[(result["county"] == county) & (result["commodity"] == food) & (result["price_type"] == ptype)]
        if g.empty and ptype == "Retail":
            g = result[(result["county"] == county) & (result["commodity"] == food)]
        if g.empty:
            continue
        r = g.sort_values("horizon").iloc[0]
        s = t["now"].format(food=FOOD_NAME[lang][food], county=county, ptype=PRICE_TYPE[lang][r["price_type"]],
                            now=f"{r['origin_price_kes']:,.0f}", m0=_month(r["origin_month"], lang))
        lo, hi = r.get("range_low_kes"), r.get("range_high_kes")
        if pd.notna(lo) and pd.notna(hi):
            s += t["fc"].format(f=f"{r['forecast_price_kes']:,.0f}", m1=_month(r["target_month"], lang),
                                lo=f"{lo:,.0f}", hi=f"{hi:,.0f}")
        if bool(r["alert"]):
            s += t["jump"]
        out.append(s)
    return out


def _jump_answer(result, county, lang):
    t = T[lang]
    g = result[(result["county"] == county) & (result["horizon"] == 1) & result["alert"].astype(bool)]
    foods = [FOOD_NAME[lang].get(f, f) for f in dict.fromkeys(g["commodity"])]
    if not foods:
        return t["no_jumps"].format(county=county)
    return t["jumps"].format(county=county, list=", ".join(foods))


def _livestock_answer(raw, county, lang):
    t = T[lang]
    try:
        import pastoral
        vci = pastoral.load_vci(raw)
    except Exception:
        return None
    arid = sorted(set(vci.loc[vci["asal"] == "Arid", "county"]))
    if county not in arid:
        return t["not_arid"].format(list=", ".join(arid))
    g = vci[vci["county"] == county].sort_values("month")
    now, prev = g["vci3"].iloc[-1], g["vci3"].iloc[-2]
    _, signal, _ = pastoral.herder_signal(now, prev, None, None)
    s = t["signal"].format(county=county, m=_month(g["month"].iloc[-1], lang), signal=SIGNAL[signal][lang],
                           why=WHY[signal][lang], v=f"{now:.0f}")
    lv_path = Path(raw) / "ndma_livestock.csv"
    if lv_path.exists():
        lv = pd.read_csv(lv_path)
        x = lv[(lv["county"] == county) & lv["goat_kes"].notna()].sort_values("month")
        if not x.empty:
            last = x.iloc[-1]
            more = ""
            if pd.notna(last.get("cattle_kes")):
                more += {"en": ", cattle KES ", "sw": ", ng'ombe KES ", "so": ", lo' KES "}[lang] + f"{last['cattle_kes']:,.0f}"
            if pd.notna(last.get("camel_kes")):
                more += {"en": ", camel KES ", "sw": ", ngamia KES ", "so": ", geel KES "}[lang] + f"{last['camel_kes']:,.0f}"
            s += t["goat"].format(m=_month(last["month"] + "-01", lang), goat=f"{last['goat_kes']:,.0f}", more=more)
    return s + t["decide"]


def free_answer(question, result, raw, default_county):
    """Answer from templates, in the question's language. Returns the answer text."""
    lang = detect_lang(question)
    t = T[lang]
    q = question.lower()
    county = find_counties(question, sorted(set(result["county"]) | set(ARID)), default_county)[0]
    foods = find_foods(question)
    ptype = "Wholesale" if any(w in q for w in WHOLESALE_WORDS) else "Retail"

    if wants_livestock(question) and not foods:
        s = _livestock_answer(raw, county, lang)
        return (s + "\n\n" + t["src_lv"]) if s else t["none"]
    if any(w in q for w in JUMP_WORDS) and not foods:
        return _jump_answer(result, county, lang) + "\n\n" + t["src_food"]
    lines = _food_answer(result, county, foods or list(FOOD_WORDS), ptype, lang)
    if not lines:
        return t["none"]
    return "\n\n".join(lines) + "\n\n" + t["src_food"]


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
        return
    question = question[:300]

    sheet = build_sheet(question, result, raw, county)
    counter = _daily_counter()
    today = dt.date.today().isoformat()
    if counter["day"] != today:
        counter["day"], counter["n"] = today, 0

    if not key or st.session_state.ask_count >= PER_SESSION or counter["n"] >= PER_DAY:
        answer = free_answer(question, result, raw, county)      # free: templates filled with SokoRadar's numbers
    else:
        with st.spinner("Thinking..."):
            try:
                answer = ask_claude(key, question, sheet)
                st.session_state.ask_count += 1
                counter["n"] += 1
            except Exception:
                answer = free_answer(question, result, raw, county)
    st.session_state.ask_history.append({"q": question, "a": answer, "sheet": sheet})
    st.rerun()
