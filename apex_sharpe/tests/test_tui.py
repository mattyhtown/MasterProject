"""Operator console: every layout renders, IB grouping + close orders are built correctly."""
import asyncio
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

textual = pytest.importorskip("textual")


@pytest.fixture(autouse=True)
def _apex_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("APEX_DIR", str(tmp_path))
    import importlib
    from apex_sharpe.tui import cmd_server, feeds, app
    for m in (cmd_server, feeds, app):
        importlib.reload(m)
    yield


def test_every_layout_renders():
    from apex_sharpe.tui import views
    from apex_sharpe.tui.app import ApexApp

    async def go():
        app = ApexApp(sample_only=True)
        async with app.run_test(size=(140, 48)) as pilot:
            await pilot.pause(0.2)
            for i, name in enumerate(views.SCREENS):
                await pilot.press(f"f{i + 1}")
                await pilot.pause(0.02)
                assert app.screen_name == name
                for _ in views.SCREENS[name][1]:
                    await pilot.press("j", "k", "escape")
                    assert "failed:" not in str(app.query_one("#view").render())
                    await pilot.press("right_square_bracket")
            res = await app.server.dispatch("screen scan", [], False, "test")
            assert res["ok"] and app.screen_name == "scan"
            # destructive verbs stage first, then refuse on sample data
            assert (await app.server.dispatch("pos close", [], False, "test"))["staged"]

    asyncio.run(go())


def _opt(cid, sym, k, r, e):
    return NS(conId=cid, symbol=sym, secType="OPT", lastTradeDateOrContractMonth=e, strike=k, right=r,
              multiplier="100", exchange="", primaryExchange="", localSymbol=f"{sym}{k}{r}")


class _T:
    def __init__(self, px, g=None):
        self.last, self.close, self.modelGreeks, self.bid, self.ask = px, px * .99, g, px - .02, px + .02

    def marketPrice(self):
        return self.last


def _fake_ib():
    exp = (date.today() + timedelta(days=16)).strftime("%Y%m%d")
    it = lambda c, pos, avg, mkt, u: NS(contract=c, position=pos, averageCost=avg, marketPrice=mkt, unrealizedPNL=u)
    port = [it(_opt(1, "SPY", 540, "P", exp), 3, 40, .20, -60), it(_opt(2, "SPY", 545, "P", exp), -3, 95, .45, 150),
            it(_opt(3, "SPY", 580, "C", exp), -3, 105, .50, 165), it(_opt(4, "SPY", 585, "C", exp), 3, 38, .15, -69)]
    px = {1: .20, 2: .45, 3: .50, 4: .15}
    placed = {}

    class IB:
        def portfolio(self, acct=None):
            return port

        def reqMktData(self, c, *a):
            return _T(px[c.conId], NS(delta=.1, gamma=.01, theta=-.05, vega=.1, impliedVol=.18))

        def qualifyContracts(self, *cs):
            for c in cs:
                c.symbol, c.localSymbol = "SPY", f"SPY{c.conId}"
            return cs

        def reqTickers(self, *cs):
            return [_T(px[c.conId]) for c in cs]

        def placeOrder(self, c, o):
            placed.update(c=c, o=o)
            return NS(orderStatus=NS(status="PreSubmitted"))

        def sleep(self, s):
            pass

        def reqAllOpenOrders(self):
            placed["asked_all"] = True
            return []

        def openTrades(self):
            return placed.get("open", [])

    return IB(), placed


def test_ib_structures_and_close_order():
    from apex_sharpe.config import load_config
    from apex_sharpe.tui.app import _close_combo
    from apex_sharpe.tui.feeds import IBFeed, Shared
    ib, placed = _fake_ib()
    f = IBFeed(Shared(), load_config())
    f.ib, f.account = ib, "DU1"
    f._und = {"SPY": _T(562.0)}
    items, greeks = f._structures(ib)
    assert len(items) == 1
    p = items[0]
    assert p["strat"] == "IC" and p["qty"] == -3 and p["shorts"] == [545, 580]
    assert abs(p["cost"] - 1.22) < 1e-9 and abs(p["mark"] - 0.60) < 1e-9
    assert p["stage"] == "EXIT READY"            # 51% of credit captured ≥ 50% target
    msg = _close_combo(ib, p["legs"], "DU1")
    assert placed["o"].account == "DU1"
    legs = [(l.conId, l.action) for l in placed["c"].comboLegs]
    assert legs == [(1, "SELL"), (2, "BUY"), (3, "BUY"), (4, "SELL")]
    assert placed["o"].action == "BUY" and float(placed["o"].totalQuantity) == 3 and float(placed["o"].lmtPrice) == 0.6
    assert "net debit" in msg


