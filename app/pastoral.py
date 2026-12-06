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
from plotly.subplots import make_subplots
import streamlit as st

# NDMA drought phases on the 3-month VCI
PHASES = [("Extreme drought", 0, 10, "#d62839"), ("Severe drought", 10, 21, "#f4845f"),
          ("Moderate drought", 21, 35, "#ffc266"), ("Normal", 35, 50, "#8aa58f"), ("Above normal", 50, 101, "#7ee2a8")]
HEAT_SCALE = [[0, "#6b0010"], [0.10, "#d62839"], [0.21, "#f4845f"], [0.35, "#ffc266"],
              [0.50, "#c9d98b"], [0.75, "#6fcf8e"], [1, "#2e9e5b"]]
PAST_DROUGHTS = [("2011 drought", "2011-06", "2011-10"), ("2016-17 drought", "2016-10", "2017-03"),
                 ("2021-22 drought", "2021-09", "2022-10")]


HEAT_ANOM_SCALE = [[0, "#2c7fb8"], [0.33, "#a6d5e8"], [0.5, "#f2efe2"], [0.66, "#ffc266"], [0.83, "#f4845f"], [1, "#6b0010"]]


def heat_label(a):
    if a >= 2:
        return "Heat wave"
    if a >= 1:
        return "Hotter than normal"
    if a > -1:
        return "Normal"
    return "Cooler than normal"


