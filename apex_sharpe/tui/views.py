"""All 33 wireframe layouts (1a–1ag) as Rich renderers.

Each view is `fn(snap, ui) -> renderable`. `snap` is the merged snapshot (see feeds.py),
`ui` holds the selection index and a few app flags. Views never fetch data themselves.
"""
from rich.table import Table
from rich.text import Text

from .render import (SEL, AMBER, BLUE, DIM, FG, GREEN, RED, bar, block_chart, gauge, keys, money, num, panel, signed,
                     spark, stack, table)
from .sample import REGIMES


def grid(*ratios):
    g = Table.grid(expand=True, padding=(0, 1))
    for r in ratios:
        g.add_column(ratio=r)
    return g


def _sel(ui, n):
    return max(0, min(ui.get("sel", 0), n - 1)) if n else 0


def _positions(snap):
    return snap["positions"]["items"]


def _short_strat(items):
    out = {}
    for p in items:
        s = out.setdefault(p["strat"], {"n": 0, "pnl": 0.0, "theta": 0.0})
        s["n"] += 1
        s["pnl"] += p.get("pnl") or 0
        s["theta"] += p.get("theta") or 0
    return out


# ═════════════════════════ F1 PORTFOLIO ═════════════════════════

def _kpis(snap):
    a, m = snap["account"], snap["market"]
    g = grid(1, 1, 1, 1, 1)
    vix = m.get("VIX", {})
    g.add_row(
        panel(Text(money(a.get("nav")), style="bold white"), "NAV", a),
        panel(stack(signed(a.get("day_pnl")), signed(a.get("day_pct"), "{:+.2f}%")), "Δ DAY"),
        panel(signed(a.get("theta") or snap["greeks"].get("theta"), "{:+,.0f}"), "THETA/DAY", snap["greeks"]),
        panel(stack(Text(f"{num(a.get('margin_used_pct'), '{:.0f}')}%"),
                    bar((a.get("margin_used_pct") or 0) / 100, 11)), "MARGIN USED"),
        panel(stack(Text(num(vix.get("last"), "{:.2f}")), signed(vix.get("chg"), "{:+.2f}")), "VIX", m),
    )
    return g


def _by_strategy(snap, budget=None):
    t = table("STRAT", ("POS", "right"), ("P&L OPEN", "right"), ("THETA", "right"), "ALLOC")
    strat = _short_strat(_positions(snap))
    tot = sum(abs(v["pnl"]) for v in strat.values()) or 1
    for k, v in sorted(strat.items(), key=lambda kv: -kv[1]["n"]):
        t.add_row(k, str(v["n"]), signed(v["pnl"]), signed(v["theta"], "{:+,.0f}"), bar(abs(v["pnl"]) / tot, 6))
    return t


def _greeks(snap):
    g = snap["greeks"]
    t = Text()
    t.append(f"Δ  {num(g.get('delta'), '{:+.2f}')}  ")
    t.append_text(gauge(g.get("delta"), -1, 1, 13))
    t.append(f"\nΓ  {num(g.get('gamma'), '{:+.2f}')}\nΘ  ")
    t.append_text(signed(g.get("theta")))
    t.append(f"\nV  {num(g.get('vega'), '{:+,.0f}')}")
    if (g.get("vega") or 0) < -500:
        t.append("  ← vega short, watch VIX", style=AMBER)
    t.append("\nBeta-wtd Δ vs SPX  ")
    t.append(f"{money(g.get('beta_dollar'))}/1%", style="bold")
    return t


def v_1a(snap, ui):
    eq = snap["equity"]
    body = grid(3, 2)
    body.add_row(panel(_by_strategy(snap), "BY STRATEGY", snap["positions"]),
                 panel(_greeks(snap), "GREEKS (portfolio)", snap["greeks"]))
    return stack(_kpis(snap),
                 panel(block_chart(eq["series"], width=96, height=5, style=GREEN), "EQUITY", eq),
                 body,
                 keys("?", "help", "r", "refresh", ":", "command", "[ ]", "layout"))


def v_1b(snap, ui):
    items = _positions(snap)
    a = snap["account"]
    side = Text()
    for name in ["Portfolio", "Scanner", "Positions", "0DTE", "Backtest", "Agents", "Tax", "Treasury", "Data",
                 "Regime"]:
        side.append(("▸" if name == "Portfolio" else " ") + name + "\n", style="bold" if name == "Portfolio" else DIM)
    c = snap["conn"]
    side.append("\n")
    side.append(("● " if c.get("ib_ok") else "○ ") + "IB\n", style=GREEN if c.get("ib_ok") else AMBER)
    side.append(("● " if c.get("orats") else "○ ") + "ORATS\n", style=GREEN if c.get("orats") else DIM)
    t = table("SYM", "STRAT", "EXP", "STRIKES", ("QTY", "right"), ("COST", "right"), ("MARK", "right"),
              ("P&L", "right"), ("DTE", "right"), ("Δ", "right"))
    sel = _sel(ui, len(items))
    for i, p in enumerate(items):
        t.add_row(("▸ " if i == sel else "  ") + p["sym"], p["strat"], p["exp"], p["strikes"], f"{p['qty']:+g}",
                  num(p.get("cost")), num(p.get("mark")), signed(p.get("pnl")), str(p.get("dte", "—")),
                  num(p.get("delta"), "{:+.2f}"), style=SEL if i == sel else None)
    exp_today = sum(1 for p in items if p.get("dte") == 0)
    p = items[sel] if items else None
    detail = Text(f"{len(items)} positions · {len({x['sym'] for x in items})} symbols", style=DIM)
    if exp_today:
        detail.append(f" · {exp_today} expiring today", style=AMBER)
    if p:
        detail.append(f"\n▸ {p['sym']} {p['strat']} {p['exp']} · {abs(p['qty']):g} lots · cost {num(p.get('cost'))}"
                      f" · rule {p.get('exit_rule') or '—'}")
        if p.get("alert"):
            detail.append(f"\n  {p['alert']}", style=AMBER)
        detail.append("\n  [ctrl+alt+c] close  [ctrl+alt+r] roll  [j/k] select", style=DIM)
    head = Text("PORTFOLIO  ", style="bold")
    head.append(f"NAV {money(a.get('nav'))}  ")
    head.append_text(signed(a.get("day_pct"), "{:+.2f}%"))
    head.append(f"   Θ {num(snap['greeks'].get('theta'), '{:+,.0f}')}   Mgn {num(a.get('margin_used_pct'), '{:.0f}')}%")
    g = grid(1, 6)
    g.add_row(panel(side, "APEX"), panel(stack(head, t, Text(""), detail), "POSITIONS", snap["positions"]))
    return g


