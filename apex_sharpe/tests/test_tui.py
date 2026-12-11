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
    msg = _close_combo(ib, p["legs"])
    legs = [(l.conId, l.action) for l in placed["c"].comboLegs]
    assert legs == [(1, "SELL"), (2, "BUY"), (3, "BUY"), (4, "SELL")]
    assert placed["o"].action == "BUY" and float(placed["o"].totalQuantity) == 3 and float(placed["o"].lmtPrice) == 0.6
    assert "net debit" in msg
