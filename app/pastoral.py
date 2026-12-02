"""SokoRadar Pastoral: drought watch for Kenya's arid counties.

Uses the vegetation data already in raw_data (WFP MODIS NDVI per county and month) and the method the
National Drought Management Authority (NDMA) uses: the 3-month Vegetation Condition Index (VCI).
VCI compares this month's vegetation with the driest and greenest the same calendar month has been
(2005 to 2024): 0 = the worst on record, 100 = the best.
"""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# NDMA drought phases on the 3-month VCI
PHASES = [("Extreme drought", 0, 10, "#d62839"), ("Severe drought", 10, 21, "#f4845f"),
          ("Moderate drought", 21, 35, "#ffc266"), ("Normal", 35, 50, "#8aa58f"), ("Above normal", 50, 101, "#7ee2a8")]
PAST_DROUGHTS = [("2011 drought", "2011-06", "2011-10"), ("2016-17 drought", "2016-10", "2017-03"),
                 ("2021-22 drought", "2021-09", "2022-10")]


def phase_of(v):
    for name, lo, hi, colour in PHASES:
        if lo <= v < hi:
            return name, colour
    return "No data", "#555555"


@st.cache_data(show_spinner=False)
def load_vci(raw):
    raw = Path(raw)
    c = pd.read_csv(raw / "county_climate_chirps_ndvi.csv")
    k = pd.read_csv(raw / "counties.csv")[["county", "pcode", "asal"]]
    c["month"] = pd.to_datetime(c["month"])
    c["cm"] = c["month"].dt.month
    base = c[c["month"].dt.year <= 2024].groupby(["county_pcode", "cm"])["ndvi"].agg(lo="min", hi="max")
    c = c.join(base, on=["county_pcode", "cm"])
    c["vci"] = ((c["ndvi"] - c["lo"]) / (c["hi"] - c["lo"]) * 100).clip(0, 100)
    c = c.sort_values(["county_pcode", "month"])
    c["vci3"] = c.groupby("county_pcode")["vci"].transform(lambda s: s.rolling(3).mean())
    c = c.merge(k, left_on="county_pcode", right_on="pcode")
    return c.dropna(subset=["vci3"])


@st.cache_data(show_spinner=False)
def load_shapes(raw):
    return json.loads((Path(raw) / "ken_counties.geojson").read_text(encoding="utf-8"))


def card(county, v, prev, rain, colour, name):
    move = v - prev
    arrow = "▲" if move > 1 else ("▼" if move < -1 else "●")
    tone = "#7ee2a8" if move > 1 else ("#ffc266" if move < -1 else "#e6dfc8")
    rain_txt = f"{rain:.0f}% of normal" if pd.notna(rain) else "not yet in"
    return (f'<div class="sr-card" style="border-top-color: {colour}; min-height: 0;">'
            f'<div class="m">{county}</div>'
            f'<div class="p" style="color: {colour};">{v:.0f} <small>VCI</small></div>'
            f'<div style="font-weight: 700; color: {colour};">{name}</div>'
            f'<div class="d">Since last month: <span style="color:{tone}">{arrow} {abs(move):.0f}</span><br>'
            f'Rain, last 3 months: {rain_txt}</div></div>')