def v_1c(snap, ui):
    a, items = snap["account"], _positions(snap)
    strat = _short_strat(items)
    left = Text()
    left.append(f"NAV      {money(a.get('nav'))}\nCash     {money(a.get('cash'))}\n"
                f"BP used  {num(a.get('margin_used_pct'), '{:.0f}')}%\nΘ/day    ")
    left.append_text(signed(snap["greeks"].get("theta")))
    left.append(f"   V {num(snap['greeks'].get('vega'), '{:+,.0f}')}\n\n")
    tot = max((abs(v["pnl"]) for v in strat.values()), default=1) or 1
    for k, v in strat.items():
        left.append(f"{k:<6}{v['n']:>2}  ")
        left.append_text(bar(abs(v["pnl"]) / tot, 12))
        left.append("  ")
        left.append_text(signed(v["pnl"]))
        left.append("\n")
    risk = Text()
    risk.append("P&L today  ")
    risk.append_text(signed(a.get("day_pnl")))
    risk.append(f"\nMargin     ")
    risk.append_text(bar((a.get("margin_used_pct") or 0) / 60, 16))
    risk.append(f" {num(a.get('margin_used_pct'), '{:.0f}')} / 60%\nVega/VIX+1 {num(snap['greeks'].get('vega'), '{:+,.0f}')}\n\n")
    for al in snap["alerts"]["items"][:4]:
        risk.append(f"! {al['text']}\n", style=AMBER if al["level"] != "ok" else GREEN)
    top = grid(1, 1)
    top.add_row(panel(left, "0:portfolio", snap["account"]), panel(risk, "1:risk", snap["alerts"]))
    log = table(("TIME", "left"), "AGENT", "EVENT")
    for row in snap["log"]["items"][:8]:
        log.add_row(*row)
    return stack(top, panel(block_chart(snap["equity"]["series"], 90, 4, GREEN), "2:equity", snap["equity"]),
                 panel(log, "3:log", snap["log"]),
                 keys("F1-F11", "windows", "[ ]", "layout", ":", "command"))


PALETTE = [
    ("portfolio", "screen portfolio", "overview, greeks, allocation"),
    ("scan", "screen scan", "IC candidates from ScannerAgent"),
    ("positions", "screen positions", "open positions, exits, alerts"),
    ("0dte", "screen zerodte", "ZeroDTE signals + decisions"),
    ("backtest", "screen backtest", "tearsheet, sweep, compare"),
    ("agents", "screen agents", "registry + health"),
    ("tax", "screen tax", "TaxAgent · MarginAgent"),
    ("treasury", "screen treasury", "T-bill ladder, capital tiers"),
    ("data", "screen data", "DataCatalog coverage"),
    ("regime", "screen regime", "VolSurfaceRegimeClassifier"),
    ("macros", "screen macros", "keymap + command log"),
    ("sync ib", "ib sync", "reconcile positions with IB"),
    ("refresh", "refresh", "pull every feed now"),
    ("pause 0dte", "0dte pause", "toggle ZeroDTE agent"),
    ("ack alert", "alert ack", "acknowledge top alert"),
    ("next layout", "layout next", "cycle this screen's layout"),
]


def palette_matches(q):
    q = (q or "").strip().lower()
    return [p for p in PALETTE if not q or q in p[0] or q in p[1] or q in p[2]]


def v_1d(snap, ui):
    a = snap["account"]
    head = Text("APEX-SHARPE", style="bold")
    head.append(f"   nav {money(a.get('nav'))}  ")
    head.append_text(signed(a.get("day_pct"), "{:+.2f}%"))
    head.append(f"   θ {num(snap['greeks'].get('theta'), '{:+,.0f}')}   regime {snap['regime'].get('regime')}")
    q = ui.get("palette", "")
    matches = palette_matches(q)
    t = table("COMMAND", "WHAT")
    sel = _sel(ui, len(matches))
    for i, (name, verb, what) in enumerate(matches[:10]):
        t.add_row(("▸ " if i == sel else "  ") + name, Text(what, style=DIM), style=SEL if i == sel else None)
    al = Text("alerts:  ", style=DIM)
    for x in snap["alerts"]["items"][:3]:
        al.append(x["text"] + "\n         ", style=AMBER if x["level"] != "ok" else GREEN)
    box = panel(stack(Text(f"> {q}▌", style="bold"), t), "command palette — type to filter")
    g = grid(1, 3, 1)
    g.add_row(Text(""), stack(Text("\n"), head, Text(""), box, Text(""), al), Text(""))
    return stack(g, keys("type", "filter", "↑↓/j k", "select", "⏎", "run", "esc", "clear"))


# ═════════════════════════ F2 SCAN ═════════════════════════

def _cands(snap):
    return snap["scanner"]["candidates"]


def _payoff(c):
    t = Text()
    lo_l, lo_s, hi_s, hi_l = c.get("wings", (None,) * 4) if c.get("wings") else (None,) * 4
    t.append(f"  credit {num(c.get('credit'))}  width {c.get('width', '—')}  POP {num(c.get('pop'), '{:.2f}')}\n")
    t.append("        ╱▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔╲\n", style=GREEN)
    t.append("  ────╱                        ╲────\n", style=RED)
    be = c.get("be") or (None, None)
    t.append(f"   BE {num(be[0])}      ◆ {num(c.get('spot'))} spot      BE {num(be[1])}\n")
    t.append(f"  strikes {c.get('strikes', '—')}  ·  margin {num(c.get('margin'), '{:,.0f}')}/lot  ·  "
             f"max lots @2% risk: ")
    t.append(str(c.get("lots", "—")), style="bold")
    return t


def v_1e(snap, ui):
    sc, cands = snap["scanner"], _cands(snap)
    t = table(("#", "right"), "SYM", ("IVR", "right"), ("IV%", "right"), ("HV%", "right"), ("SKEW", "right"), "EXP",
              ("WIDTH", "right"), ("CREDIT", "right"), ("POP", "right"), ("RR", "right"), "SCORE")
    sel = _sel(ui, len(cands))
    for i, c in enumerate(cands):
        t.add_row(str(i + 1), Text(c["sym"], style="bold" if i < 3 else None), num(c.get("ivr"), "{:.0f}"),
                  num(c.get("iv"), "{:.1f}"), num(c.get("hv"), "{:.1f}"), num(c.get("skew")), c.get("exp", "—"),
                  str(c.get("width", "—")), num(c.get("credit")), num(c.get("pop"), "{:.2f}"),
                  num(c.get("rr"), "{:.2f}"), stack(Text.assemble(bar(c.get("score"), 12), f" {num(c.get('score'))}")),
                  style=SEL if i == sel else None)
    if not cands:
        t.add_row("", Text("no candidates — ScannerAgent returned none (needs ORATS_TOKEN)", style=DIM))
    c = cands[sel] if cands else {}
    detail = panel(_payoff(c) if c else Text("—"), f"{c.get('sym', '')} · {c.get('exp', '')} · {c.get('strikes', '')}")
    return stack(panel(t, f"IC SCANNER  universe {sc.get('universe', '—')} · {sc.get('filters', '')} · sort: score", sc),
                 detail, keys("j/k", "select", "r", "rescan", "[ ]", "layout"))


