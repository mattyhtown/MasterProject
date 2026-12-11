"""APEX-SHARPE operator console (Textual).

    python -m apex_sharpe tui              live: IB Gateway/TWS + repo agents, sample where neither has data
    python -m apex_sharpe tui --sample     wireframe numbers only, no connections
    APEX_TUI_TRADING=1 python -m apex_sharpe tui   allow close/halt to send orders (default read-only)

Keys: F1–F11 screens · [ ] (or ctrl+alt+l) cycle layouts · j/k select · h/l prev/next card ·
      r refresh/rescan · : command palette · ctrl+alt chords from keymap.py · q quit
"""
import asyncio
import json
import os
import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Input, Static

from . import views
from .cmd_server import APEX_DIR, CMD_SOCK, CommandServer
from .feeds import PAUSE_FLAG, AgentFeed, IBFeed, Shared, _read_json, _write_json, ensure_dir, write_flag
from .keymap import textual_bindings
from .render import AMBER, DIM, GREEN, RED

UI_FILE = APEX_DIR / "tui.json"
ACK_FILE = APEX_DIR / "acked.json"
ORDER = list(views.SCREENS)
FKEYS = {name: f"F{i + 1}" for i, name in enumerate(ORDER)}


class ApexApp(App):
    TITLE = "APEX-SHARPE"
    CSS = """
    Screen { background: #111111; }
    #hdr { height: 1; background: #1c1c1c; color: #cfcfc6; padding: 0 1; }
    #body { padding: 0 1; }
    #status { height: 1; background: #1c1c1c; color: #8a8a82; padding: 0 1; }
    #palette { display: none; border: tall #6a9fe0; }
    #palette.open { display: block; }
    """
    BINDINGS = [Binding(ch, act, lbl, show=False, priority=True) for ch, act, lbl in textual_bindings()] + [
        Binding("left_square_bracket", "layout(-1)", "prev layout", show=False),
        Binding("right_square_bracket", "layout(1)", "next layout", show=False),
        Binding("j,down", "move(1)", "down", show=False),
        Binding("k,up", "move(-1)", "up", show=False),
        Binding("l,right", "move(1)", "next", show=False),
        Binding("h,left", "move(-1)", "prev", show=False),
        Binding("r", "verb('refresh')", "refresh", show=False),
        Binding("colon", "palette", "command", show=False),
        Binding("escape", "close_palette", "close", show=False),
        Binding("q", "quit", "quit", show=False),
    ]

    def __init__(self, config=None, orats=None, state=None, sample_only: bool = False):
        super().__init__()
        self.config, self.orats, self.state = config, orats, state
        self.sample_only = sample_only
        self.trading = os.environ.get("APEX_TUI_TRADING") == "1"
        self.shared = Shared()
        self.server = CommandServer(self.handle_verb, self._stage_key)
        saved = _read_json(UI_FILE, {})
        self.screen_name = saved.get("screen", "portfolio")
        self.layouts = {k: saved.get("layouts", {}).get(k, 0) for k in ORDER}
        self.sel = {k: 0 for k in ORDER}
        self.palette = ""
        self.msg = ""
        self._ack_day = time.strftime("%Y-%m-%d")
        self.acked = set(_read_json(ACK_FILE, {}).get(self._ack_day, []))
        self._seen_version = -1
        self.ib_feed = self.agent_feed = None
        self.snap = self.shared.snapshot()

    # -- layout -----------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Static(id="hdr")
        with VerticalScroll(id="body"):
            yield Static(id="view")
        yield Input(placeholder="command: screen, verb or search — ⏎ runs, esc closes", id="palette")
        yield Static(id="status")

    async def on_mount(self):
        if self.sample_only:
            self.shared.set_conn(ib="sample mode (--sample)", ib_ok=False, mode="SAMPLE")
        else:
            self.ib_feed = IBFeed(self.shared, self.config, readonly=not self.trading)
            self.ib_feed.start()
            if self.config is not None:
                self.agent_feed = AgentFeed(self.shared, self.config, self.orats, self.state)
                self.agent_feed.start()
        try:
            await self.server.start()
        except OSError as exc:
            self.msg = f"command socket unavailable: {exc}"
        self.set_interval(1.0, self.tick)
        self.set_interval(5.0, self.publish_state)
        self.redraw()

    async def on_unmount(self):
        for f in (self.ib_feed, self.agent_feed):
            if f:
                f.stop()
        await self.server.stop()

    # -- rendering ----------------------------------------------------------
    def current(self):
        title, layouts = views.SCREENS[self.screen_name]
        i = self.layouts[self.screen_name] % len(layouts)
        return title, layouts, i

    def ui(self):
        return {"sel": self.sel[self.screen_name], "palette": self.palette, "cmdlog": self.server.log,
                "sock": str(CMD_SOCK)}

    def tick(self):
        if self.shared.version != self._seen_version or int(time.time()) % 5 == 0:
            self.redraw()

    def redraw(self):
        self._seen_version = self.shared.version
        self.snap = self.shared.snapshot()
        self._apply_acks()
        title, layouts, i = self.current()
        lid, label, fn = layouts[i]
        try:
            body = fn(self.snap, self.ui())
        except Exception as exc:  # a view bug must not take the console down
            body = Text(f"view {lid} failed: {type(exc).__name__}: {exc}", style=RED)
        self.query_one("#view", Static).update(body)
        self.query_one("#hdr", Static).update(self._header())
        self.query_one("#status", Static).update(self._status(lid, label, i, len(layouts)))

    def _apply_acks(self):
        today = time.strftime("%Y-%m-%d")
        if today != self._ack_day:                # acknowledgements last one day
            self._ack_day, self.acked = today, set(_read_json(ACK_FILE, {}).get(today, []))
        al = self.snap.get("alerts") or {}
        if self.acked and al.get("items"):
            al["items"] = [a for a in al["items"] if _ack_key(a) not in self.acked]

    def _header(self) -> Text:
        c, m = self.snap["conn"], self.snap["market"]
        t = Text("APEX-SHARPE ", style="bold white")
        for name in ORDER:
            label = views.SCREENS[name][0].split(" ", 1)
            t.append(f" {label[0]} ", style="bold black on #e0b45b" if name == self.screen_name else DIM)
            t.append(label[1].split(" ")[0][:5].title() + " ", style="bold" if name == self.screen_name else DIM)
        t.append("  ")
        t.append("●IB " if c.get("ib_ok") else "○IB ", style=GREEN if c.get("ib_ok") else AMBER)
        reg = self.snap["regime"]
        t.append(f"REGIME {reg.get('regime')} ", style=AMBER)
        spx = m.get("SPX", {}).get("last")
        if spx:
            t.append(f"SPX {spx:,.1f} ", style=DIM)
        t.append(f"⏱{m.get('to_close', '')} {time.strftime('%H:%M:%S')}", style=DIM)
        return t

    def _status(self, lid, label, i, n) -> Text:
        c = self.snap["conn"]
        t = Text(f"layout {lid} {label} ({i + 1}/{n}) [ ]  ", style=DIM)
        if self.server.staged_verb:
            t.append(f" {self.server.staged_verb}: press again to confirm ", style="bold black on #e06c5b")
            t.append("  ")
        if self.msg:
            t.append(self.msg + "  ", style="white")
        t.append(c.get("ib", ""), style=GREEN if c.get("ib_ok") else AMBER)
        t.append("  trading ON" if self.trading else "  read-only", style=RED if self.trading else DIM)
        if self.snap.get("errors"):
            t.append(f"  {len(self.snap['errors'])} feed errors (F11)", style=RED)
        return t

    # -- key actions ------------------------------------------------------------
    def action_verb(self, verb: str):
        asyncio.ensure_future(self._run_verb(verb, "key"))

    async def _run_verb(self, verb, src):
        res = await self.server.dispatch(verb, [], False, src)
        self.msg = res.get("msg", "")
        self.redraw()

    def action_layout(self, step: int):
        _, layouts, _ = self.current()
        self.layouts[self.screen_name] = (self.layouts[self.screen_name] + step) % len(layouts)
        self.sel[self.screen_name] = 0
        self._save_ui()
        self._sync_palette()
        self.redraw()

    def action_move(self, step: int):
        _, layouts, i = self.current()
        if isinstance(self.focused, Input) and layouts[i][0] != "1d":
            return                                # in the palette layout ↑↓ move its selection
        n = views.list_len(self.screen_name, layouts[i][0], self.snap, self.ui())
        if n:
            self.sel[self.screen_name] = max(0, min(n - 1, self.sel[self.screen_name] + step))
            self.redraw()

    def action_palette(self):
        inp = self.query_one("#palette", Input)
        inp.add_class("open")
        inp.focus()

    def action_close_palette(self):
        inp = self.query_one("#palette", Input)
        if self.current()[1][self.current()[2]][0] != "1d":
            inp.remove_class("open")
        inp.value = ""
        self.palette = ""
        self.set_focus(None)
        self.redraw()

    def _sync_palette(self):
        inp = self.query_one("#palette", Input)
        if self.current()[1][self.current()[2]][0] == "1d":
            inp.add_class("open")
            inp.focus()
        else:
            inp.value = ""
            self.palette = ""
            inp.remove_class("open")
            if self.focused is inp:
                self.set_focus(None)

    def on_input_changed(self, ev: Input.Changed):
        self.palette = ev.value
        if self.current()[1][self.current()[2]][0] == "1d":   # only the palette list; never a position cursor
            self.sel[self.screen_name] = 0
        self.redraw()

    async def on_input_submitted(self, ev: Input.Submitted):
        q = ev.value.strip()
        matches = views.palette_matches(q)
        verb = None
        if q in ("1a", "1b", "1c", "1d") or any(q == lid for _, ls in views.SCREENS.values() for lid, _, _ in ls):
            for name, (_, ls) in views.SCREENS.items():
                for k, (lid, _, _) in enumerate(ls):
                    if lid == q:
                        self.screen_name, self.layouts[name] = name, k
            self._save_ui()
        elif matches:
            idx = self.sel["portfolio"] if self.current()[1][self.current()[2]][0] == "1d" else 0
            verb = matches[min(idx, len(matches) - 1)][1]
        elif q:
            verb = q
        ev.input.value = ""
        self.palette = ""
        if verb:
            await self._run_verb(verb, "palette")
        self._sync_palette()
        self.redraw()

    # -- command handling (keys, palette, socket, Stream Deck all land here) ------
    async def handle_verb(self, verb: str, args: list, src: str) -> dict:
        w = verb.split()
        if not w:
            return {"ok": False, "msg": "empty command"}
        if w[0] == "screen" and len(w) > 1 and w[1] in views.SCREENS:
            self.screen_name = w[1]
            self._save_ui()
            self._sync_palette()
            self.redraw()
            return {"ok": True, "msg": f"screen {w[1]}"}
        if w[0] == "layout":
            self.action_layout(-1 if (len(w) > 1 and w[1] == "prev") else 1)
            _, layouts, i = self.current()
            return {"ok": True, "msg": f"layout {layouts[i][0]} {layouts[i][1]}"}
        if verb == "refresh":
            if self.agent_feed:
                self.agent_feed.poke(scan=self.screen_name == "scan")
            self.redraw()
            return {"ok": True, "msg": "refreshing feeds" + (" · rescanning" if self.screen_name == "scan" else "")}
        if verb == "0dte pause":
            if PAUSE_FLAG.exists():
                PAUSE_FLAG.unlink()
                return {"ok": True, "msg": f"0DTE pause flag removed ({PAUSE_FLAG})"}
            ok = write_flag(PAUSE_FLAG, time.strftime("%Y-%m-%d %H:%M:%S"))
            return {"ok": ok, "msg": f"0DTE pause flag written ({PAUSE_FLAG}) — the 0DTE and directional loops idle while it is set"
                    if ok else f"could not write {PAUSE_FLAG}"}
        if verb == "alert ack":
            items = (self.snap.get("alerts") or {}).get("items") or []
            if not items:
                return {"ok": False, "msg": "no open alerts"}
            _, _layouts, _i = self.current()
            if self.screen_name == "positions" and _layouts[_i][0] == "1l":
                top = items[min(self.sel["positions"], len(items) - 1)]      # the alert list has the cursor
            else:
                p = self.selected_position()
                top = next((a for a in items if p and a.get("id") == p.get("id")), None if p else items[0])
                if top is None:                   # never dismiss another position's alert
                    return {"ok": False, "msg": f"no open alert on {p['sym']} {p['strat']} {p['exp']}"}
            self.acked.add(_ack_key(top))
            day = time.strftime("%Y-%m-%d")
            merged = sorted(self.acked | set(_read_json(ACK_FILE, {}).get(day, [])))
            saved = _write_json(ACK_FILE, {day: merged})
            self.redraw()
            return {"ok": saved, "msg": f"acknowledged: {top['text'][:50]}" if saved else
                    f"acknowledged for this session only — could not write {ACK_FILE}"}
        if verb == "ib sync":
            if self.agent_feed:
                self.agent_feed.poke()
            ok = bool(self.snap["conn"].get("ib_ok"))
            return {"ok": ok, "msg": "IB re-polled; positions.json annotations refreshed" if ok else
                    "IB not connected"}
        if verb in ("pos close", "pos roll"):
            return await self._close_selected(roll=verb == "pos roll", want=[str(a) for a in (args or [])])
        if verb == "halt":
            return await self._halt()
        return {"ok": False, "msg": f"unknown verb: {verb}"}

    def selected_position(self):
        items = self.snap["positions"]["items"]
        _, layouts, i = self.current()
        lid = layouts[i][0]
        sel = self.sel.get(self.screen_name, 0)
        if self.screen_name == "positions":
            if lid == "1i":
                items = sorted(items, key=views._urgency)
            elif lid == "1k":
                items = [p for p in items if p.get("shorts")]
            elif lid == "1l":
                al = (self.snap.get("alerts") or {}).get("items") or []
                if not al:
                    return None
                aid = al[min(sel, len(al) - 1)].get("id")
                return next((p for p in items if p.get("id") == aid), None)
            elif lid == "1j":
                return None                       # kanban shows no row cursor: no close from here
        elif not (self.screen_name == "portfolio" and lid == "1b"):
            return None
        return items[min(sel, len(items) - 1)] if items else None

    async def _close_selected(self, roll: bool, want=()) -> dict:
        p = self.selected_position()
        if not p:
            return {"ok": False, "msg": "select a position first (F3, j/k)"}
        name = f"{p['sym']} {p['strat']} {p['exp']}"
        # a named target must be the selected row: never close something other than what was asked
        if want and not all(w.upper() in (str(p.get("sym", "")).upper(), str(p.get("id", "")).upper()) for w in want):
            return {"ok": False, "msg": f"asked for {' '.join(want)} but {name} is selected — nothing sent"}
        if (self.snap["positions"].get("src") != "IB" or not p.get("legs")
                or not self.snap["conn"].get("ib_ok")):
            return {"ok": False, "msg": f"{name}: not a live IB position — nothing sent"}
        if p.get("strat") == "OPT" and len(p.get("legs") or []) > 1:
            return {"ok": False, "msg": f"{name}: legs don't form one recognised structure (several strategies "
                                        f"may share this expiry) — close it in TWS"}
        if not self.trading:
            return {"ok": False, "msg": f"{name}: read-only console — restart with APEX_TUI_TRADING=1 to send orders"}
        try:
            res = await asyncio.to_thread(self.ib_feed.call, _close_combo, p["legs"], self.ib_feed.account)
        except Exception as exc:
            return {"ok": False, "msg": f"{name}: close failed — {exc}"}
        extra = " · roll: re-open the replacement from F2" if roll else ""
        self.shared.event("Console", f"close {name} → {res}")
        return {"ok": True, "msg": f"{name}: {res}{extra}"}

    async def _halt(self) -> dict:
        ok = write_flag(PAUSE_FLAG, "HALT " + time.strftime("%Y-%m-%d %H:%M:%S"))
        ok = write_flag(APEX_DIR / "HALT", time.strftime("%Y-%m-%d %H:%M:%S")) and ok
        msg = "HALT flags written (~/.apex/HALT, 0dte.paused)" if ok else "HALT flags could NOT be written"
        if self.trading and self.ib_feed and self.snap["conn"].get("ib_ok"):
            try:
                await asyncio.to_thread(self.ib_feed.call, lambda ib: ib.reqGlobalCancel())
                msg += " · all working orders cancelled"
            except Exception as exc:
                ok = False
                msg += f" · cancel failed: {exc}"
        elif self.trading:
            ok = False
            msg += " · orders NOT cancelled (IB not connected)"
        else:
            msg += " · orders NOT cancelled (read-only)"
        self.shared.event("Console", msg)
        return {"ok": ok, "msg": msg}                 # a failed flag write or cancel is not a halt

    async def publish_state(self):
        a, z, mg, al = self.snap["account"], self.snap["zerodte"], self.snap["margin"], self.snap["alerts"]
        await self.server.publish({
            "nav_pct": a.get("day_pct"), "composite": z.get("core_count"),
            "margin_pct": mg.get("utilization_pct"), "alerts": len(al.get("items") or []),
            "regime": self.snap["regime"].get("regime"), "paused": PAUSE_FLAG.exists(),
            "src": a.get("src"),
        })

    def _stage_key(self, verb: str):
        """What a staged destructive verb is bound to: the confirm must hit the same target."""
        if verb in ("pos close", "pos roll"):
            p = self.selected_position()
            if not p:
                return None
            # the row id plus its exact legs: two rows can never count as the same target
            return (p.get("id"), tuple(sorted((l.get("conId"), l.get("qty")) for l in p.get("legs") or [])))
        return verb

    def _save_ui(self):
        _write_json(UI_FILE, {"screen": self.screen_name, "layouts": self.layouts})


