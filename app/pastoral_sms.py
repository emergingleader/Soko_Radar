"""SokoRadar Pastoral SMS: the monthly herder signal, sent by SMS in Somali, Swahili or English.

What it does:
  1. Works out the herder signal (Sell early / Watch closely / Hold animals) for each arid county from the
     satellite pasture index (3-month VCI), the same signal tested on the Drought watch page.
  2. Adds the latest NDMA goat price where the county has one.
  3. Writes one short SMS per subscriber, in the subscriber's language.
  4. Sends them through Africa's Talking: sandbox (the online simulator) by default, real phones with --live.

Privacy and consent:
  - Subscribers and the send log live OUTSIDE the repo, in sokoradar_private (never pushed to GitHub).
  - Only subscribers with a consent date and active = yes get a message.
  - The API keys are read from ~/at_key.txt (sandbox) and ~/at_key_live.txt (live). They are never printed.

Run from the repo folder:
    python app/pastoral_sms.py                  # preview only, sends nothing
    python app/pastoral_sms.py --send           # send to the Africa's Talking sandbox simulator
    python app/pastoral_sms.py --send --live    # send to real phones (asks you to type YES first)
"""
import argparse
import csv
import logging
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

logging.disable(logging.WARNING)                  # quiet Streamlit's "no ScriptRunContext" notes
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pastoral                                    # noqa: E402  (same signal as the app)

RAW = HERE / "raw_data"
PRIVATE = Path.home() / "OneDrive" / "Desktop" / "Data-science" / "sokoradar_private"
HOME = Path.home()
API = {"sandbox": "https://api.sandbox.africastalking.com/version1/messaging",
       "live": "https://api.africastalking.com/version1/messaging"}

STOP_NUMBER = "0701558988"                     # herders text STOP here; set them to active = no
SIGNAL_KEY = {"Sell early": "sell", "Watch closely": "watch", "Hold animals": "hold"}
MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "sw": ["Jan", "Feb", "Machi", "Apr", "Mei", "Juni", "Julai", "Ago", "Sep", "Okt", "Nov", "Des"],
    "so": ["Jan", "Feb", "Mar", "Abr", "Maj", "Jun", "Luu", "Ago", "Seb", "Okt", "Nof", "Dis"],
}
# {c} county, {m} month, {v} pasture score out of 100, {g} goat price text (may be empty)
TEXT = {
    "en": {"sell": "Drought getting worse, pasture {v}/100. Sell weaker animals now before prices fall.",
           "watch": "Pasture under pressure, {v}/100. Watch pasture and goat prices; plan which animals to sell.",
           "hold": "Pasture good, {v}/100. No need to sell early.",
           "goat": " Goat KES {p}.", "stop": " Stop: SMS STOP {n}"},
    "sw": {"sell": "Ukame unazidi, malisho {v}/100. Uza mifugo dhaifu sasa kabla bei haijashuka.",
           "watch": "Malisho hatarini, {v}/100. Fuatilia malisho na bei ya mbuzi; panga mifugo ya kuuza.",
           "hold": "Malisho ni mazuri, {v}/100. Hakuna haja ya kuuza mapema.",
           "goat": " Mbuzi KES {p}.", "stop": " Kusitisha: SMS STOP {n}"},
    "so": {"sell": "Abaartu way sii xumaanaysaa, daaqa {v}/100. Iibi xoolaha liita hadda inta qiimuhu dhicin.",
           "watch": "Daaqu wuu yaraanayaa, {v}/100. La soco daaqa iyo qiimaha riyaha; qorshee iibka.",
           "hold": "Daaqu waa fiican yahay, {v}/100. Looma baahna in hore loo iibiyo.",
           "goat": " Ri' KES {p}.", "stop": " Joojin: SMS STOP {n}"},
}
GSM = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿"
          "abcdefghijklmnopqrstuvwxyzäöñüà")


# --------------------------------------------------------------------------- 1. the signal per county
def county_signals(month=None):
    c = pastoral.load_vci(RAW)
    c = c[c["asal"] == "Arid"]
    when = pd.Timestamp(month) if month else c["month"].max()
    lv = pd.read_csv(RAW / "ndma_livestock.csv", parse_dates=["month"]) if (RAW / "ndma_livestock.csv").exists() else None
    rows = {}
    for county, g in c.groupby("county"):
        g = g.set_index("month").sort_index()
        if when not in g.index:
            continue
        now = g.loc[when, "vci3"]
        prev = g["vci3"].shift(1).loc[when]
        goat = None
        if lv is not None:
            x = lv[(lv["county"] == county) & lv["goat_kes"].notna() & (lv["month"] <= when)
                   & (lv["month"] > when - pd.DateOffset(months=2))]
            if not x.empty:
                goat = x.sort_values("month")["goat_kes"].iloc[-1]
        _, head, _ = pastoral.herder_signal(now, prev, None, None)
        rows[county] = {"vci": now, "signal": head, "goat": goat}
    return when, rows


# --------------------------------------------------------------------------- 2. subscribers
def phone_ok(p):
    p = re.sub(r"[\s-]", "", str(p))
    if re.fullmatch(r"0[17]\d{8}", p):
        p = "+254" + p[1:]
    elif re.fullmatch(r"254[17]\d{8}", p):
        p = "+" + p
    return p if re.fullmatch(r"\+254[17]\d{8}", p) else None