def v_1f(snap, ui):
    cands = _cands(snap)
    ivr_rows = [(70, 101, "70-100"), (50, 70, "50-70"), (30, 50, "30-50"), (0, 30, "<30")]
    sk_cols = [(0, .95, "<0.95"), (.95, 1.05, "0.95-1.05"), (1.05, 1.15, "1.05-1.15"), (1.15, 9, ">1.15")]
    t = Table(box=None, expand=True, show_lines=True, header_style=f"bold {DIM}")
    t.add_column("IVR \\ skew")
    for _, _, lab in sk_cols:
        t.add_column(lab, justify="center")
    for lo, hi, lab in ivr_rows:
        cells = []
        for slo, shi, _ in sk_cols:
            inside = [c for c in cands if lo <= (c.get("ivr") or 0) < hi and slo <= (c.get("skew") or 0) < shi]
            if inside:
                best = max(inside, key=lambda c: c.get("score") or 0)
                s = best.get("score") or 0
                shade = "▓▓" if s > .7 else "▒▒" if s > .5 else "░░"
                cells.append(Text(f"{shade} {best['sym']} {s:.2f}", style=GREEN if s > .7 else FG if s > .5 else DIM))
            else:
                cells.append(Text(""))
        t.add_row(lab, *cells)
    c = max(cands, key=lambda x: x.get("score") or 0) if cands else {}
    leg = Text("░ <.5  ▒ .5-.7  ▓ >.7\nsweet spot → high IVR, mild skew", style=DIM)
    g = grid(5, 1)
    g.add_row(t, leg)
    det = Text()
    if c:
        det.append(f"{c['sym']}  {c.get('exp')} IC  {c.get('strikes')}   credit {num(c.get('credit'))}   "
                   f"POP {num(c.get('pop'))}   θ {num(c.get('theta'), '{:.1f}')}/day   IV {num(c.get('iv'), '{:.1f}')} "
                   f"vs HV {num(c.get('hv'), '{:.1f}')}\n")
        rich = (c.get("iv") or 0) - (c.get("hv") or 0)
        det.append("vs 30d HV    ")
        det.append_text(bar(min(1, max(0, rich / 10)), 18))
        det.append(f"  {rich:+.1f} pts ({'rich' if rich > 0 else 'cheap'})")
    return stack(panel(g, "F2 SCAN  heatmap: IVR (rows) × put skew (cols) · cell = best IC score", snap["scanner"]),
                 panel(det, "best cell"), keys("j/k", "select", "r", "rescan", "[ ]", "layout"))


def v_1g(snap, ui):
    sc = snap["scanner"]
    fun = sc.get("funnel") or []
    g = grid(*([1] * (len(fun) + 1)))
    top = max((n for _, n, _ in fun), default=1) or 1
    cols = []
    for i, (name, n, drop) in enumerate(fun):
        cols.append(panel(stack(Text(str(n), style="bold"), bar(n / top, 11), Text(""), Text(drop, style=RED)),
                          f"{i + 1} {name}"))
    rank = Text()
    for i, c in enumerate(_cands(snap)[:8]):
        rank.append(f"{i + 1} {c['sym']:<5} {num(c.get('score'))}" + (" ◆" if i == 0 else "") + "\n")
    cols.append(panel(rank, f"{len(fun) + 1} RANKED"))
    g.add_row(*cols)
    return stack(panel(g, "F2 SCAN pipeline view", sc),
                 keys("1-6", "edit filter", "⏎", "open candidate", "w", "why-not", "[ ]", "layout"))


def v_1h(snap, ui):
    cands = _cands(snap)
    if not cands:
        return panel(Text("no candidates", style=DIM), "F2 SCAN", snap["scanner"])
    i = _sel(ui, len(cands))
    c = cands[i]
    t = Text()
    t.append(f"{c['sym']}", style="bold")
    t.append(f"                                                    score ")
    t.append(num(c.get("score")), style="bold")
    t.append(f"\nspot {num(c.get('spot'))}  ·  IVR {num(c.get('ivr'), '{:.0f}')}  ·  IV {num(c.get('iv'), '{:.1f}')}%"
             f"  ·  HV {num(c.get('hv'), '{:.1f}')}%\n\n")
    inner = panel(_payoff(c), f"SHORT IRON CONDOR  {c.get('exp')}  ({c.get('dte', '—')} DTE)")
    why = Text("\nwhy:  ")
    for ok, lab in [((c.get("ivr") or 0) > 50, "IVR top half"), ((c.get("iv") or 0) > (c.get("hv") or 0), "IV > HV"),
                    (0.95 < (c.get("skew") or 1) < 1.15, "skew mild")]:
        why.append(f"{lab} {'✓' if ok else '✗'}   ", style=GREEN if ok else RED)
    return stack(panel(stack(t, inner, why), f"F2 SCAN  candidate {i + 1} / {len(cands)}   ◂ h  l ▸", snap["scanner"]),
                 keys("h/l", "prev/next", "r", "rescan", "[ ]", "layout"))


# ═════════════════════════ F3 POSITIONS ═════════════════════════

def _urgency(p):
    order = {"EXIT READY": 0, "WATCH": 1, "CLOSING": 2, "NEW": 3, "WORKING": 4}
    return (order.get(p.get("stage"), 5), 999 if p.get("dte") is None else p["dte"])


def _strike_line(p, width=60):
    sp = p.get("spot")
    strikes = sorted((p.get("shorts") or []) + (p.get("longs") or []))
    if not sp or not strikes:
        return Text("—", style=DIM)
    lo, hi = min(strikes + [sp]), max(strikes + [sp])
    pad = (hi - lo) * 0.1 or 1
    lo, hi = lo - pad, hi + pad
    pos = lambda x: int((x - lo) / (hi - lo) * (width - 1))
    row = [" "] * width
    for s in p.get("longs") or []:
        row[pos(s)] = "┃"
    for s in p.get("shorts") or []:
        row[pos(s)] = "█"
    row[pos(sp)] = "◆"
    t = Text("".join(row).replace(" ", "─"))
    t.stylize(BLUE, pos(sp), pos(sp) + 1)
    return t


def v_1i(snap, ui):
    items = sorted(_positions(snap), key=_urgency)
    t = table("SYM", "STRAT", "EXP", ("DTE", "right"), ("P&L", "right"), ("%TGT", "right"), "PROGRESS TO 50% TARGET",
              "EXIT RULE")
    sel = _sel(ui, len(items))
    for i, p in enumerate(items):
        pct = p.get("pct_tgt")
        st = {"EXIT READY": GREEN, "WATCH": RED, "CLOSING": AMBER}.get(p.get("stage"))
        prog = bar(None if pct is None else pct / 0.5, 21, style=GREEN if (pct or 0) >= .5 else FG)
        if (pct or 0) >= .5:
            prog.append(" HIT", style=f"bold {GREEN}")
        t.add_row(Text(p["sym"], style=st), p["strat"], p["exp"], str(p.get("dte")), signed(p.get("pnl")),
                  "—" if pct is None else f"{pct:.0%}", prog, p.get("exit_rule") or "—",
                  style=SEL if i == sel else None)
    p = items[sel] if items else None
    det = Text()
    if p:
        det.append_text(_strike_line(p))
        det.append(f"\nspot {num(p.get('spot'))}  ·  shorts {p.get('shorts')}  ·  Δ {num(p.get('delta'), '{:+.2f}')}"
                   f"  ·  σ to short {num(p.get('sigma'), '{:.1f}')}")
        if p.get("alert"):
            det.append(f"\n{p['alert']}", style=AMBER)
    return stack(panel(t, "OPEN POSITIONS  sorted by urgency", snap["positions"]),
                 panel(det, f"{p['sym']} {p['strat']} {p['exp']}  {p['strikes']}" if p else "—"),
                 keys("j/k", "move", "ctrl+alt+c", "close", "ctrl+alt+r", "roll", "ctrl+alt+a", "ack", "[ ]",
                      "layout"))