def test_close_guards():
    from apex_sharpe.tui.app import _close_combo
    ib, placed = _fake_ib()
    # one long leg goes out as a plain SELL, not a combo
    _close_combo(ib, [dict(conId=1, qty=2, strike=540, right="P")])
    assert placed["o"].action == "SELL" and float(placed["o"].totalQuantity) == 2
    assert not getattr(placed["c"], "comboLegs", None)
    # unequal legs keep exact ratios
    _close_combo(ib, [dict(conId=2, qty=-2, strike=545, right="P"), dict(conId=1, qty=3, strike=540, right="P")])
    assert [(l.ratio, l.action) for l in placed["c"].comboLegs] == [(2, "BUY"), (3, "SELL")]
    assert float(placed["o"].totalQuantity) == 1
    # a working order on the same contracts blocks a second close
    placed["open"] = [NS(contract=NS(conId=1, comboLegs=[]), isDone=lambda: False,
                         orderStatus=NS(status="Submitted"))]
    with pytest.raises(RuntimeError):
        _close_combo(ib, [dict(conId=1, qty=2, strike=540, right="P")])


def test_trading_never_autodetects_across_paper_and_live():
    from apex_sharpe.config import load_config
    from apex_sharpe.tui.feeds import PORTS, IBFeed, Shared
    cfg = load_config()
    assert IBFeed(Shared(), cfg).ports == PORTS                       # read-only: first that answers
    trading = IBFeed(Shared(), cfg, readonly=False).ports
    assert trading == ([4002, 7497] if cfg.ib.paper else [4001, 7496])


def test_confirm_is_bound_to_target_and_not_a_duplicate():
    import apex_sharpe.tui.cmd_server as cs

    async def go():
        target = {"id": "A"}
        calls = []

        async def handler(verb, args, src):
            calls.append(verb)
            return {"ok": True, "msg": "done"}

        srv = cs.CommandServer(handler, lambda verb: target["id"])
        assert (await srv.dispatch("pos close", [], False, "t"))["staged"]
        assert (await srv.dispatch("pos close", [], False, "t"))["staged"]     # duplicate delivery
        await asyncio.sleep(cs.MIN_CONFIRM_GAP + 0.05)
        target["id"] = "B"
        assert (await srv.dispatch("pos close", [], False, "t"))["staged"]     # selection moved
        await asyncio.sleep(cs.MIN_CONFIRM_GAP + 0.05)
        assert (await srv.dispatch("pos close", [], False, "t"))["msg"] == "done"
        assert calls == ["pos close"]

    asyncio.run(go())


def test_review_round_three():
    from apex_sharpe.tui.app import _close_combo, _leg_tick
    from apex_sharpe.tui.feeds import _capital, _check_mode, _is_paper
    # the account id decides paper/live; a live account on a paper port is refused, and the reverse
    assert _is_paper("U123", 4002) is False and _is_paper("DU1", 4001) is True
    _check_mode("DU1", 4002, True)
    _check_mode("U123", 4001, False)
    for acct, port, cfg in (("U123", 4002, True), ("DU1", 4001, True), ("DU1", 4002, False), ("", 4002, True)):
        with pytest.raises(RuntimeError):
            _check_mode(acct, port, cfg)
    # the close guard asks for every client's working orders
    ib, placed = _fake_ib()
    _close_combo(ib, [dict(conId=1, qty=2, strike=540, right="P")])
    assert placed["asked_all"]
    # index single legs: nickels under $3, dimes from $3; XSP pennies
    assert _leg_tick(ib, NS(symbol="SPX", exchange="CBOE"), 2.4) == 0.05
    assert _leg_tick(ib, NS(symbol="SPX", exchange="CBOE"), 3.0) == 0.10
    assert _leg_tick(ib, NS(symbol="XSP", exchange="CBOE"), 5.0) == 0.01
    leg = lambda q, k, r: dict(conId=0, qty=q, strike=k, right=r)
    # iron condor, 5-wide, 1.22 credit x3: (5 - 1.22) x 100 x 3
    ic = dict(strat="IC", qty=-3, cost=1.22, legs=[leg(3, 540, "P"), leg(-3, 545, "P"), leg(-3, 580, "C"), leg(3, 585, "C")])
    assert abs(_capital(ic) - 1134) < 1e-6
    # broken-wing put fly 115/105/90 for a 1.00 credit: far wing minus near wing, less the credit
    bwb = dict(strat="BWB", qty=-1, cost=1.0, legs=[leg(1, 115, "P"), leg(-2, 105, "P"), leg(1, 90, "P")])
    assert abs(_capital(bwb) - 400) < 1e-6
    # debit vertical risks the premium paid, not the width
    dv = dict(strat="VERT", qty=2, cost=1.5, legs=[leg(2, 100, "C"), leg(-2, 105, "C")])
    assert abs(_capital(dv) - 300) < 1e-6