@st.cache_data(show_spinner=False)
def load_heat(raw):
    """Monthly daytime highs from KMD stations, and how far each month is above that county's normal for the month."""
    f = Path(raw) / "county_temperature_stations.csv"
    if not f.exists():
        return pd.DataFrame()
    t = pd.read_csv(f)
    t["month"] = pd.to_datetime(t["month"] + "-01")
    t["cm"] = t["month"].dt.month
    base = t[t["month"].dt.year <= 2024].groupby(["county", "cm"])["tmax_c"].agg(normal="mean", years="count")
    t = t.join(base, on=["county", "cm"])
    t = t[t["years"] >= 5]
    t["anom"] = (t["tmax_c"] - t["normal"]).round(1)
    k = pd.read_csv(Path(raw) / "counties.csv")[["county", "pcode"]]
    return t.merge(k, on="county")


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

    # map of all 47 counties: drought (satellite pasture) or heat (KMD station temperatures), can play month by month
    geo = load_shapes(str(raw))
    heat = load_heat(str(raw))
    layer = st.radio("Show", ["Drought (pasture)", "Heat (temperature)"] if len(heat) else ["Drought (pasture)"],
                     horizontal=True, key="drought_map_layer")
    is_heat = layer.startswith("Heat")
    src = heat if is_heat else c
    view = st.radio("Map", ["Latest month", "Play the last 2 years", "Play the 2021-22 drought"],
                    horizontal=True, key="drought_map_view")
    all_months = sorted(pd.Timestamp(m) for m in src["month"].unique())
    if view == "Latest month":
        months = all_months[-1:]
    elif view == "Play the last 2 years":
        months = all_months[-24:]
    else:
        months = [m for m in all_months if pd.Timestamp("2021-06-01") <= m <= pd.Timestamp("2023-03-01")]

    grey = go.Choropleth(geojson=geo, featureidkey="properties.pcode", locations=c.drop_duplicates("county")["pcode"],
                         z=[0] * c["county"].nunique(), colorscale=[[0, "#3a4a42"], [1, "#3a4a42"]], showscale=False,
                         marker_line_color="#0f1f17", marker_line_width=0.8, hoverinfo="skip")

    def map_layer(m):
        d = src[src["month"] == m]
        if is_heat:
            hover = [f"<b>{cty}</b><br>{m:%b %Y}<br>Daytime high {t:.1f}°C, {a:+.1f}°C vs normal: {heat_label(a)}"
                     f"<br>Days at 35°C or more: {h:.0f}<br>Station: {stn}"
                     for cty, t, a, h, stn in zip(d["county"], d["tmax_c"], d["anom"], d["hot_days_35c"], d["station"])]
            return go.Choropleth(geojson=geo, featureidkey="properties.pcode", locations=d["pcode"], z=d["anom"],
                                 colorscale=HEAT_ANOM_SCALE, zmin=-3, zmax=3, marker_line_color="#0f1f17",
                                 marker_line_width=0.8, customdata=hover, hovertemplate="%{customdata}<extra></extra>",
                                 colorbar=dict(title=dict(text="Daytime high<br>vs normal", font=dict(color="#e6dfc8")),
                                               tickvals=[-2, 0, 1.5, 2.6],
                                               ticktext=["Cooler", "Normal", "Hotter", "Heat wave"],
                                               tickfont=dict(color="#e6dfc8"), len=0.8, thickness=14))
        hover = [f"<b>{cty}</b><br>{m:%b %Y}<br>VCI {v:.0f}: {phase_of(v)[0]}" for cty, v in zip(d["county"], d["vci3"])]
        return go.Choropleth(geojson=geo, featureidkey="properties.pcode", locations=d["pcode"], z=d["vci3"],
                             colorscale=HEAT_SCALE, zmin=0, zmax=100, marker_line_color="#0f1f17", marker_line_width=0.8,
                             customdata=hover, hovertemplate="%{customdata}<extra></extra>",
                             colorbar=dict(title=dict(text="Pasture<br>(VCI)", font=dict(color="#e6dfc8")),
                                           tickvals=[5, 16, 28, 42, 75],
                                           ticktext=["Extreme drought", "Severe drought", "Moderate drought", "Normal",
                                                     "Above normal"],
                                           tickfont=dict(color="#e6dfc8"), len=0.8, thickness=14))

    fig = go.Figure([grey, map_layer(months[0])])
    if len(months) > 1:
        fig.frames = [go.Frame(data=[grey, map_layer(m)], name=f"{m:%b %Y}") for m in months]
        step = dict(frame=dict(duration=600, redraw=True), transition=dict(duration=0), mode="immediate")
        fig.update_layout(
            updatemenus=[dict(type="buttons", x=0.02, y=0, xanchor="left", yanchor="top", showactive=False,
                              bgcolor="#e8b54a", font=dict(color="#0f1f17"),
                              buttons=[dict(label="▶ Play", method="animate", args=[None, dict(step, fromcurrent=True)]),
                                       dict(label="❚❚ Pause", method="animate",
                                            args=[[None], dict(frame=dict(duration=0, redraw=False), mode="immediate")])])],
            sliders=[dict(active=0, x=0.2, len=0.78, y=0, yanchor="top", font=dict(color="#e6dfc8"),
                          currentvalue=dict(prefix="Month: ", font=dict(color="#f5f1e4")),
                          steps=[dict(label=f"{m:%b %y}", method="animate",
                                      args=[[f"{m:%b %Y}"], dict(step)]) for m in months])])
    fig.update_geos(visible=False, projection_type="mercator", lonaxis_range=[33.6, 42.2], lataxis_range=[-4.9, 5.2])
    fig.update_layout(height=560 if len(months) == 1 else 640, margin=dict(l=0, r=0, t=10, b=0 if len(months) == 1 else 90),
                      paper_bgcolor="rgba(0,0,0,0)", geo=dict(bgcolor="rgba(0,0,0,0)"))
    if is_heat:
        st.caption(f"Daytime highs from Kenya Meteorological Department stations (shared through NOAA), with ERA5 estimates "
                   f"from Open-Meteo for recent months and counties without a station, compared "
                   f"with each county's normal for that month (2005 to 2024). Red means hotter than normal; 2°C or more "
                   f"above normal is marked a heat wave. "
                   f"Latest month with readings: {all_months[-1]:%B %Y}.")
    else:
        st.caption("Satellite pasture index for every county. Dark red means the driest it has been for that month "
                   "since 2005. Press Play to watch drought spread and ease month by month.")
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

    livestock_section(raw, c)

    with st.expander("How it works"):
        st.markdown(
            "- **Data:** satellite vegetation (NDVI) for every county and month from WFP (MODIS), 2005 to today.\n"
            "- **VCI:** this month's vegetation compared with the lowest and highest values for the same calendar "
            "month from 2005 to 2024, on a 0 to 100 scale, averaged over 3 months.\n"
            "- **Phases (NDMA):** below 10 extreme drought, 10 to 20 severe, 21 to 34 moderate, 35 to 49 normal, "
            "50 or more above normal.\n"
            "- **Why it matters:** when pasture fails, herders sell animals cheaply and food prices rise. "
            "Next: livestock prices and SMS alerts in Somali and Swahili.")