def v_1j(snap, ui):
    stages = ["NEW", "WORKING", "WATCH", "EXIT READY", "CLOSING"]
    items = _positions(snap)
    g = grid(*([1] * len(stages)))
    cols = []
    for s in stages:
        cards = [p for p in items if p.get("stage") == s]
        body = []
        for p in cards:
            c = Text(f"{p['sym']} {p['strat']} {p['exp']}\n", style="bold")
            c.append_text(signed(p.get("pnl")))
            if p.get("pct_tgt") is not None:
                c.append(f"  {p['pct_tgt']:.0%}")
            c.append(f"\n{p.get('dte')} DTE")
            body.append(panel(c, "", border_style={"WATCH": RED, "EXIT READY": GREEN}.get(s, DIM)))
        body.append(Text(f"{len(cards)}", style=DIM))
        cols.append(panel(stack(*body), ("⚠ " if s == "WATCH" else "✓ " if s == "EXIT READY" else "") + s))
    g.add_row(*cols)
    return stack(panel(g, "F3 POSITIONS · lifecycle board  (stages from MonitorAgent rules)", snap["positions"]),
                 keys("[ ]", "layout  (close/roll from 1i, 1k or 1l)"))


def v_1k(snap, ui):
    items = [p for p in _positions(snap) if p.get("shorts")]
    t = table("POSITION", "STRIKES vs SPOT (◆ spot · █ short · ┃ long)", ("σ", "right"), ("P&L", "right"), "")
    sel = _sel(ui, len(items))
    for i, p in enumerate(items):
        warn = p.get("sigma") is not None and p["sigma"] < 1.0
        t.add_row(Text(f"{p['sym']} {p['strat']}", style=RED if warn else None), _strike_line(p, 56),
                  num(p.get("sigma"), "{:.1f}"), signed(p.get("pnl")), Text("⚠ <1σ", style=RED) if warn else "",
                  style=SEL if i == sel else None)
    leaps = Text()
    for p in _positions(snap):
        if p["strat"] == "LEAPS":
            leaps.append(f"{p['sym']} {p['strikes']} ●" + "─" * int(abs(p.get("delta") or 0) * 25) + "▶ "
                         f"{num(p.get('delta'), '{:+.2f}')}    ")
    g = snap["greeks"]
    nearest = min(items, key=lambda p: p.get("sigma") or 9, default=None)
    foot = Text(f"portfolio Δ {num(g.get('delta'), '{:+.2f}')}")
    if nearest:
        foot.append(f" · nearest threat: {nearest['sym']} {nearest['strikes']} ({num(nearest.get('sigma'), '{:.1f}')}σ)")
    return stack(panel(t, "F3 POSITIONS · strike map", snap["positions"]), panel(leaps or Text("—"), "LEAPS (long Δ)"),
                 foot, keys("j/k", "select", "ctrl+alt+c", "close", "ctrl+alt+r", "roll", "[ ]", "layout"))


def v_1l(snap, ui):
    al = snap["alerts"]
    items = al["items"]
    sel = _sel(ui, len(items))
    body = []
    for i, a in enumerate(items):
        icon = {"ok": ("✓", GREEN), "warn": ("⚠", RED), "time": ("⏱", AMBER)}.get(a["level"], ("•", FG))
        t = Text(("▸ " if i == sel else "  "))
        t.append(icon[0], style=icon[1])
        t.append(f" {a['text']}", style="bold" if i == sel else None)
        t.append(f"   {a.get('time', '')}  ", style=DIM)
        t.append_text(signed(a.get("pnl")))
        if a.get("detail"):
            t.append(f"\n    {a['detail']}", style=DIM)
        if a.get("actions"):
            t.append(f"\n    {a['actions']}")
        body.append(t)
        body.append(Text(""))
    quiet = [p for p in _positions(snap) if not p.get("alert")]
    def _q(p):
        pct = p.get("pct_tgt")
        return f"{p['sym']} {p['strat']}" + ("" if pct is None else f" {pct:.0%}")
    q = Text("  " + "  ·  ".join(_q(p) for p in quiet[:8]), style=DIM)
    res = Text("  " + "   ·   ".join(al.get("resolved", [])), style=DIM)
    n = sum(1 for a in items if a["level"] != "info")
    return stack(panel(stack(*body) if body else Text("nothing needs action", style=DIM),
                       f"NEEDS ACTION  {n}", al),
                 panel(q, f"QUIET  {len(quiet)}"), panel(res, "RESOLVED TODAY"),
                 keys("j/k", "select", "ctrl+alt+a", "ack", "ctrl+alt+c", "close", "[ ]", "layout"))


# ═════════════════════════ F4 0DTE ═════════════════════════

LEVEL_STYLE = {"ACTION": GREEN, "WARNING": AMBER, "INFO": DIM}


def _zhead(z, snap):
    m = snap["market"]
    t = Text(f"{z.get('ticker', 'SPX')} {num(m.get('SPX', {}).get('last'))}  ")
    t.append_text(signed(m.get("SPX", {}).get("chg_pct"), "{:+.2f}%"))
    t.append(f"   VIX {num(m.get('VIX', {}).get('last'))}   composite ")
    t.append(str(z.get("composite")), style="bold")
    t.append(f"  core {z.get('core_count', 0)}/{z.get('threshold', 3)}  → ")
    act = z.get("action", "HOLD")
    t.append(act, style=GREEN if act in ("BUY", "SELL") else AMBER)
    if z.get("paused"):
        t.append("   PAUSED", style=f"bold {RED}")
    return t


def v_1m(snap, ui):
    z = snap["zerodte"]
    core = z.get("core_count", 0)
    dial = Text("\n   quiet ◂────────┼────────▸ act\n      0     core signals    5\n   ", style=DIM)
    dial.append_text(bar(core / 5, 25, style=GREEN if core >= z.get("threshold", 3) else AMBER))
    dial.append(f"\n\n          {z.get('composite')}\n", style="bold")
    dial.append(f"          {z.get('action')}\n", style=AMBER)
    dial.append(f"   threshold core ≥ {z.get('threshold', 3)} to act", style=DIM)
    comp = table("SIGNAL", ("VALUE", "right"), "LEVEL")
    for name, val, lvl in z.get("signals", []):
        comp.add_row(name, num(val, "{:+.3f}") if isinstance(val, (int, float)) else str(val),
                     Text(lvl, style=LEVEL_STYLE.get(lvl, FG)))
    g = grid(2, 3)
    g.add_row(panel(dial, "COMPOSITE", z), panel(comp, "COMPONENTS (ZeroDTEAgent.compute_signals)", z))
    hist = panel(Text(spark(z.get("history", []), 90), style=BLUE), "CORE COUNT TODAY")
    open0 = Text("OPEN 0DTE  ")
    for p in _positions(snap):
        if p.get("dte") == 0:
            open0.append(f"{p['strikes']} ")
            open0.append_text(signed(p.get("pnl")))
            open0.append("   ")
    return stack(_zhead(z, snap), g, hist, panel(open0, "positions"),
                 keys("ctrl+alt+p", "pause", "r", "refresh", "[ ]", "layout"))


