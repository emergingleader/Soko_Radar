"""SokoRadar voice server: tells Africa's Talking which recorded clip to play when a herder answers.

It keeps NO subscriber list. Just before calling, pastoral_calls.py sends it a short plan
(phone number -> clip) protected by a secret token. The plan lives only in memory and expires after 2 hours.

Routes:
  GET  /                 health check (also wakes the free server up)
  POST /plan             the call plan from pastoral_calls.py (needs the X-Token header)
  POST /voice            Africa's Talking asks what to do on a call; we answer with XML
  GET  /clips/<name>     the recorded MP3 clips
"""
import os
import time
from pathlib import Path
from xml.sax.saxutils import escape

from flask import Flask, Response, abort, request, send_from_directory

app = Flask(__name__)
CLIPS = Path(__file__).parent / "clips"
TOKEN = os.environ.get("VOICE_TOKEN", "")
PLAN = {}            # phone -> (clip, time added)
KEEP_SECONDS = 2 * 60 * 60


def xml(body):
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>', mimetype="application/xml")


def norm(phone):
    p = "".join(ch for ch in str(phone) if ch.isdigit())
    return "+" + p if p else ""


@app.get("/")
def health():
    return {"ok": True, "clips": sorted(f.stem for f in CLIPS.glob("*.mp3"))}


@app.post("/plan")
def plan():
    if not TOKEN or request.headers.get("X-Token") != TOKEN:
        abort(403)
    now = time.time()
    for k in [k for k, (_, t) in PLAN.items() if now - t > KEEP_SECONDS]:
        del PLAN[k]
    for phone, clip in (request.get_json(silent=True) or {}).items():
        if (CLIPS / f"{clip}.mp3").exists():
            PLAN[norm(phone)] = (clip, now)
    return {"ok": True, "planned": len(PLAN)}


@app.post("/voice")
def voice():
    f = request.form
    if f.get("isActive", "1") == "0":            # end of call report: nothing to say
        return Response("", status=200)
    outbound = f.get("direction", "").lower() == "outbound"
    phone = norm(f.get("destinationNumber") if outbound else f.get("callerNumber"))
    entry = PLAN.get(phone)
    if entry and time.time() - entry[1] <= KEEP_SECONDS:
        url = request.url_root.replace("http://", "https://") + f"clips/{entry[0]}.mp3"
        return xml(f'<Play url="{escape(url)}"/>')
    return xml("<Say>This is SokoRadar. Please check your SMS for the latest pasture advice. Goodbye.</Say>")


@app.get("/clips/<name>")
def clip(name):
    if not name.endswith(".mp3") or not (CLIPS / name).exists():
        abort(404)
    return send_from_directory(CLIPS, name, mimetype="audio/mpeg")


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))