def herder_signal(vci_now, vci_prev, tot_now, tot_prev):
    """Plain advice from the latest NDMA figures: drought deepening -> sell weaker animals early."""
    falling = vci_prev is not None and vci_now < vci_prev - 2
    tot_down = tot_prev is not None and tot_now is not None and tot_now < tot_prev
    if vci_now < 35 and falling:
        return ("#f4845f", "Sell early",
                "Pasture is in drought and getting worse. Selling weaker animals now, before body condition and "
                "prices fall further, protects household income.")
    if vci_now < 35 or (tot_down and vci_now < 50):
        return ("#ffc266", "Watch closely",
                "Conditions are under pressure. Watch pasture and goat prices; plan which animals to sell if it worsens.")
    return ("#7ee2a8", "Hold animals",
            "Pasture is normal or better and prices are steady. No need to sell early.")


def livestock_section(raw, c):
    path = Path(raw) / "ndma_livestock.csv"
    if not path.exists():
        return
    lv = pd.read_csv(path)
    lv["month"] = pd.to_datetime(lv["month"])
    # terms of trade worked out the same way for every county (NDMA's definition: goat price / maize price per kg),
    # so the figure always agrees with the prices shown; NDMA's own figure is kept as "reported" where we can't
    lv["tot_reported"] = lv["tot_kg_maize_per_goat"]
    lv["tot_kg_maize_per_goat"] = (lv["goat_kes"] / lv["maize_kes_kg"]).round(1).fillna(lv["tot_reported"])
    st.markdown('<div style="font-size: 1.2rem; font-weight: 800; color: #f5f1e4; margin-top: 10px;">'
                'Livestock markets</div><div style="color: #e6dfc8; margin-bottom: 8px;">Goat, cattle and camel prices '
                'and the terms of trade (kg of maize one goat buys), from the NDMA county drought bulletins.</div>',
                unsafe_allow_html=True)
    county = st.selectbox("County", sorted(lv["county"].unique()), key="livestock_county",
                          index=sorted(lv["county"].unique()).index("Turkana") if "Turkana" in set(lv["county"]) else 0)
    d = lv[lv["county"] == county].sort_values("month")

    def last_two(col):
        x = d.dropna(subset=[col])
        if x.empty:
            return None, None, None
        prev = x[col].iloc[-2] if len(x) > 1 else None
        return x[col].iloc[-1], prev, x["month"].iloc[-1]

    goat, goat_p, goat_m = last_two("goat_kes")
    tot, tot_p, tot_m = last_two("tot_kg_maize_per_goat")
    vci, vci_p, vci_m = last_two("ndma_vci3m")
    milk, _, milk_m = last_two("milk_litres_hh_day")

    def tile(label, value, sub, colour, change=None):
        ch = ""
        if change is not None:
            arrow, tone = ("▲", "#7ee2a8") if change > 0 else (("▼", "#ffc266") if change < 0 else ("●", "#e6dfc8"))
            ch = f'<div class="d">Since last month: <span style="color:{tone}">{arrow} {abs(change):.0f}%</span></div>'
        return (f'<div class="sr-card" style="border-top-color: {colour}; min-height: 0;">'
                f'<div class="m" style="white-space: normal;">{label}</div><div class="p" style="color: {colour};">'
                f'{value} <small>{sub}</small></div>{ch}</div>')

    pct = lambda a, b: (a / b - 1) * 100 if a is not None and b else None
    tiles = []
    if goat is not None:
        tiles.append(tile("Goat price", f"KES {goat:,.0f}", f"{goat_m:%b %Y}", "#e8b54a", pct(goat, goat_p)))
    if tot is not None:
        tiles.append(tile("Terms of trade", f"{tot:.0f} kg", "maize per goat", "#7ee2a8", pct(tot, tot_p)))
    if vci is not None:
        name, colour = phase_of(vci)
        tiles.append(tile("NDMA pasture (VCI)", f"{vci:.0f}", name.lower(), colour))
    if milk is not None:
        tiles.append(tile("Milk per household", f"{milk:.1f} L", "a day", "#8be9ff"))
    st.markdown('<div class="sr-row" style="flex-wrap: wrap;">' + "".join(tiles) + '</div>', unsafe_allow_html=True)

    if vci is not None:
        colour, head, text = herder_signal(vci, vci_p, tot, tot_p)
        st.markdown(f'<div style="border-left: 6px solid {colour}; background: rgba(18,40,28,0.85); border-radius: 10px; '
                    f'padding: 12px 16px; margin: 6px 0 10px;"><div style="font-weight: 800; color: {colour}; '
                    f'font-size: 1.1rem;">Herder signal: {head}</div><div style="color: #f5f1e4;">{text}</div></div>',
                    unsafe_allow_html=True)

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if d["ndma_vci3m"].notna().any():
        v = d.dropna(subset=["ndma_vci3m"])
        fig.add_trace(go.Bar(x=v["month"], y=v["ndma_vci3m"], name="Pasture (VCI)",
                             marker_color=[phase_of(x)[1] for x in v["ndma_vci3m"]], opacity=0.45,
                             hovertemplate="%{x|%b %Y}: VCI %{y:.0f}<extra></extra>"), secondary_y=True)
    g = d.dropna(subset=["goat_kes"])
    fig.add_trace(go.Scatter(x=g["month"], y=g["goat_kes"], name="Goat price (KES)", mode="lines+markers",
                             line=dict(color="#e8b54a", width=3),
                             hovertemplate="%{x|%b %Y}: KES %{y:,.0f}<extra></extra>"), secondary_y=False)
    fig.update_layout(height=340, margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(color="#e6dfc8"),
                      legend=dict(orientation="h", y=1.12), xaxis=dict(gridcolor="#2f4a3a"))
    if len(d) and d["month"].max() - d["month"].min() > pd.Timedelta(days=3 * 365):   # open on the last 3 years
        fig.update_xaxes(range=[d["month"].max() - pd.DateOffset(years=3), d["month"].max() + pd.DateOffset(days=15)])
    fig.update_yaxes(title_text="Goat price (KES)", gridcolor="#2f4a3a", secondary_y=False)
    fig.update_yaxes(title_text="VCI", range=[0, 100], tickvals=[0, 20, 40, 60, 80, 100], showgrid=False, secondary_y=True)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

    backtest(lv, c)
    backtest_history(Path(raw) / "ndma_tot_history.csv", c)

    with st.expander("All livestock figures for this county"):
        show = d.sort_values("month", ascending=False).assign(month=lambda x: x["month"].dt.strftime("%b %Y")).drop(columns=["county", "source"]).rename(columns={
            "month": "Month", "cattle_kes": "Cattle (KES)", "goat_kes": "Goat (KES)", "camel_kes": "Camel (KES)",
            "maize_kes_kg": "Maize (KES/kg)", "tot_kg_maize_per_goat": "Terms of trade (kg)", "tot_reported": "ToT as reported by NDMA",
            "milk_litres_hh_day": "Milk (L/day)", "ndma_vci3m": "NDMA VCI"})
        show = show.set_index("Month")
        show = show.apply(lambda col: col.map(lambda v: "" if pd.isna(v) else f"{v:,.1f}".removesuffix(".0")))
        st.dataframe(show, use_container_width=True)
        st.caption("Source: NDMA county drought early warning bulletins, 2025 and 2026, checked by hand; other counties and "
                   "months are NDMA's market prices from the FEWS NET Data Warehouse, added every week. Empty cells "
                   "were not reported. Terms of trade = goat price / maize price per kg (NDMA's definition), worked out "
                   "the same way for every county; NDMA's published figure is shown alongside. They match within "
                   "about 1% except Wajir from July 2025 to May 2026, where the bulletin's figure is 11 to 39% "
                   "higher than its own prices give. Our satellite VCI and NDMA's agree closely (correlation 0.86).")