def load_subscribers(path):
    if not path.exists():
        sys.exit(f"No subscriber list at {path}. Run the setup step first.")
    s = pd.read_csv(path, dtype=str).fillna("")
    s["phone_e164"] = s["phone"].map(phone_ok)
    s["language"] = s["language"].str.strip().str.lower()
    s["county"] = s["county"].str.strip().str.title()
    s["channel"] = (s["channel"] if "channel" in s else pd.Series("", index=s.index)).str.strip().str.lower().replace("", "sms")
    s["ok"] = (s["active"].str.strip().str.lower() == "yes") & (s["consent_date"].str.strip() != "") \
        & s["phone_e164"].notna() & s["language"].isin(TEXT)
    for _, r in s[~s["ok"]].iterrows():
        why = ("not active" if r["active"].strip().lower() != "yes" else "no consent date" if not r["consent_date"].strip()
               else "phone number not valid" if r["phone_e164"] is None else "language must be so, sw or en")
        print(f"  Skipping {r['name'] or r['phone']}: {why}")
    return s[s["ok"]]


# --------------------------------------------------------------------------- 3. the message
def message(lang, county, when, info):
    t = TEXT[lang]
    body = t[SIGNAL_KEY[info["signal"]]].format(v=round(info["vci"]))
    goat = t["goat"].format(p=f"{info['goat']:,.0f}") if info["goat"] is not None else ""
    return f"SokoRadar {county} {MONTHS[lang][when.month - 1]} {when.year}: {body}{goat}{t['stop'].format(n=STOP_NUMBER)}"


def sms_parts(text):
    if set(text) <= GSM:
        return 1 if len(text) <= 160 else -(-len(text) // 153)
    return 1 if len(text) <= 70 else -(-len(text) // 67)


# --------------------------------------------------------------------------- 4. sending
def read_secret(name):
    p = HOME / name
    if not p.exists():
        sys.exit(f"Missing {p}. Put the Africa's Talking API key in that file (one line, nothing else).")
    return p.read_text(encoding="utf-8").strip()


def live_username():
    p = HOME / "at_username.txt"
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    name = input("Your Africa's Talking app username (shown on the dashboard, not 'sandbox'): ").strip()
    p.write_text(name, encoding="utf-8")
    return name


def send_batch(numbers, text, live):
    username = live_username() if live else "sandbox"
    key = read_secret("at_key_live.txt" if live else "at_key.txt")
    data = {"username": username, "to": ",".join(numbers), "message": text}
    sender = HOME / "at_sender.txt"
    if live and sender.exists():
        data["from"] = sender.read_text(encoding="utf-8").strip()
    r = requests.post(API["live" if live else "sandbox"], data=data, timeout=30,
                      headers={"apiKey": key, "Accept": "application/json"})
    if r.status_code >= 400:
        return [{"number": n, "status": f"HTTP {r.status_code}: {r.text[:120]}", "messageId": "", "cost": ""} for n in numbers]
    return r.json().get("SMSMessageData", {}).get("Recipients", [])


def main():
    ap = argparse.ArgumentParser(description="SokoRadar Pastoral: monthly herder SMS")
    ap.add_argument("--month", help="signal month, e.g. 2026-10 (default: latest month in the data)")
    ap.add_argument("--send", action="store_true", help="send (default is a preview that sends nothing)")
    ap.add_argument("--live", action="store_true", help="send to real phones instead of the sandbox simulator")
    ap.add_argument("--private", default=str(PRIVATE), help="folder with subscribers.csv and sent_log.csv")
    args = ap.parse_args()

    private = Path(args.private)
    when, signals = county_signals(args.month)
    print(f"Herder signal for {when:%B %Y}:")
    for county, i in signals.items():
        goat = f", goat KES {i['goat']:,.0f}" if i["goat"] is not None else ""
        print(f"  {county:11s} pasture {i['vci']:5.1f}/100  {i['signal']}{goat}")

    subs = load_subscribers(private / "subscribers.csv")
    log_path = private / "sent_log.csv"
    sent = pd.read_csv(log_path, dtype=str) if log_path.exists() else pd.DataFrame(columns=["month", "phone", "mode", "status"])
    mode = "live" if args.live else "sandbox"
    done = set(sent.loc[(sent["month"] == f"{when:%Y-%m}") & (sent["mode"] == mode)
                        & sent["status"].str.startswith("Success"), "phone"])

    outbox = {}
    for _, s in subs[subs["channel"].isin(["sms", "both"])].iterrows():
        if s["county"] not in signals:
            print(f"  Skipping {s['name']}: no signal for county '{s['county']}' (arid counties only)")
            continue
        if s["phone_e164"] in done:
            continue
        text = message(s["language"], s["county"], when, signals[s["county"]])
        outbox.setdefault(text, []).append(s["phone_e164"])

    if not outbox:
        print("Nothing to send: everyone already has this month's message.")
        return
    print(f"\n{sum(len(v) for v in outbox.values())} message(s) to send ({mode}):")
    for text, numbers in outbox.items():
        print(f"\n  To {len(numbers)}: {text}\n  ({len(text)} characters, {sms_parts(text)} SMS)")

    if not args.send:
        print("\nPreview only. Add --send to send to the sandbox simulator.")
        return
    if args.live and input("\nSend to REAL phones? Type YES to continue: ").strip() != "YES":
        print("Cancelled. Nothing was sent.")
        return

    new = log_path.exists()
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not new:
            w.writerow(["sent_at", "month", "phone", "mode", "status", "message_id", "cost", "message"])
        for text, numbers in outbox.items():
            for r in send_batch(numbers, text, args.live):
                w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), f"{when:%Y-%m}", r.get("number", ""), mode,
                            r.get("status", ""), r.get("messageId", ""), r.get("cost", ""), text])
                print(f"  {r.get('number', '')}: {r.get('status', '')} {r.get('cost', '')}")
    print(f"\nLogged to {log_path}")


if __name__ == "__main__":
    main()
