"""SokoRadar Pastoral voice calls: the monthly herder signal as a recorded call in Somali or Swahili.

Same signal and subscriber list as pastoral_sms.py. A herder gets a call when their `channel`
in subscribers.csv is `call` or `both` (empty means sms only).

Run from the repo folder (with winpty in Git Bash, so the questions show):
    winpty python app/pastoral_calls.py              # preview only, calls nobody
    winpty python app/pastoral_calls.py --live       # real calls, 8am to 6pm only, asks you to type YES

Files in your home folder (never in the repo):
    at_key_live.txt, at_username.txt    Africa's Talking live key and username (same as SMS)
    at_voice_number.txt                 your Africa's Talking voice number (asked the first time)
    sokoradar_voice_url.txt             your voice server address, e.g. https://sokoradar-voice.onrender.com
    sokoradar_voice_token.txt           shared secret; the same value goes into Render as VOICE_TOKEN
"""
import argparse
import csv
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pastoral_sms as sms   # noqa: E402  (signal, subscribers, keys)

CALL_API = "https://voice.africastalking.com/call"
CLIP = {"Sell early": "sell", "Watch closely": "watch", "Hold animals": "hold"}
VOICE_LANGS = ("so", "sw")


def home_value(name, question, make=None):
    p = sms.HOME / name
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    value = make() if make else input(question).strip()
    p.write_text(value, encoding="utf-8")
    return value


def wake(url):
    """The free server sleeps when idle; ask until it answers (up to about 2 minutes)."""
    for _ in range(12):
        try:
            r = requests.get(url, timeout=15)
            if r.ok:
                return r.json()
        except requests.RequestException:
            pass
        print("  waiting for the voice server to wake up...")
        time.sleep(10)
    sys.exit(f"The voice server at {url} did not answer. Check it on Render, then try again.")


def main():
    ap = argparse.ArgumentParser(description="SokoRadar Pastoral: monthly herder voice calls")
    ap.add_argument("--month", help="signal month, e.g. 2026-10 (default: latest)")
    ap.add_argument("--live", action="store_true", help="make real calls")
    ap.add_argument("--private", default=str(sms.PRIVATE))
    args = ap.parse_args()

    private = Path(args.private)
    when, signals = sms.county_signals(args.month)
    subs = sms.load_subscribers(private / "subscribers.csv")
    subs = subs[subs["channel"].isin(["call", "both"])]
    log_path = private / "call_log.csv"
    log = pd.read_csv(log_path, dtype=str) if log_path.exists() else pd.DataFrame(columns=["month", "phone", "status"])
    done = set(log.loc[(log["month"] == f"{when:%Y-%m}") & log["status"].isin(["Queued", "Success"]), "phone"])

    plan = {}
    for _, s in subs.iterrows():
        if s["county"] not in signals:
            print(f"  Skipping {s['name']}: no signal for {s['county']}")
        elif s["language"] not in VOICE_LANGS:
            print(f"  Skipping {s['name']}: voice clips are in Somali (so) and Swahili (sw) only")
        elif s["phone_e164"] not in done:
            plan[s["phone_e164"]] = (s["name"], f"{s['language']}_{CLIP[signals[s['county']]['signal']]}", s["county"])

    print(f"Voice calls for {when:%B %Y}:")
    if not plan:
        print("  Nobody to call (no one with channel call or both, or all called already this month).")
        return
    for phone, (name, clip, county) in plan.items():
        print(f"  {name} {phone} ({county}): plays {clip}.mp3")
    if not args.live:
        print("\nPreview only. Add --live to make the calls.")
        return
    if not 8 <= datetime.now().hour < 18:
        sys.exit("Calls only between 8am and 6pm. Nothing was done.")

    url = home_value("sokoradar_voice_url.txt", "Voice server address (e.g. https://sokoradar-voice.onrender.com): ").rstrip("/")
    token = home_value("sokoradar_voice_token.txt", "", make=lambda: secrets.token_urlsafe(24))
    health = wake(url)
    missing = {c for _, c, _ in plan.values()} - set(health.get("clips", []))
    if missing:
        sys.exit(f"These clips are not on the voice server yet: {', '.join(sorted(missing))}. Nothing was done.")
    r = requests.post(f"{url}/plan", json={p: c for p, (_, c, _) in plan.items()}, headers={"X-Token": token}, timeout=30)
    if r.status_code == 403:
        sys.exit(f"The voice server refused the token. In Render, set VOICE_TOKEN to the text in {sms.HOME / 'sokoradar_voice_token.txt'}")
    r.raise_for_status()

    if input(f"\nCall {len(plan)} real phone(s)? Type YES to continue: ").strip() != "YES":
        print("Cancelled. Nobody was called.")
        return
    username = sms.live_username()
    key = sms.read_secret("at_key_live.txt")
    number = home_value("at_voice_number.txt", "Your Africa's Talking voice number (e.g. +254711082XXX): ")
    resp = requests.post(CALL_API, data={"username": username, "from": number, "to": ",".join(plan)}, timeout=30,
                         headers={"apiKey": key, "Accept": "application/json"})
    body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    entries = body.get("entries") or [{"phoneNumber": p, "status": f"HTTP {resp.status_code}: {resp.text[:100]}"} for p in plan]
    if body.get("errorMessage") not in (None, "None"):
        print(f"  Africa's Talking says: {body['errorMessage']}")

    new = not log_path.exists()
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["called_at", "month", "phone", "clip", "status", "session_id"])
        for e in entries:
            phone = e.get("phoneNumber", "")
            w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M"), f"{when:%Y-%m}", phone,
                        plan.get(phone, ("", "", ""))[1], e.get("status", ""), e.get("sessionId", "")])
            print(f"  {phone}: {e.get('status', '')}")
    print(f"\nLogged to {log_path}")


if __name__ == "__main__":
    main()
