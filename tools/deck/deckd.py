"""Stream Deck daemon — no Elgato software needed.

Reads keymap.py: key press → sends the action's verb to ~/.apex/cmd.sock.
Subscribes to ~/.apex/state.sock: paints tiles (NAV, composite, margin, alerts, regime),
flashes a staged destructive key red, dims 0DTE key when paused.

pip install streamdeck pillow   (macOS: brew install hidapi)
"""
import json, socket, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))       # repo root
from apex_sharpe.tui.keymap import ACTIONS, BY_DECK
from apex_sharpe.tui.cmd_server import CMD_SOCK, STATE_SOCK

from PIL import Image, ImageDraw, ImageFont
from StreamDeck.DeviceManager import DeviceManager
from StreamDeck.ImageHelpers import PILHelper

BG, FG, DIM = (20, 20, 22), (230, 230, 225), (110, 110, 110)
GREEN, RED, AMBER, BLUE = (95, 179, 106), (224, 108, 91), (224, 180, 91), (106, 159, 224)
FONT = "/System/Library/Fonts/Menlo.ttc" if sys.platform == "darwin" else "DejaVuSansMono.ttf"

state = {"nav_pct": None, "composite": None, "margin_pct": None, "alerts": None, "regime": None,
         "staged": None, "paused": False}


def send(verb: str):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(1.5)
        s.connect(str(CMD_SOCK))
        s.sendall((json.dumps({"verb": verb, "args": [], "yes": False, "src": "deck"}) + "\n").encode())
        return json.loads(s.makefile().readline() or "{}")
    except Exception as e:
        return {"ok": False, "msg": str(e)}


def tile(deck, top: str, big: str = "", color=FG, bg=BG, sub: str = ""):
    img = PILHelper.create_image(deck); d = ImageDraw.Draw(img); d.rectangle((0, 0) + img.size, fill=bg)
    f_s, f_b = ImageFont.truetype(FONT, 13), ImageFont.truetype(FONT, 22 if len(big) <= 5 else 17)
    d.text((6, 4), top, font=f_s, fill=DIM if big else color)
    if big:
        d.text((6, 26), big, font=f_b, fill=color)
    if sub:
        d.text((6, 54), sub, font=f_s, fill=DIM)
    return PILHelper.to_native_format(deck, img)


def render(deck):
    for k, a in BY_DECK.items():
        if a.tile:
            v = state
            if a.id == "tile_nav":
                p = v["nav_pct"]; img = tile(deck, "NAV", "—" if p is None else f"{p:+.2f}%", GREEN if (p or 0) >= 0 else RED)
            elif a.id == "tile_comp":
                c = v["composite"]; col = GREEN if (c or 0) >= 3 else AMBER
                img = tile(deck, "CORE", "—" if c is None else f"{c}/5", col, sub="paused" if v["paused"] else "")
            elif a.id == "tile_margin":
                m = v["margin_pct"]; img = tile(deck, "MGN", "—" if m is None else f"{m:.0f}%", RED if (m or 0) > 55 else FG)
            elif a.id == "tile_alerts":
                n = v["alerts"]; img = tile(deck, "ALERTS", "—" if n is None else str(n), RED if n else FG)
            else:
                img = tile(deck, "REGIME", (v["regime"] or "—")[:6], BLUE)
        elif a.destructive and v_staged(a.id):
            img = tile(deck, a.label.split("\n")[0], "AGAIN?", FG, bg=RED)
        elif a.id == "pause_0dte" and state["paused"]:
            img = tile(deck, "RESUME", "0DTE", AMBER)
        else:
            parts = a.label.split("\n")
            img = tile(deck, parts[0], parts[1] if len(parts) > 1 else "", FG)
        deck.set_key_image(k, img)


def v_staged(aid): return state["staged"] == aid


def on_key(deck, key, pressed):
    if not pressed or key not in BY_DECK:
        return
    res = send(BY_DECK[key].verb)
    print(time.strftime("%H:%M:%S"), f"key {key:>2} → {BY_DECK[key].verb:<16}", "ok" if res.get("ok") else "ERR", res.get("msg", ""))
    if res.get("staged"):
        state["staged"] = BY_DECK[key].id
    elif res.get("ok") and state["staged"] == BY_DECK[key].id:
        state["staged"] = None
    render(deck)


def subscribe(deck):
    while True:
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect(str(STATE_SOCK))
            for line in s.makefile():
                ev = json.loads(line)
                for k in state:
                    if k in ev:
                        state[k] = ev[k]
                render(deck)
        except Exception:
            time.sleep(2)


def main():
    decks = DeviceManager().enumerate()
    if not decks:
        sys.exit("no Stream Deck found")
    deck = decks[0]; deck.open(); deck.reset(); deck.set_brightness(70)
    print(f"connected: {deck.deck_type()} {deck.key_count()} keys")
    render(deck)
    deck.set_key_callback(on_key)
    threading.Thread(target=subscribe, args=(deck,), daemon=True).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        deck.reset(); deck.close()


if __name__ == "__main__":
    main()