def test_review_round_four():
    import apex_sharpe.tui.cmd_server as cs
    from apex_sharpe.tui import views
    from apex_sharpe.tui.app import ApexApp
    from apex_sharpe.tui.feeds import IBFeed, Shared
    # a zero-quantity row left by an intraday close is not a position
    ib, _ = _fake_ib()
    exp = (date.today() + timedelta(days=30)).strftime("%Y%m%d")
    ib.portfolio = lambda acct=None, _p=ib.portfolio(): _p + [NS(contract=_opt(9, "QQQ", 400, "P", exp), position=0,
                                                              averageCost=0, marketPrice=1.0, unrealizedPNL=0)]
    f = IBFeed(Shared(), None)
    f.ib, f.account, f._und = ib, "DU1", {"SPY": _T(562.0)}
    assert [p["sym"] for p in f._structures(ib)[0]] == ["SPY"]
    # IB's -1 "no quote" is not a price
    assert IBFeed._px(NS(last=-1.0, marketPrice=lambda: -1.0, close=float("nan"))) is None
    # 0 DTE sorts first within a stage, not last
    assert views._urgency({"stage": "WATCH", "dte": 0}) < views._urgency({"stage": "WATCH", "dte": 30})

    async def go():
        # "yes" must be the JSON boolean; the string "false" does not skip the confirm
        calls = []

        async def handler(verb, args, src):
            calls.append(verb)
            return {"ok": True, "msg": "done"}
        srv = cs.CommandServer(handler)
        await srv.start()
        import json as _j
        r, w = await asyncio.open_unix_connection(str(cs.CMD_SOCK))
        w.write((_j.dumps({"verb": "halt", "yes": "false"}) + "\n").encode())
        await w.drain()
        res = _j.loads(await r.readline())
        w.close()
        await srv.stop()
        assert res.get("staged") and not calls
        # a close that names a symbol refuses when another row is selected
        app = ApexApp(sample_only=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            await app.handle_verb("screen positions", [], "t")
            p = app.selected_position()
            if p:
                res = await app.handle_verb("pos close", ["ZZZZ"], "t")
                assert res["ok"] is False and "nothing sent" in res["msg"]
    asyncio.run(go())


def test_same_expiry_strategies_split_by_positions_file(tmp_path):
    import json
    from apex_sharpe.tui.app import _close_combo
    from apex_sharpe.tui.feeds import IBFeed, Shared
    exp = (date.today() + timedelta(days=30)).strftime("%Y%m%d")
    iso = f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
    it = lambda cid, k, r, pos: NS(contract=_opt(cid, "SPY", k, r, exp), position=pos, averageCost=50.0,
                                   marketPrice=.4, unrealizedPNL=10.0 * abs(pos))
    # two put verticals in one expiry, plus one long call nothing explains
    port = [it(1, 540, "P", 2), it(2, 545, "P", -2), it(3, 520, "P", 1), it(4, 525, "P", -1), it(5, 600, "C", 1)]
    leg = lambda k, a: {"type": "PUT", "strike": k, "action": a, "ratio": 1}
    saved = [{"id": "A", "symbol": "SPY", "type": "BULL_PUT_SPREAD", "expiration": iso, "status": "OPEN", "qty": 2,
              "entry_date": "2026-12-01", "legs": [leg(540, "BUY"), leg(545, "SELL")]},
             {"id": "B", "symbol": "SPY", "type": "BULL_PUT_SPREAD", "expiration": iso, "status": "OPEN", "qty": 1,
              "entry_date": "2026-12-02", "legs": [leg(520, "BUY"), leg(525, "SELL")]},
             {"id": "C", "symbol": "SPY", "type": "IRON_CONDOR", "expiration": iso, "status": "CLOSED", "qty": 1,
              "legs": [leg(540, "BUY"), leg(545, "SELL")]}]
    path = tmp_path / "positions.json"
    path.write_text(json.dumps(saved))
    ib, placed = _fake_ib()
    ib.portfolio = lambda acct=None: port
    ib.reqMktData = lambda c, *a: _T(.4, NS(delta=.1, gamma=.01, theta=-.05, vega=.1, impliedVol=.18))
    ib.reqTickers = lambda *cs: [_T(.4) for c in cs]
    f = IBFeed(Shared(), NS(ib=None, monitor=None, state=NS(positions_path=str(path))))
    f.ib, f.account, f._und = ib, "DU1", {"SPY": _T(562.0)}
    items = {p["id"].split("-")[-1]: p for p in f._structures(ib)[0]}
    assert set(items) == {"A", "B", "rest"}
    assert items["A"]["strat"] == "VERT" and abs(items["A"]["qty"]) == 2 and items["A"]["shorts"] == [545]
    assert items["B"]["shorts"] == [525] and items["rest"]["longs"] == [600]
    assert abs(items["A"]["pnl"] - 40) < 1e-9 and abs(items["B"]["pnl"] - 20) < 1e-9
    # closing row B sends only B's two legs, one lot
    _close_combo(ib, items["B"]["legs"], "DU1")
    assert sorted(l.conId for l in placed["c"].comboLegs) == [3, 4] and float(placed["o"].totalQuantity) == 1
    # two saved strategies with the same id still get different row ids
    saved[1]["id"] = "A"
    path.write_text(json.dumps(saved))
    f._saved_at = None
    ids = [p["id"] for p in f._structures(ib)[0]]
    assert len(ids) == len(set(ids)) == 3
    saved[1]["id"] = "B"
    # a saved position IB does not fully hold is not carved out: one merged row, as before
    saved[1]["qty"] = 5
    path.write_text(json.dumps(saved))
    f._saved_at = None
    ids = [p["id"] for p in f._structures(ib)[0]]
    assert any(i.endswith("-A") for i in ids) and not any(i.endswith("-B") for i in ids)


def test_agents_honour_pause_and_halt(tmp_path, monkeypatch):
    from apex_sharpe.agents.executor import ExecutorAgent
    from apex_sharpe.agents.ib_executor import IBExecutorAgent
    from apex_sharpe.governance import halt
    monkeypatch.setenv("APEX_DIR", str(tmp_path))
    assert halt.block_reason() is None and halt.block_reason(zero_dte=True) is None
    (tmp_path / "0dte.paused").write_text("x")
    assert halt.block_reason() is None and "paused" in halt.block_reason(zero_dte=True)
    calls = []
    ib = NS(config=None, is_connected=True, place_combo_order=lambda *a, **k: calls.append(a))
    ex = IBExecutorAgent(ib)
    res = ex.run({"action": "open_directional", "trade": {}, "symbol": "SPX", "expiry": "2026-12-11", "spot": 1})
    assert not res.success and not calls                      # pause blocks the 0DTE/directional open
    (tmp_path / "HALT").write_text("x")
    assert "HALT" in halt.block_reason()
    assert not ex.run({"action": "open", "decisions": [{"x": 1}]}).success and not calls
    sim = ExecutorAgent().run({"decisions": [{"x": 1}]})
    assert not sim.success and sim.data["new_positions"] == []
    # a close is never blocked by the flags: it reaches the close path
    reached = []
    ex._run_close = lambda pos, why: reached.append(pos) or ex._result(success=True)
    assert ex.run({"action": "close", "position": {"id": 1}}).success and reached
    (tmp_path / "HALT").unlink()
    (tmp_path / "0dte.paused").unlink()
    assert halt.block_reason(zero_dte=True) is None


def test_review_round_five():
    from apex_sharpe.tui.app import _close_combo
    from apex_sharpe.tui.feeds import _capital, _detect
    ib, placed = _fake_ib()
    # the account no longer holds that size (or the sign flipped): nothing is sent
    for qty in (5, -2):
        with pytest.raises(RuntimeError):
            _close_combo(ib, [dict(conId=1, qty=qty, strike=540, right="P")])
    assert "o" not in placed
    # a call ratio (net short calls) is not defined risk: market value, not wing width
    leg = lambda q, k, r: dict(conId=0, qty=q, strike=k, right=r)
    ratio = dict(strat="OPT", qty=-1, cost=1.0, mark=2.5, shorts=[105], longs=[100],
                 legs=[leg(1, 100, "C"), leg(-2, 105, "C")])
    assert _capital(ratio) == 250
    # a mixed bundle expiring today is not one "0DTE" structure
    L = lambda k, r, pos: NS(contract=NS(right=r, strike=k), position=pos)
    assert _detect([L(1, "P", 1), L(2, "P", -1), L(3, "P", 1), L(4, "P", -1), L(5, "C", 1)], 0) == "OPT"
    assert _detect([L(1, "P", 1), L(2, "P", -1)], 0) == "0DTE"