def _ack_key(alert: dict) -> str:
    return alert.get("ack_key") or alert.get("id") or alert["text"]


def _close_combo(ib, legs, account: str = ""):
    """Runs on the IB thread: close every leg at the current mid (limit).

    One leg goes out as a plain order; several legs as one combo whose legs carry the closing
    actions, so the combo order itself is BUY and a net credit shows as a negative limit.
    Refuses when a close for these contracts is already working, when quantities are not whole
    contracts, or when any leg lacks a two-sided quote.
    """
    from math import gcd
    from ib_async import Bag, ComboLeg, Contract, LimitOrder
    qtys = [l["qty"] for l in legs]
    if any(q == 0 or abs(q) != int(abs(q)) for q in qtys):
        raise RuntimeError("leg quantities are not whole contracts")
    ids = {l["conId"] for l in legs}
    held = {}
    for it in (ib.portfolio(account) if account else ib.portfolio()):
        held[it.contract.conId] = held.get(it.contract.conId, 0) + it.position
    for l in legs:                                # the screen is up to 5 s old: check IB still holds this
        h = held.get(l["conId"], 0)
        if h * l["qty"] <= 0 or abs(h) < abs(l["qty"]):
            raise RuntimeError("IB no longer holds this position at that size — refresh and retry")
    try:
        ib.reqAllOpenOrders()                     # orders from TWS and other client ids, not just ours
    except Exception as exc:
        raise RuntimeError(f"could not list working orders ({exc}) — not sending a close blind")
    for t in ib.openTrades():
        c = t.contract
        working = {cl.conId for cl in (c.comboLegs or [])} or {c.conId}
        if working & ids and not t.isDone():
            raise RuntimeError(f"an order on these contracts is already working ({t.orderStatus.status}) — "
                               f"cancel or let it fill first")
    cons = [Contract(conId=l["conId"]) for l in legs]
    ib.qualifyContracts(*cons)
    base = 0
    for q in qtys:
        base = gcd(base, int(abs(q)))             # exact ratios: 2 and 3 lots → 1 × (2, 3)
    tickers = ib.reqTickers(*cons)
    mid, parts = 0.0, []
    for c, l, t in zip(cons, legs, tickers):
        bid, ask = t.bid, t.ask
        if not (bid == bid and ask == ask and bid > 0 and ask > 0):
            raise RuntimeError(f"no two-sided quote for {c.localSymbol}")
        action = "BUY" if l["qty"] < 0 else "SELL"   # closing: buy back shorts, sell longs
        ratio = int(abs(l["qty"])) // base
        parts.append((c, action, ratio))
        mid += (bid + ask) / 2 * ratio * (1 if action == "BUY" else -1)
    sym = cons[0].symbol
    if len(parts) == 1:
        c, action, _ = parts[0]
        if not c.exchange:
            c.exchange = "SMART"
        tick = _leg_tick(ib, c, abs(mid))
        price = max(tick, round(round(abs(mid) / tick) * tick, 2))    # never a zero limit
        order = LimitOrder(action, base, price)
        contract = c
    else:
        tick = 0.05 if sym in ("SPX", "NDX", "RUT") else 0.01         # complex-order increments
        contract = Bag(symbol=sym, currency="USD", exchange="SMART")
        if sym in ("SPX", "NDX", "RUT", "XSP"):
            contract.exchange = "CBOE"
        contract.comboLegs = [ComboLeg(conId=c.conId, ratio=r, action=a, exchange=contract.exchange)
                              for c, a, r in parts]
        order = LimitOrder("BUY", base, round(round(mid / tick) * tick, 2))
    if account:
        order.account = account                   # the account shown, not the routing default
    trade = ib.placeOrder(contract, order)
    ib.sleep(1)
    if trade.orderStatus.status in ("Cancelled", "ApiCancelled", "Inactive"):
        raise RuntimeError(f"IB did not accept the close ({trade.orderStatus.status})")
    price = float(order.lmtPrice)
    side = "debit" if (order.action == "BUY" and price > 0) else "credit"
    return f"close {base}x @ {abs(price):.2f} LMT (net {side}) · {trade.orderStatus.status}"


def _leg_tick(ib, contract, price: float) -> float:
    """Minimum price increment for one option at this price: IB's own market rule when it answers,
    else the usual table (index options 0.05 under $3 and 0.10 from $3; XSP and the rest 0.01)."""
    try:
        cd = ib.reqContractDetails(contract)[0]
        exchanges, rules = cd.validExchanges.split(","), cd.marketRuleIds.split(",")
        rule = rules[exchanges.index(contract.exchange)] if contract.exchange in exchanges else rules[0]
        steps = [i for i in ib.reqMarketRule(int(rule)) if float(i.lowEdge) <= price]
        tick = float(max(steps, key=lambda i: float(i.lowEdge)).increment)
        if tick > 0:
            return tick
    except Exception:
        pass
    if contract.symbol in ("SPX", "NDX", "RUT"):
        return 0.05 if price < 3 else 0.10
    return 0.01


def run(config=None, orats=None, state=None, sample_only=False):
    ApexApp(config, orats, state, sample_only=sample_only).run()


if __name__ == "__main__":
    run(sample_only=True)