def backtest(lv, c):
    """For each county: the first month the satellite VCI gave 'Sell early', the goat price then,
    and the lowest goat price in the 6 months after. Shows whether selling early paid."""
    rows = []
    lv = lv[lv["month"] >= "2025-05-01"]          # this test is about the 2025-26 drought only
    for county in sorted(lv["county"].unique()):
        v = c[(c["county"] == county) & (c["month"] >= lv["month"].min())].set_index("month")["vci3"]
        g = lv[lv["county"] == county].set_index("month")["goat_kes"].dropna()
        fired = [m for i, m in enumerate(v.index[1:], 1) if v.iloc[i] < 35 and v.iloc[i] < v.iloc[i - 1] - 2]
        if not fired:
            continue
        first = fired[0]
        at = g[(g.index >= first)].head(2)
        after = g[(g.index > first) & (g.index <= first + pd.DateOffset(months=6))]
        if at.empty or after.empty or g.index.max() < first + pd.DateOffset(months=3):
            rows.append([county, f"{first:%b %Y}", "", "", "", "Drought still under way"])
            continue
        p0, low = at.iloc[0], after.min()
        rows.append([county, f"{first:%b %Y}", f"KES {p0:,.0f}", f"KES {low:,.0f} ({after.idxmin():%b %Y})",
                     f"{(p0 / low - 1) * 100:+.0f}%", "Selling early paid" if p0 > low else "No gain"])
    if not rows:
        return
    t = pd.DataFrame(rows, columns=["County", "First 'Sell early'", "Goat price then", "Lowest price after",
                                    "Gain from selling early", "Result"]).set_index("County")
    with st.expander("Did the herder signal work? Tested on the 2025-26 drought"):
        st.dataframe(t, use_container_width=True)
        st.caption("Signal from the satellite VCI (below 35 and falling). Goat prices from NDMA bulletins. "
                   "Selling when the signal first fired, instead of waiting, avoided the price crash at the "
                   "height of the drought.")