def v_1n(snap, ui):
    z = snap["zerodte"]
    path = z.get("spx_path") or []
    marks = [x for x in (z.get("vwap"), z.get("or_high"), z.get("or_low")) if x]
    chart = block_chart(path, 90, 8, BLUE, "{:,.0f}", marks)
    lines = Text(f"VWAP {num(z.get('vwap'), '{:,.0f}')}   OR high {num(z.get('or_high'), '{:,.0f}')}   "
                 f"OR low {num(z.get('or_low'), '{:,.0f}')}", style=DIM)
    sig = Text("CORE  ")
    sig.append(spark(z.get("history", []), 60), style=GREEN)
    sig.append(f"   ─── act at {z.get('threshold', 3)} ───", style=DIM)
    return stack(_zhead(z, snap), panel(stack(chart, lines), "SPX intraday (IB 5-min bars)", z), panel(sig, "signal"),
                 keys("r", "refresh", "ctrl+alt+p", "pause", "[ ]", "layout"))


def v_1o(snap, ui):
    z = snap["zerodte"]
    t = table("TIME", "COMPOSITE", ("CORE", "right"), "ACTION", "REASON")
    dec = z.get("decisions", [])
    sel = _sel(ui, len(dec))
    for i, (tm, comp, core, act, why) in enumerate(dec):
        st = {"BUY": GREEN, "SELL": RED, "VETO": AMBER}.get(act)
        t.add_row(tm, str(comp), str(core), Text(act, style=st), why, style=SEL if i == sel else None)
    n_tr = sum(1 for d in dec if d[3] in ("BUY", "SELL"))
    n_veto = sum(1 for d in dec if d[3] == "VETO")
    return stack(panel(t, f"F4 0DTE · decision log   today: {len(dec)} evals · {n_tr} trades · {n_veto} vetoed", z),
                 keys("j/k", "row", "r", "refresh", "[ ]", "layout"))


def v_1p(snap, ui):
    z = snap["zerodte"]
    sh = z.get("shadow") or {}
    lv = z.get("live30") or {}

    def side(comp, core, today, d30):
        t = Text(f"composite {comp}  core {core}\n", style="bold")
        t.append_text(bar(core / 5, 24))
        t.append(f"\n\ntoday   {today}\n30d     {d30}")
        return t

    g = grid(1, 1)
    g.add_row(panel(side(z.get("composite"), z.get("core_count", 0), lv.get("today", "—"), lv.get("d30", "—")),
                    "LIVE  ZeroDTECfg", z),
              panel(side(sh.get("composite", "—"), sh.get("core_count", 0), sh.get("today", "—"), sh.get("d30", "—")),
                    "SHADOW  candidate config", z))
    note = Text("Shadow numbers come from ~/.apex/shadow_0dte.json if a shadow run writes one; otherwise sample.",
                style=DIM)
    return stack(_zhead(z, snap), g, note, keys("[ ]", "layout"))


# ═════════════════════════ F5 BACKTEST ═════════════════════════

def v_1q(snap, ui):
    b = snap["backtest"]
    st = table("", ("", "right"), show_header=False)
    for k, v in b.get("stats", []):
        st.add_row(k, Text(v, style=RED if v.startswith("-") else "bold"))
    g = grid(3, 1)
    g.add_row(panel(block_chart(b.get("equity", []), 64, 7, GREEN, "{:.1f}x"), "EQUITY"), panel(st, "STATS"))
    mon = table("", *[(m, "center") for m in "JFMAMJJASOND"])
    for yr, vals in sorted(b.get("monthly", {}).items(), reverse=True):
        cells = [Text({2: "▓▓", 1: "▒▒", 0: "░░", -1: "▒▒", -2: "▓▓"}.get(v, "··"), style=RED if v < 0 else GREEN)
                 for v in vals]
        mon.add_row(str(yr), *cells, *[""] * (12 - len(vals)))
    return stack(Text(f"F5 BACKTEST  {b.get('name')}  ·  {b.get('period')}", style="bold"), g,
                 panel(mon, "MONTHLY RETURNS", b), keys("[ ]", "layout"))


def v_1r(snap, ui):
    b = snap["backtest"]
    sw = b.get("sweep", {})
    t = Table(box=None, expand=True, header_style=f"bold {DIM}")
    t.add_column("δ\\DTE")
    for c in sw.get("cols", []):
        t.add_column(str(c), justify="center")
    best = max((v for r in sw.get("vals", []) for v in r), default=0)
    for r, vals in zip(sw.get("rows", []), sw.get("vals", [])):
        cells = []
        for v in vals:
            sh = "█" if v == best else "▓" if v > 1.05 else "▒" if v > .8 else "░"
            cells.append(Text(f"{sh} {v:.2f}", style=f"bold {GREEN}" if v == best else GREEN if v > 1.05 else FG
                              if v > .8 else DIM))
        t.add_row(f"{r:.2f}", *cells)
    return stack(panel(t, "F5 BACKTEST · sweep   rows: short δ   cols: DTE   cell: Sharpe", b),
                 Text("plateau around the best cell = robust; a lone peak = overfit", style=DIM),
                 keys("[ ]", "layout"))


def v_1s(snap, ui):
    b = snap["backtest"]
    cp = b.get("compare", {})
    t = table("", *[(r, "right") for r in cp.get("runs", [])])
    for k, vals in cp.get("rows", []):
        t.add_row(k, *[Text(v, style=RED if v.startswith("-") else None) for v in vals])
    return stack(panel(t, f"F5 BACKTEST · compare  {len(cp.get('runs', []))} runs", b), keys("[ ]", "layout"))


def v_1t(snap, ui):
    b = snap["backtest"]
    hist = b.get("r_hist", [])
    top = max((n for _, n in hist), default=1) or 1
    h = Text()
    for r, n in hist:
        h.append(f"{r:+5.1f}R ", style=DIM)
        h.append("█" * int(n / top * 50), style=RED if r < 0 else GREEN)
        h.append(f" {n}\n")
    t = table("#", "ENTRY", "EXIT", ("DIT", "right"), "STRIKES", ("CREDIT", "right"), ("EXIT", "right"),
              ("P&L", "right"), ("R", "right"), "REASON")
    sel = _sel(ui, len(b.get("trades", [])))
    for i, row in enumerate(b.get("trades", [])):
        t.add_row(row[0], row[1], row[2], str(row[3]), row[4], num(row[5]), num(row[6]), signed(row[7]),
                  signed(row[8], "{:+.1f}"), row[9], style=SEL if i == sel else None)
    return stack(panel(h, "P&L DISTRIBUTION (R multiples)", b), panel(t, "TRADES  sort: pnl"),
                 keys("j/k", "row", "[ ]", "layout"))


