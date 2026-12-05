"""Where to sell for more: the farmer's side of Where to buy.

Compares the recorded price in nearby counties with the seller's own county after paying to move the load there
(road distance, county fuel prices and government vehicle hire rates, the same costs as Where to buy). A county is
suggested only if it pays at least 5% more after transport.
"""
import pandas as pd
import streamlit as st

MIN_GAIN = 0.05


def best_market(county, local, near, qty, vehicle, inputs, tp):
    """near: county_b and price. Returns (all options with sell_net per kg, best row or None)."""
    options, _ = tp.advise(county, local, near[["county_b", "price"]], qty, vehicle, inputs)
    if options.empty:
        return options, None
    options = options.assign(sell_net=options["price"] - options["transport"] - local)
    options = options.sort_values("sell_net", ascending=False).reset_index(drop=True)
    best = options.iloc[0]
    return options, (best if best["sell_net"] >= MIN_GAIN * local else None)


def _box(tone, icon, head, body, stat=""):
    return (f'<div style="display: flex; align-items: flex-start; gap: 14px; background: {tone}1a; '
            f'border: 1px solid {tone}; border-left: 6px solid {tone}; border-radius: 14px; padding: 16px 18px; '
            f'margin: 28px 0 16px;"><div style="flex: none; width: 34px; height: 34px; border-radius: 50%; '
            f'background: {tone}; color: #0f1f17; display: flex; align-items: center; justify-content: center; '
            f'font-size: 1.1rem; font-weight: 800;">{icon}</div><div style="flex: 1;"><div style="color: {tone}; '
            f'font-weight: 800; font-size: 1.15rem; line-height: 34px;">{head}</div>'
            f'<div style="color: #f5f1e4; font-size: 0.95rem;">{body}</div>{stat}</div></div>')


def panel(county, crop, price_type, prices, latest, u, inputs, tp, first, crops):
    st.markdown('<div style="font-size: 1.25rem; font-weight: 800; color: #f2f4f8; margin-bottom: 8px;">'
                '<span style="display: inline-block; width: 12px; height: 12px; border-radius: 50%; '
                'background: #ffc266; box-shadow: 0 0 0 4px rgba(255,194,102,0.22); margin-right: 12px; '
                'vertical-align: middle;"></span>Where to sell for more</div>', unsafe_allow_html=True)
    if crop not in crops:
        st.info("Available for maize, sorghum, Rosecoco beans and red potatoes.")
        return
    pairs = inputs[3]
    nearby = pairs[pairs["county_a"] == county][["county_b", "road_km"]]
    rec = prices[(prices["month"] == latest) & prices["observed"] & (prices["commodity"] == crop)
                 & (prices["price_type"] == price_type)]
    near = (nearby.merge(rec[["county", "price_kes"]], left_on="county_b", right_on="county")
            .drop(columns="county").rename(columns={"price_kes": "price"}).sort_values("price", ascending=False))
    local = float(first["origin_price_kes"]) if first["origin_price_is_real"] else None

    st.markdown(f'<div style="font-size: 1.05rem; color: #f2f4f8; margin-bottom: 4px;">Does a nearby county pay more '
                f'than {county} for your {crop.lower()}, <span style="color: #ffc266; font-weight: 700;">even after '
                f'paying to take it there?</span></div>', unsafe_allow_html=True)
    left, right = st.columns([1, 1.5], gap="medium")
    vehicle = left.selectbox("How will you carry it?", list(inputs[0].index), index=2, key="sell_vehicle",
                             help="Hire rate and fuel use differ by vehicle (government hire rates, county pump prices).")
    cap = int(inputs[0].loc[vehicle, "capacity_kg"])
    qty = left.number_input(f"How much will you sell? ({u})", min_value=50, max_value=3 * cap, value=cap, step=50,
                            key=f"sell_qty_{vehicle}", help="A bigger load shares the trip cost, so each kg costs less.")
    if local is None and not near.empty:
        mine = left.number_input(f"Price you get in {county} (KES per {u})", min_value=0.0, value=0.0, step=1.0,
                                 format="%.0f", key=f"sell_own_{county}_{crop}_{price_type}",
                                 help="No price was recorded in your county this month. Type the price you are offered.")
        local = float(mine) if mine > 0 else None

    month = f"{latest:%B %Y}"
    if near.empty:
        html = _box("#d9cfa8", "i", "Can't compare yet",
                    f"No market near {county} reported a {price_type.lower()} price in {month}.")
    elif local is None:
        html = _box("#d9cfa8", "i", "Can't compare yet",
                    f"Nearby markets reported prices, but {county}'s own price was not recorded in {month}. "
                    "Type the price you are offered on the left.")
    else:
        options, best = best_market(county, local, near, qty, vehicle, inputs, tp)
        if best is not None:
            html = _box("#ffc266", "↗", f"Sell in {best['county_b']}",
                        f"KES {best['price']:,.0f} per {u} there, KES {local:,.0f} in {county}. Transport about "
                        f"KES {best['transport']:,.1f} per {u}.",
                        f'<div style="margin-top: 10px;"><span style="font-size: 0.75rem; color: #c9c1a3; '
                        f'letter-spacing: 0.05em;">YOU EARN ABOUT </span><span style="font-size: 1.5rem; '
                        f'font-weight: 800; color: #ffc266;">KES {best["sell_net"] * qty:,.0f} MORE</span></div>')
        elif options["price"].max() <= local:
            html = _box("#8be9ff", "⌂", f"Sell in {county}",
                        f"{county} already pays the most nearby: KES {local:,.0f} per {u}.")
        else:
            top = options.iloc[0]
            html = _box("#8be9ff", "⌂", f"Sell in {county}",
                        f"{top['county_b']} pays KES {top['price']:,.0f} per {u}, but after transport "
                        f"(KES {top['transport']:,.1f} per {u}) it is not at least 5% more than KES {local:,.0f} here.")
    right.markdown(html, unsafe_allow_html=True)
    st.caption("Uses prices recorded in markets this month and the same transport costs as Where to buy. "
               "Check the buyer's price before you travel.")