def backtest_history(path, c):
    """Longer test (2020 onwards): every time the satellite VCI fired 'Sell early', did NDMA's terms of trade
    (kg of maize a goat buys) fall by 5% or more in the next 6 months? True warning if yes, false alarm if no."""
    if not path.exists():
        return
    h = pd.read_csv(path)
    h["month"] = pd.to_datetime(h["month"])
    rows, charts = [], {}
    for county in sorted(h["county"].unique()):
        t = h[h["county"] == county].set_index("month")["tot_reported"].dropna()
        v = c[(c["county"] == county) & (c["month"] >= t.index.min())].set_index("month")["vci3"]
        fired = [m for i, m in enumerate(v.index[1:], 1) if v.iloc[i] < 35 and v.iloc[i] < v.iloc[i - 1] - 2]
        charts[county] = (t, fired)
        episodes, last = [], None
        for m in fired:                      # a new warning only after 4 quiet months
            if last is None or (m.to_period("M") - last.to_period("M")).n >= 4:
                episodes.append(m)
            last = m
        for e in episodes:
            at = t[(t.index >= e) & (t.index <= e + pd.DateOffset(months=1))].head(1)
            after = t[(t.index > e) & (t.index <= e + pd.DateOffset(months=6))]
            if at.empty or len(after) < 2:
                continue
            t0, low = at.iloc[0], after.min()
            rows.append([county, f"{e:%b %Y}", f"{t0:.0f} kg", f"{low:.0f} kg ({after.idxmin():%b %Y})",
                         "True warning" if low < t0 * 0.95 else "False alarm"])
    if not rows:
        return
    t = pd.DataFrame(rows, columns=["County", "Warning", "Terms of trade then", "Lowest in next 6 months", "Result"])
    n_true = (t["Result"] == "True warning").sum()
    with st.expander(f"Longer test since 2020: {n_true} of {len(t)} warnings were followed by a fall in terms of trade"):
        pick = st.selectbox("County", sorted(charts), key="hist_county")
        tot, fired = charts[pick]
        fig = go.Figure(go.Scatter(x=tot.index, y=tot.values, mode="lines+markers", line=dict(color="#7ee2a8", width=2.4),
                                   name="Terms of trade", hovertemplate="%{x|%b %Y}: %{y:.0f} kg<extra></extra>"))
        for m in fired:
            fig.add_vrect(x0=m - pd.DateOffset(days=15), x1=m + pd.DateOffset(days=15), fillcolor="#f4845f",
                          opacity=0.35, line_width=0)
        fig.update_layout(height=300, margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor="rgba(0,0,0,0)",
                          plot_bgcolor="rgba(0,0,0,0)", font=dict(color="#e6dfc8"), showlegend=False,
                          yaxis=dict(title="kg of maize per goat", gridcolor="#2f4a3a"), xaxis=dict(gridcolor="#2f4a3a"))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        st.caption("Green line: NDMA terms of trade. Orange bands: months the satellite signal said 'Sell early'.")
        st.dataframe(t.set_index("County"), use_container_width=True)
        st.caption("Covers the 2021-22 drought (the worst in 40 years), the wet El Niño year 2023 and the 2025-26 "
                   "drought. A true warning means the goat's buying power fell by 5% or more within 6 months. "
                   "Some falls were not warned early, for example Garissa in late 2025, where the warning came "
                   "only in December.")