# ═════════════════════════ F6 AGENTS ═════════════════════════

ST = {"ok": ("●", GREEN), "degraded": ("◐", AMBER), "error": ("✖", RED), "idle": ("○", DIM)}


def _agent_counts(items):
    c = {"ok": 0, "degraded": 0, "error": 0, "idle": 0}
    for it in items:
        c[it[2]] = c.get(it[2], 0) + 1
    return c


def v_1u(snap, ui):
    ag = snap["agents"]
    items = ag["items"]
    c = _agent_counts(items)
    t = table("ST", "AGENT", "GROUP", "LAST RUN", ("DUR", "right"), "NEXT", ("RUNS", "right"), ("ERR", "right"), "")
    sel = _sel(ui, len(items))
    for i, (name, grp, st, last, dur, nxt, runs, err, note) in enumerate(items):
        ic, col = ST.get(st, ("•", FG))
        t.add_row(Text(ic, style=col), name, grp, last, dur, nxt, f"{runs:,}" if isinstance(runs, int) else str(runs),
                  Text(str(err), style=RED if err else DIM), Text(note, style=col),
                  style=SEL if i == sel else None)
    head = Text(f"{len(items)} registered · ")
    head.append(f"{c['ok']} ok", style=GREEN)
    head.append(" · ")
    head.append(f"{c['degraded']} degraded", style=AMBER)
    head.append(" · ")
    head.append(f"{c['error']} error", style=RED)
    head.append(f" · {c['idle']} idle")
    return stack(head, panel(t, "F6 AGENTS", ag),
                 Text(ag.get("error_detail", ""), style=RED),
                 keys("j/k", "move", "r", "refresh", "[ ]", "layout"))


def v_1v(snap, ui):
    ag = {it[0]: it for it in snap["agents"]["items"]}

    def node(name, short):
        it = ag.get(name)
        ic, col = ST.get(it[2], ("•", FG)) if it else ("·", DIM)
        return panel(Text(f"{ic} {it[3] if it else '—'}", style=col), short)

    cols = [("DATA", ["ChainIngestAgent", "IBSyncAgent"]), ("RESEARCH", ["RegimeClassifier", "SignalDiscoveryAgent",
                                                                       "OptimizerAgent"]),
            ("STRATEGY", ["ScannerAgent", "ZeroDTEAgent", "LEAPSAgent"]), ("EXEC", ["MonitorAgent"]),
            ("OPS", ["DatabaseAgent", "SupabaseSync", "TaxAgent", "TreasuryAgent"])]
    g = grid(*([1] * len(cols)))
    g.add_row(*[panel(stack(*[node(n, n.replace("Agent", "")) for n in names]), title) for title, names in cols])
    flow = Text("DATA ──▶ RESEARCH ──▶ STRATEGY ──▶ EXEC ──▶ OPS", style=DIM)
    slow = [n for n, it in ag.items() if it[2] in ("degraded", "error")]
    warn = Text(("upstream issues: " + ", ".join(slow)) if slow else "no upstream issues", style=AMBER if slow else GREEN)
    return stack(panel(stack(flow, g), "F6 AGENTS · pipeline map", snap["agents"]), warn, keys("[ ]", "layout"))


def v_1w(snap, ui):
    items = snap["agents"]["items"]
    groups = {}
    for it in items:
        groups.setdefault(it[1], []).append(it)
    g = grid(*([1] * max(1, len(groups))))
    tiles = []
    for grp, its in groups.items():
        t = Text()
        for name, _, st, last, dur, *_ in its:
            ic, col = ST.get(st, ("•", FG))
            t.append(f"{ic} ", style=col)
            t.append(f"{name.replace('Agent', ''):<14} {dur}\n")
        tiles.append(panel(t, f"{grp.upper()}  {len(its)}"))
    g.add_row(*tiles)
    ev = table("TIME", "EVENT")
    for tm, agent, msg in snap["log"]["items"][:6]:
        ev.add_row(tm, f"{agent}  {msg}")
    return stack(panel(g, "F6 AGENTS", snap["agents"]), panel(ev, "EVENTS", snap["log"]), keys("[ ]", "layout"))


def v_1x(snap, ui):
    items = snap["agents"]["items"]
    t = table("AGENT", "09    10    11    12    13    14    15    16")
    for name, grp, st, last, dur, nxt, runs, err, note in items:
        ic, col = ST.get(st, ("•", FG))
        h = last[:2] if last[:2].isdigit() else None
        line = ""
        for hr in range(9, 17):
            line += ("▪" if h and int(h) >= hr else "·") + "     "
        if st == "error":
            line = line.rstrip() + "  ✖"
        t.add_row(Text(name, style=col), Text(line, style=col))
    return stack(panel(t, "F6 AGENTS · today's timeline  (▪ ran · scheduled · ✖ failed)", snap["agents"]),
                 keys("[ ]", "layout"))


# ═════════════════════════ F7 TAX & MARGIN ═════════════════════════

def _tax_text(tx):
    t = Text()
    t.append("YTD gains        ")
    t.append_text(signed(tx.get("ytd_gains")))
    t.append("\nYTD losses       ")
    t.append_text(signed(tx.get("ytd_losses")))
    t.append("\nNet              ")
    t.append_text(signed(tx.get("ytd_net")))
    t.append("\n1256 (60/40)     ")
    t.append_text(signed(tx.get("gains_1256")))
    t.append("\nEquity options   ")
    t.append_text(signed(tx.get("gains_equity")))
    t.append(f"\n\nEst. tax         ")
    t.append(money(tx.get("total_tax_est")), style="bold")
    t.append(f"  ({num(tx.get('effective_rate'), '{:.1f}')}% eff.)")
    if tx.get("spx_savings_potential"):
        t.append(f"\nIf SPX not SPY:  save ~{money(tx.get('spx_savings_potential'))}", style=GREEN)
    if tx.get("wash"):
        t.append(f"\nWash sales flagged {tx['wash']}", style=RED)
    return t