def pastoral_tab(raw):
    c = load_vci(str(raw))
    latest = c["month"].max()
    prev_m = latest - pd.DateOffset(months=1)
    now = c[c["month"] == latest].set_index("county")
    before = c[c["month"] == prev_m].set_index("county")
    arid = now[now["asal"] == "Arid"].sort_values("vci3")

    st.markdown(f'<div style="font-size: 1.5rem; font-weight: 800; color: #f5f1e4;">Drought watch: arid counties</div>'
                f'<div style="color: #e6dfc8; margin-bottom: 10px;">Pasture condition in {latest:%B %Y}, using the '
                f'3-month Vegetation Condition Index (VCI), the measure NDMA uses for drought phases. '
                f'0 is the worst on record for the month, 100 the best.</div>', unsafe_allow_html=True)

    in_drought = (now["vci3"] < 35).sum()
    arid_drought = (arid["vci3"] < 35).sum()
    worst = arid.index[0]
    def kpi(label, value, sub, colour):
        return (f'<div class="sr-card" style="border-top-color: {colour}; min-height: 0;">'
                f'<div class="m" style="white-space: normal;">{label}</div><div class="p" style="color: {colour};">'
                f'{value} <small>{sub}</small></div></div>')
    st.markdown('<div class="sr-row">'
                + kpi("Arid counties in drought", arid_drought, f"of {len(arid)}", "#ffc266")
                + kpi("All counties in drought", in_drought, "of 47", "#f4845f")
                + kpi("Driest arid county", worst, f"VCI {arid.loc[worst, 'vci3']:.0f}",
                      phase_of(arid.loc[worst, "vci3"])[1])
                + '</div>', unsafe_allow_html=True)

    # one card per arid county, driest first
    cards = []
    for county, r in arid.iterrows():
        name, colour = phase_of(r["vci3"])
        prev = before.loc[county, "vci3"] if county in before.index else r["vci3"]
        cards.append(card(county, r["vci3"], prev, r["rain_3m_pct"], colour, name))
    st.markdown('<div class="sr-row" style="flex-wrap: wrap;">' + "".join(cards) + '</div>', unsafe_allow_html=True)

    # map of all 47 counties by drought phase
    geo = load_shapes(str(raw))
    z = now["vci3"].apply(lambda v: [p[0] for p in PHASES].index(phase_of(v)[0]))
    scale = [[min(round(i / 5 + e, 4), 1), p[3]] for i, p in enumerate(PHASES) for e in (0, 0.2)]
    hover = [f"<b>{cty}</b><br>VCI {v:.0f}: {phase_of(v)[0]}" for cty, v in zip(now.index, now["vci3"])]
    fig = go.Figure(go.Choropleth(geojson=geo, featureidkey="properties.pcode", locations=now["pcode"], z=z,
                                  colorscale=scale, zmin=-0.5, zmax=4.5, showscale=False,
                                  marker_line_color="#0f1f17", marker_line_width=0.8,
                                  customdata=hover, hovertemplate="%{customdata}<extra></extra>"))
    fig.update_geos(visible=False, projection_type="mercator", lonaxis_range=[33.6, 42.2], lataxis_range=[-4.9, 5.2])
    fig.update_layout(height=500, margin=dict(l=0, r=0, t=10, b=0), paper_bgcolor="rgba(0,0,0,0)",
                      geo=dict(bgcolor="rgba(0,0,0,0)"))
    st.markdown(" &nbsp; ".join(f'<span style="color:{col}">■</span> {n}' for n, _, _, col in PHASES),
                unsafe_allow_html=True)
    st.plotly_chart(fig, use_container_width=True, config={"scrollZoom": False, "displayModeBar": False})

    # history for one county, with the drought phases as coloured bands
    st.markdown('<div style="font-size: 1.2rem; font-weight: 800; color: #f5f1e4; margin-top: 6px;">'
                'Pasture condition since 2005</div>', unsafe_allow_html=True)
    options = list(arid.index) + sorted(set(now.index) - set(arid.index))
    pick = st.selectbox("County", options, index=0, key="pastoral_county")
    h = c[c["county"] == pick]
    fig2 = go.Figure()
    for name, lo, hi, colour in PHASES:
        fig2.add_hrect(y0=lo, y1=min(hi, 100), fillcolor=colour, opacity=0.13, line_width=0)
    for label, a, b in PAST_DROUGHTS:
        fig2.add_vrect(x0=a, x1=b, fillcolor="#d62839", opacity=0.10, line_width=0,
                       annotation_text=label, annotation_position="top left",
                       annotation_font=dict(size=11, color="#e6dfc8"))
    fig2.add_trace(go.Scatter(x=h["month"], y=h["vci3"], mode="lines", line=dict(color="#e8b54a", width=2.4),
                              hovertemplate="%{x|%b %Y}: VCI %{y:.0f}<extra></extra>"))
    fig2.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), paper_bgcolor="rgba(0,0,0,0)",
                       plot_bgcolor="rgba(0,0,0,0)", font=dict(color="#e6dfc8"), showlegend=False,
                       yaxis=dict(range=[0, 100], title="3-month VCI", gridcolor="#2f4a3a"),
                       xaxis=dict(gridcolor="#2f4a3a"))
    st.plotly_chart(fig2, use_container_width=True, config={"displayModeBar": False})

    # did the index catch the known droughts? lowest VCI in each drought window, arid counties
    rows = []
    for county in arid.index:
        h = c[c["county"] == county].set_index("month")["vci3"]
        rows.append([county] + [f"{h.loc[a:b].min():.0f}  ({phase_of(h.loc[a:b].min())[0]})" for _, a, b in PAST_DROUGHTS])
    caught = pd.DataFrame(rows, columns=["County"] + [lab for lab, _, _ in PAST_DROUGHTS]).set_index("County")
    with st.expander("Did it catch past droughts? Lowest VCI in each known drought"):
        st.dataframe(caught, use_container_width=True)
        st.caption("Each of these droughts was declared a national disaster. A VCI below 35 means drought; "
                   "below 21, severe drought.")

    with st.expander("How it works"):
        st.markdown(
            "- **Data:** satellite vegetation (NDVI) for every county and month from WFP (MODIS), 2005 to today.\n"
            "- **VCI:** this month's vegetation compared with the lowest and highest values for the same calendar "
            "month from 2005 to 2024, on a 0 to 100 scale, averaged over 3 months.\n"
            "- **Phases (NDMA):** below 10 extreme drought, 10 to 20 severe, 21 to 34 moderate, 35 to 49 normal, "
            "50 or more above normal.\n"
            "- **Why it matters:** when pasture fails, herders sell animals cheaply and food prices rise. "
            "Next: livestock prices and SMS alerts in Somali and Swahili.")