def v_1y(snap, ui):
    tx, mg = snap["tax"], snap["margin"]
    m = Text(f"type {mg.get('margin_type')}   status ")
    m.append(str(mg.get("status")), style=GREEN if mg.get("status") == "OK" else RED)
    m.append(f"\nmargin        {money(mg.get('total_margin'))}\nused  {num(mg.get('utilization_pct'), '{:.0f}')}%   ")
    m.append_text(bar((mg.get("utilization_pct") or 0) / 100, 20, style=RED if (mg.get("utilization_pct") or 0) > 55
                      else FG))
    m.append(f"\navailable BP  {money(mg.get('available_bp'))}\n\nSTRESS\n")
    for lab, used, free in mg.get("stress", []):
        m.append(f"  {lab:<17} used {used:>3}%  ", style=RED if used > 75 else AMBER if used > 55 else FG)
        m.append(("call" if used > 75 else "near" if used > 55 else "ok") + "\n",
                 style=RED if used > 75 else AMBER if used > 55 else GREEN)
    m.append("\nBY POSITION\n")
    top = max((v for _, v in mg.get("by_pos", [])), default=1) or 1
    for lab, v in mg.get("by_pos", []):
        m.append(f"  {lab:<14}{v:>9,.0f}  ")
        m.append_text(bar(v / top, 12))
        m.append("\n")
    g = grid(1, 1)
    g.add_row(panel(_tax_text(tx), "REALIZED YTD  (TaxAgent.summary)", tx), panel(m, "MARGIN  (MarginAgent.status)", mg))
    return stack(g, keys("[ ]", "layout"))


def v_1z(snap, ui):
    a, mg, tx = snap["account"], snap["margin"], snap["tax"]
    nav = a.get("nav") or 0
    t = Text("BUYING POWER WATERFALL\n\n")
    rows = [("NAV", nav)] + [(f"− {k}", v) for k, v in mg.get("by_pos", [])]
    reserve = nav * 0.20
    rows.append(("− reserve 20%", reserve))
    free = nav - sum(v for _, v in mg.get("by_pos", [])) - reserve
    rows.append(("= FREE BP", free))
    for lab, v in rows:
        t.append(f"  {lab:<16}{v:>11,.0f}  ")
        t.append_text(bar(abs(v) / (nav or 1), 50, style=GREEN if lab.startswith("=") else FG))
        t.append("\n")
    t.append("\nSTRESS LADDER            used   free BP   status\n")
    for lab, used, fb in mg.get("stress", []):
        st = RED if used > 75 else AMBER if used > 55 else FG
        t.append(f"  {lab:<22}{used:>4}%  {fb:>9,.0f}   ", style=st)
        t.append(("margin call" if used > 75 else "near limit" if used > 55 else "ok") + "\n", style=st)
    foot = Text(f"tax YTD net ")
    foot.append_text(signed(tx.get("ytd_net")))
    foot.append(f" · est. {money(tx.get('total_tax_est'))}")
    return stack(panel(t, "F7 MARGIN", mg), foot, keys("[ ]", "layout"))


# ═════════════════════════ F8 TREASURY ═════════════════════════

def v_1aa(snap, ui):
    tr = snap["treasury"]
    left = Text(f"idle cash      {money(tr.get('idle_cash'))}\nmin reserve    {money(tr.get('min_reserve'))}\n"
                f"upcoming needs {money(tr.get('upcoming_needs'))}\nT-bills        {money(tr.get('tbill_allocation'))}\n\n"
                f"yield/yr  ~")
    left.append(money(tr.get("annual_yield")), style=GREEN)
    left.append(f"\nmonthly   ~{money(tr.get('monthly_yield'))}\nrate      {num((tr.get('yield_rate') or 0) * 100, '{:.2f}')}%")
    lad = table("MATURES", ("FACE", "right"), ("YIELD", "right"), ("DAYS", "right"), "")
    ladder = tr.get("ladder", [])
    top = max((r.get("days") or 0 for r in ladder), default=1) or 1
    for r in ladder:
        lad.add_row(r.get("maturity_date"), f"{r.get('amount', 0):,.0f}",
                    f"{r['yield']:.2f}%" if r.get("yield") else "—", str(r.get("days", "—")),
                    bar((r.get("days") or 0) / top, 16))
    g = grid(2, 3)
    g.add_row(panel(left, "CASH  (TreasuryAgent)", tr), panel(lad, f"LADDER  {len(ladder)} rungs"))
    return stack(g, keys("[ ]", "layout"))


def v_1ab(snap, ui):
    tr = snap["treasury"]
    t = table("TIER", ("TARGET", "right"), ("ACTUAL", "right"), ("$", "right"), "DRIFT")
    for name, tgt, act, amt in tr.get("tiers", []):
        drift = gauge(None if tgt is None else (act - tgt) / max(tgt, 1), -1, 1, 11)
        t.add_row(name, "—" if tgt is None else f"{tgt}%", f"{act:.1f}%", f"{amt:,.0f}", drift)
    strip = Text()
    for name, tgt, act, amt in tr.get("tiers", []):
        strip.append("█" * max(1, int(act)), style=[GREEN, BLUE, AMBER, RED, FG, DIM, GREEN][len(strip) % 7])
    return stack(panel(strip, f"F8 CAPITAL  {money(snap['account'].get('nav'))}", tr), panel(t, "TIERS"),
                 keys("[ ]", "layout"))


# ═════════════════════════ F9 DATA ═════════════════════════

def v_1ac(snap, ui):
    cat = snap["catalog"]
    t = table("SERIES", "2005 ─── 2010 ─── 2015 ─── 2020 ─── 2025", ("ROWS", "right"), "QUAL", "")
    sel = _sel(ui, len(cat.get("series", [])))
    for i, (name, y0, y1, rows, q, note) in enumerate(cat.get("series", [])):
        line = "".join(("▓" if y0 <= y <= y1 else " ") * 2 for y in range(2005, 2027))
        t.add_row(name, Text(line, style=GREEN if q == "A" else AMBER), f"{rows:,}",
                  Text(q, style=GREEN if q == "A" else AMBER), Text(note, style=AMBER),
                  style=SEL if i == sel else None)
    return stack(panel(t, f"F9 DATA  catalog  {cat.get('total', '—')} series · {cat.get('size', '')}", cat),
                 keys("j/k", "row", "[ ]", "layout"))


def v_1ad(snap, ui):
    r = snap["research"]
    tk = r.get("tickers", [])
    t = table("", *[(x, "right") for x in tk])
    for name, row in zip(tk, r.get("corr", [])):
        t.add_row(name, *[Text(f"{v:+.2f}", style=RED if v < 0 else GREEN if v > .7 else FG) for v in row])
    q = Text("agent    ▸ Research\naction   ▸ correlation\n"
             f"tickers  {','.join(tk)}\nwindow   252\n\n", style=FG)
    q.append("python -m apex_sharpe research   writes the cache this pane reads", style=DIM)
    g = grid(1, 2)
    g.add_row(panel(q, "QUERY"), panel(t, "CORRELATION 252d", r))
    return stack(g, keys("[ ]", "layout"))


# ═════════════════════════ F10 REGIME ═════════════════════════

PERMS = {  # structure → allowed per regime (FEAR NERVOUS FLAT COMPLACENT GREED)
    "Iron condor": "◐●●●◐", "0DTE directional": "●◐✗◐●", "LEAPS add": "✗◐●●◐",
    "Broken-wing fly": "◐●●●✗", "Call ratio": "✗◐●●●", "New risk": "◐●●●◐",
}


def v_1ae(snap, ui):
    rg = snap["regime"]
    cur = rg.get("regime")
    strip = Text("  ")
    for r in REGIMES:
        strip.append(f"{'▸' + r + '◂' if r == cur else r}   ", style="bold" if r == cur else DIM)
    strip.append("\n  ")
    for r in REGIMES:
        sc = (rg.get("scores") or {}).get(r, 0)
        strip.append_text(bar(sc, len(r) + 2, style=GREEN if r == cur else DIM))
        strip.append("  ")
    strip.append(f"\n\n   conf {num(rg.get('confidence'), '{:.2f}')}  ·  direction {rg.get('direction', '—')}"
                 f"  ·  since {rg.get('since', '—')}\n\n   INPUTS\n")
    for name, v, pct in rg.get("metrics", []):
        strip.append(f"   {name:<12}{num(v, '{:+.3f}'):>8}  ")
        strip.append_text(bar(pct, 10))
        strip.append("\n")
    perm = table("", *[(r[:4], "center") for r in REGIMES])
    for k, s in PERMS.items():
        perm.add_row(k, *[Text(ch, style=GREEN if ch == "●" else AMBER if ch == "◐" else RED) for ch in s])
    g = grid(1, 1)
    g.add_row(panel(strip, "NOW  (VolSurfaceRegimeClassifier)", rg),
              panel(stack(perm, Text("\n● on  ◐ reduced size  ✗ blocked", style=DIM),
                          Text("illustrative gate — edit PERMS in views.py to match your rules", style=DIM)),
                    "WHAT'S ALLOWED"))
    hist = Text()
    colors = {"F": RED, "N": AMBER, "L": BLUE, "C": GREEN, "G": "magenta"}
    for ch in rg.get("history", ""):
        hist.append(ch, style=colors.get(ch, DIM))
    return stack(g, panel(hist, "HISTORY  F FEAR · N NERVOUS · L FLAT · C COMPLACENT · G GREED"),
                 keys("[ ]", "layout"))


def v_1af(snap, ui):
    rg = snap["regime"]
    t = table("", *[(r[:4], "right") for r in REGIMES])
    for r, row in zip(REGIMES, rg.get("transitions", [])):
        t.add_row(r, *[Text(f"{v:.2f}", style="bold" if v == max(row) else DIM if v < .1 else FG) for v in row])
    p = table("REGIME", ("DAYS", "right"), ("P&L", "right"), ("/DAY", "right"))
    for r, d, pnl in rg.get("pnl_by", []):
        p.add_row(r, str(d), signed(pnl), signed(pnl / d if d else None))
    g = grid(1, 1)
    g.add_row(panel(t, "TRANSITIONS (row → col, next 5d)", rg), panel(p, "P&L BY REGIME"))
    return stack(g, keys("[ ]", "layout"))


# ═════════════════════════ F11 MACROS ═════════════════════════

def v_1ag(snap, ui):
    from .keymap import ACTIONS
    deck = Text()
    by = {a.deck: a for a in ACTIONS if a.deck is not None}
    for row in range(3):
        for k in range(row * 5, row * 5 + 5):
            a = by.get(k)
            lab = (a.label.split("\n")[0] if a else "")[:6]
            deck.append(f"[{lab:^6}]", style=RED if a and a.destructive else BLUE if a and a.tile else FG)
        deck.append("\n")
    km = table("ID", "CHORD", "SOCKET VERB", "")
    for a in ACTIONS:
        if a.chord:
            km.add_row(a.id, a.chord, a.verb, Text("⚠" if a.destructive else "", style=RED))
    g = grid(1, 2)
    g.add_row(panel(deck, "STREAM DECK  live tiles"), panel(km, "KEYMAP  apex_sharpe/tui/keymap.py"))
    log = table("TIME", "SRC", "VERB", "", "MSG")
    for e in ui.get("cmdlog", [])[:8]:
        log.add_row(e["t"], e["src"], e["verb"], Text("ok" if e["ok"] else "ERR", style=GREEN if e["ok"] else RED),
                    e.get("msg", ""))
    return stack(Text(f"F11 MACROS  socket {ui.get('sock', '~/.apex/cmd.sock')} ● listening", style="bold"), g,
                 panel(log, "LAST COMMANDS"), keys("python -m apex_sharpe keymap --xkeys", "X-keys table"))


# ═════════════════════════ registry ═════════════════════════

SCREENS = {
    "portfolio": ("F1 PORTFOLIO", [("1a", "F-key tabs · KPI strip", v_1a), ("1b", "sidebar · table-first", v_1b),
                                   ("1c", "tmux panes · log tail", v_1c), ("1d", "command palette", v_1d)]),
    "scan": ("F2 SCAN", [("1e", "ranked table", v_1e), ("1f", "IVR × skew heatmap", v_1f),
                         ("1g", "funnel", v_1g), ("1h", "card carousel", v_1h)]),
    "positions": ("F3 POSITIONS", [("1i", "exit gauges", v_1i), ("1j", "kanban", v_1j),
                                   ("1k", "strike map", v_1k), ("1l", "alert inbox", v_1l)]),
    "zerodte": ("F4 0DTE", [("1m", "composite + components", v_1m), ("1n", "intraday chart", v_1n),
                            ("1o", "decision log", v_1o), ("1p", "live vs shadow", v_1p)]),
    "backtest": ("F5 BACKTEST", [("1q", "tearsheet", v_1q), ("1r", "parameter sweep", v_1r),
                                 ("1s", "compare", v_1s), ("1t", "trades", v_1t)]),
    "agents": ("F6 AGENTS", [("1u", "htop list", v_1u), ("1v", "pipeline map", v_1v),
                             ("1w", "status wall", v_1w), ("1x", "timeline", v_1x)]),
    "tax": ("F7 TAX & MARGIN", [("1y", "ledger + margin", v_1y), ("1z", "stress waterfall", v_1z)]),
    "treasury": ("F8 TREASURY", [("1aa", "T-bill ladder", v_1aa), ("1ab", "capital tiers", v_1ab)]),
    "data": ("F9 DATA", [("1ac", "coverage grid", v_1ac), ("1ad", "research workbench", v_1ad)]),
    "regime": ("F10 REGIME", [("1ae", "regime + permissions", v_1ae), ("1af", "transitions", v_1af)]),
    "macros": ("F11 MACROS", [("1ag", "keymap + live echo", v_1ag)]),
}


def list_len(screen, layout_id, snap, ui):
    """How many selectable rows the current layout has (for j/k bounds)."""
    if screen == "portfolio":
        return len(palette_matches(ui.get("palette"))) if layout_id == "1d" else len(_positions(snap))
    if screen == "scan":
        return len(_cands(snap))
    if screen == "positions":
        if layout_id == "1j":
            return 0
        if layout_id == "1l":
            return len(snap["alerts"]["items"])
        if layout_id == "1k":
            return len([p for p in _positions(snap) if p.get("shorts")])
        return len(_positions(snap))
    if screen == "zerodte":
        return len(snap["zerodte"].get("decisions", []))
    if screen == "backtest":
        return len(snap["backtest"].get("trades", []))
    if screen == "agents":
        return len(snap["agents"]["items"])
    if screen == "data":
        return len(snap["catalog"].get("series", []))
    return 0
