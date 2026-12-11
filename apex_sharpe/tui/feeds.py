"""Live data for the console.

Two background threads fill one snapshot dict (same shape as sample.SAMPLE):

  IBFeed     ib_async on its own event loop. Auto-detects IB Gateway / TWS on ports
             4001 → 4002 → 7496 → 7497 (or APEX_IB_PORT). Account, P&L, portfolio
             structures with live marks + model greeks, SPX/VIX, SPX 5-min bars,
             252d correlations. Connects read-only unless trading is enabled.
  AgentFeed  the repo's own agents: TaxAgent, MarginAgent, TreasuryAgent,
             VolSurfaceRegimeClassifier (ORATS), ScannerAgent (ORATS), DataCatalogAgent,
             AgentManager, plus the 0DTE signal log and positions.json.

Anything neither feed can produce stays on sample data with src="SAMPLE".
"""
import json
import math
import os
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .cmd_server import APEX_DIR
from .sample import REGIMES, sample_snapshot

PORTS = [4001, 4002, 7496, 7497]
NAV_HISTORY = APEX_DIR / "nav_history.json"
REGIME_HISTORY = APEX_DIR / "regime_history.json"
AGENT_RUNS = APEX_DIR / "agent_runs.json"
BACKTEST_FILE = APEX_DIR / "backtest.json"
SHADOW_FILE = APEX_DIR / "shadow_0dte.json"
PAUSE_FLAG = APEX_DIR / "0dte.paused"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def ensure_dir() -> Path:
    """~/.apex is private to the console user: sockets and state files live there."""
    APEX_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(APEX_DIR, 0o700)
    except OSError:
        pass
    return APEX_DIR


def _write_json(p: Path, obj) -> bool:
    """Atomic write through a unique temp file (never follows a planted symlink). True on success."""
    import tempfile
    try:
        ensure_dir() if p.parent == APEX_DIR else p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=p.name + ".", suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(obj, default=str))
        os.replace(tmp, p)
        return True
    except Exception:
        return False


def write_flag(p: Path, text: str) -> bool:
    """Create/replace a flag file without following symlinks."""
    return _write_json(p, text)


def _ok(x) -> Optional[float]:
    """IB returns NaN for missing values."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else x


def _exp_label(yyyymmdd: str) -> str:
    try:
        d = datetime.strptime(yyyymmdd[:8], "%Y%m%d").date()
        return f"{MONTHS[d.month - 1]}{d.day:02d}" + (f"'{d.year % 100}" if d.year != date.today().year else "")
    except ValueError:
        return yyyymmdd


def _dte(yyyymmdd: str) -> Optional[int]:
    try:
        return (datetime.strptime(yyyymmdd[:8], "%Y%m%d").date() - date.today()).days
    except ValueError:
        return None


def ny_now() -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return datetime.now()


def to_close() -> str:
    n = ny_now()
    close = n.replace(hour=16, minute=0, second=0, microsecond=0)
    if n.weekday() >= 5 or n >= close or n.hour < 9 or (n.hour == 9 and n.minute < 30):
        return "closed"
    m = int((close - n).total_seconds() // 60)
    return f"{m // 60}h{m % 60:02d}"


class Shared:
    """Thread-safe store the feeds write into and the app reads from."""

    def __init__(self):
        self._lock = threading.Lock()
        self.sections: Dict[str, Any] = {}
        self.conn = {"ib": "connecting…", "ib_ok": False, "orats": False, "mode": "—"}
        self.errors: List[str] = []
        self.events: List[tuple] = []
        self.version = 0

    def drop(self, *names):
        """Remove sections whose source is gone, so stale data can't be shown or acted on."""
        with self._lock:
            for n in names:
                self.sections.pop(n, None)
            self.version += 1

    def put(self, **sections):
        with self._lock:
            self.sections.update(sections)
            self.version += 1

    def set_conn(self, **kw):
        with self._lock:
            self.conn.update(kw)
            self.version += 1

    def error(self, where: str, exc: BaseException):
        with self._lock:
            self.errors.insert(0, f"{time.strftime('%H:%M:%S')} {where}: {type(exc).__name__}: {exc}")
            del self.errors[20:]
            self.version += 1

    def event(self, who: str, msg: str):
        with self._lock:
            self.events.insert(0, (time.strftime("%H:%M:%S"), who, msg))
            del self.events[50:]
            self.version += 1

    def snapshot(self) -> Dict[str, Any]:
        """Sample data for every section no feed has written; live sections replace sample ones whole,
        so a live section never shows a sample number under a live tag."""
        snap = sample_snapshot()
        with self._lock:
            for k, v in self.sections.items():
                snap[k] = json.loads(json.dumps(v, default=str)) if isinstance(v, (dict, list)) else v
            snap["conn"] = dict(self.conn)
            snap["errors"] = list(self.errors)
            events = list(self.events)
        snap["market"]["to_close"] = to_close()
        pos = snap["positions"]
        if pos.get("src") != "SAMPLE":
            items = [p for p in pos["items"] if p.get("alert")]
            lvl = {"EXIT READY": "ok", "WATCH": "warn", "CLOSING": "time"}
            snap["alerts"] = {"src": pos["src"], "resolved": [], "items": [
                {"level": lvl.get(p.get("stage"), "info"), "time": "", "pnl": p.get("pnl"),
                 "text": f"{p['sym']} {p['strat']} {p['exp']} {p['alert']}",
                 "detail": f"mark {p.get('mark') or 0:.2f} vs cost {p.get('cost') or 0:.2f} · rule {p.get('exit_rule')}",
                 "actions": "[ctrl+alt+c close]  [ctrl+alt+r roll]  [ctrl+alt+a ack]", "id": p.get("id"),
                 "ack_key": f"{p.get('id')}|{p.get('stage')}|{p.get('alert')}"}
                for p in sorted(items, key=lambda p: ["EXIT READY", "WATCH", "CLOSING"].index(p["stage"])
                                if p.get("stage") in ("EXIT READY", "WATCH", "CLOSING") else 9)]}
        if events or snap["conn"].get("ib_ok"):
            snap["log"] = {"src": "IB" if snap["conn"].get("ib_ok") else "FILE", "items": events}
        return snap


# ══════════════════════════════════ IB ══════════════════════════════════

class IBFeed(threading.Thread):
    def __init__(self, shared: Shared, config=None, interval: float = 5.0, readonly: bool = True):
        super().__init__(daemon=True, name="ib-feed")
        self.shared, self.config, self.interval, self.readonly = shared, config, interval, readonly
        ibcfg = getattr(config, "ib", None)
        self.host = os.environ.get("APEX_IB_HOST") or getattr(ibcfg, "host", "127.0.0.1")
        env_port = os.environ.get("APEX_IB_PORT")
        cfg_paper = getattr(ibcfg, "paper", True)
        if env_port:
            self.ports = [int(env_port)]
        elif readonly:
            self.ports = PORTS                     # read-only: first Gateway/TWS that answers
        else:
            # trading on: IBCfg.paper decides, so a paper config can never reach a live endpoint
            self.ports = [4002, 7497] if cfg_paper else [4001, 7496]
        self.cfg_paper = cfg_paper
        self.client_id = int(os.environ.get("APEX_TUI_CLIENT_ID", (getattr(ibcfg, "client_id", 1) or 1) + 50))
        self.account = getattr(ibcfg, "account_id", "") or ""
        self.monitor_cfg = getattr(config, "monitor", None)
        self.ib = None
        self.port = None
        self._halt = threading.Event()
        self._tickers: Dict[int, Any] = {}     # conId -> Ticker (option legs, underlyings)
        self._und: Dict[str, Any] = {}          # symbol -> Ticker
        self._pnl_req = False
        self._last_bars = 0.0
        self._last_corr = 0.0
        self._nav_intraday: List[float] = []
        self.requests: List = []                # (fn, args, reply_event, box) executed on the IB thread
        self._req_lock = threading.Lock()

    # -- lifecycle -------------------------------------------------------
    def stop(self):
        self._halt.set()

    def call(self, fn, *args, timeout: float = 30.0):
        """Run fn(ib, *args) on the IB thread and return its result (used for orders / cancels)."""
        ev, box = threading.Event(), {}
        with self._req_lock:
            self.requests.append((fn, args, ev, box))
        if not ev.wait(timeout):
            with self._req_lock:
                box["cancelled"] = True          # a timed-out request must never run later
                if "started" not in box:
                    raise TimeoutError("IB thread did not answer — request cancelled, nothing sent")
            ev.wait()                            # already running: wait for its real outcome
        if "exc" in box:
            raise box["exc"]
        return box.get("res")

    def run(self):
        import asyncio
        asyncio.set_event_loop(asyncio.new_event_loop())
        import logging
        for name in ("ib_async", "ib_async.client", "ib_async.wrapper", "ib_async.ib"):
            lg = logging.getLogger(name)
            lg.setLevel(logging.CRITICAL)   # ib_async logs to stderr, which would tear the TUI
            lg.propagate = False
        try:
            import ib_async  # noqa: F401
        except ImportError:
            self.shared.set_conn(ib="ib_async not installed — pip install ib_async", ib_ok=False)
            return
        while not self._halt.is_set():
            if not (self.ib and self.ib.isConnected()):
                if not self._connect():
                    self._halt.wait(15)
                    continue
            try:
                self._poll()
            except Exception as exc:
                self.shared.error("ib poll", exc)
            self._drain_requests()
            try:
                self.ib.sleep(self.interval)
            except Exception as exc:
                self.shared.error("ib sleep", exc)
                self._halt.wait(self.interval)
        if self.ib and self.ib.isConnected():
            self.ib.disconnect()

    def _drain_requests(self):
        with self._req_lock:
            reqs, self.requests = self.requests, []
        for fn, args, ev, box in reqs:
            with self._req_lock:
                if box.get("cancelled"):
                    continue
                box["started"] = True
            try:
                box["res"] = fn(self.ib, *args)
            except Exception as exc:
                box["exc"] = exc
            ev.set()

    def _connect(self) -> bool:
        from ib_async import IB
        for port in self.ports:
            ib = IB()
            try:
                self.shared.set_conn(ib=f"trying {self.host}:{port}…", ib_ok=False)
                ib.connect(self.host, port, clientId=self.client_id, timeout=4, readonly=self.readonly)
            except Exception:
                try:
                    ib.disconnect()
                except Exception:
                    pass
                continue
            try:
                accts = ib.managedAccounts()
                account = self.account or (accts[0] if accts else "")
                paper = _is_paper(account, port)
                if not self.readonly:
                    _check_mode(account, port, self.cfg_paper)
                # type 3: TWS returns live data where subscribed and delayed data otherwise
                ib.reqMarketDataType(3)
            except Exception as exc:
                self.shared.error("ib connect", exc)
                try:
                    ib.disconnect()
                except Exception:
                    pass
                continue
            self.ib, self.port, self.account = ib, port, account
            self._tickers, self._und, self._pnl_req = {}, {}, False
            self.shared.event("IBFeed", f"connected {self.host}:{port} account {self.account}")
            self.shared.set_conn(ib=f"{'IB Gateway' if port in (4001, 4002) else 'TWS'} {self.host}:{port} · "
                                    f"{self.account} · {'PAPER' if paper else 'LIVE'}"
                                    f"{' · read-only' if self.readonly else ''}",
                                 ib_ok=True, mode="PAPER" if paper else "LIVE", port=port, account=self.account)
            self._load_nav_history()
            return True
        self.shared.drop("positions", "account", "greeks", "market", "equity", "spx_bars")
        self.shared.set_conn(ib=f"no IB Gateway/TWS on {self.host}:{'/'.join(map(str, self.ports))}", ib_ok=False)
        return False

    # -- polling ---------------------------------------------------------
    def _poll(self):
        ib = self.ib
        acct = self._account(ib)
        structures, greeks = self._structures(ib)
        market = self._market(ib)
        sections = {"positions": {"src": "IB", "items": structures}, "greeks": greeks, "market": market}
        if acct:
            acct["theta"] = greeks.get("theta")
            sections["account"] = acct
            sections["equity"] = self._equity(acct.get("nav"))
        if time.time() - self._last_bars > 60:
            self._last_bars = time.time()
            bars = self._spx_bars(ib)
            if bars:
                sections["spx_bars"] = bars
        if time.time() - self._last_corr > 1800:
            self._last_corr = time.time()
            corr = self._correlations(ib)
            if corr:
                sections["research"] = corr
        self.shared.put(**sections)

    def _account(self, ib) -> Optional[Dict]:
        vals = {}
        for item in ib.accountSummary(self.account):
            if item.currency in ("USD", "BASE", "") and item.tag in (
                    "NetLiquidation", "TotalCashValue", "MaintMarginReq", "ExcessLiquidity", "BuyingPower",
                    "AvailableFunds", "InitMarginReq", "GrossPositionValue"):
                vals[item.tag] = _ok(item.value)
        nav = vals.get("NetLiquidation")
        if not nav:
            return None
        if not self._pnl_req:
            ib.reqPnL(self.account)
            self._pnl_req = True
        day = unreal = None
        for p in ib.pnl():
            day, unreal = _ok(p.dailyPnL), _ok(p.unrealizedPnL)
        maint = vals.get("MaintMarginReq") or 0
        return {"src": "IB", "nav": nav, "cash": vals.get("TotalCashValue"), "maint": maint,
                "excess_liq": vals.get("ExcessLiquidity"), "bp": vals.get("BuyingPower"),
                "available": vals.get("AvailableFunds"), "margin_used_pct": maint / nav * 100 if nav else None,
                "day_pnl": day, "day_pct": (day / (nav - day) * 100) if day is not None and nav else None,
                "unrealized": unreal}

    def _sub(self, ib, contract):
        """Subscribe once per conId; returns the live Ticker."""
        t = self._tickers.get(contract.conId)
        if t is None:
            if not contract.exchange:
                contract.exchange = "SMART" if contract.secType in ("STK", "OPT") else contract.primaryExchange
            if contract.secType == "OPT" and contract.symbol in ("SPX", "NDX", "RUT", "VIX", "XSP"):
                contract.exchange = "CBOE"
            t = ib.reqMktData(contract, "", False, False)
            self._tickers[contract.conId] = t
        return t

    def _underlying(self, ib, sym: str):
        t = self._und.get(sym)
        if t is None:
            from ib_async import Index, Stock
            c = Index(sym, "CBOE", "USD") if sym in ("SPX", "NDX", "VIX", "XSP") else \
                Index(sym, "RUSSELL", "USD") if sym == "RUT" else Stock(sym, "SMART", "USD")
            try:
                ib.qualifyContracts(c)
                t = ib.reqMktData(c, "", False, False)
            except Exception:
                t = False
            self._und[sym] = t
        return t or None

    @staticmethod
    def _px(t) -> Optional[float]:
        if t is None:
            return None
        for v in (t.last, t.marketPrice(), t.close):
            v = _ok(v)
            if v and v > 0:                       # IB sends -1 for "no quote"
                return v
        return None

    def _market(self, ib) -> Dict:
        out = {"src": "IB"}
        for sym in ("SPX", "VIX"):
            t = self._underlying(ib, sym)
            last, close = self._px(t), _ok(getattr(t, "close", None)) if t else None
            out[sym] = {"last": last, "close": close,
                        "chg": (last - close) if last and close else None,
                        "chg_pct": ((last / close - 1) * 100) if last and close else None}
        return out

    def _saved_open(self, sym: str, exp: str):
        """Open positions.json entries for one symbol and expiry (re-read only when the file changes)."""
        try:
            path = Path(self.config.state.positions_path)
            mtime = path.stat().st_mtime
            if getattr(self, "_saved_at", None) != mtime:
                self._saved, self._saved_at = json.loads(path.read_text()), mtime
        except Exception:
            self._saved, self._saved_at = [], None
        rows = [p for p in self._saved if isinstance(p, dict) and p.get("status", "OPEN") == "OPEN"
                and p.get("symbol") == sym and str(p.get("expiration", ""))[:10].replace("-", "") == exp[:8]]
        return sorted(rows, key=lambda p: (str(p.get("entry_date", "")), str(p.get("id", ""))))

    def _structures(self, ib):
        mult_default = 100.0
        groups: Dict[tuple, List] = {}
        stocks = []
        for it in ib.portfolio(self.account) if self.account else ib.portfolio():
            c = it.contract
            if not it.position:
                continue                          # closed today: IB still lists it at zero
            if c.secType in ("OPT", "FOP"):
                groups.setdefault((c.symbol, c.lastTradeDateOrContractMonth), []).append(it)
            elif c.secType == "STK":
                stocks.append(it)
        tot = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "beta_dollar": 0.0}
        prof_tgt = getattr(self.monitor_cfg, "profit_target_pct", 0.5)
        dte_exit = getattr(self.monitor_cfg, "dte_exit", 21)
        loss_exit = getattr(self.monitor_cfg, "loss_exit_pct", 1.0)
        out = []
        subgroups = [(sym, exp, sub, tag, saved) for (sym, exp), legs in groups.items()
                     for tag, saved, sub in _split(legs, self._saved_open(sym, exp))]
        for sym, exp, legs, tag, saved in subgroups:
            und = self._underlying(ib, sym)
            spot = self._px(und)
            d = g = th = v = 0.0
            iv_s = []
            cost = mark = pnl = 0.0
            shorts, longs, rights = [], [], set()
            no_mark = False
            base = min(abs(l.position) for l in legs) or 1
            for l in legs:
                c = l.contract
                mult = float(c.multiplier or mult_default)
                tk = self._sub(ib, c)
                mg = getattr(tk, "modelGreeks", None) if tk is not None else None
                if mg:
                    d += (_ok(mg.delta) or 0) * l.position
                    g += (_ok(mg.gamma) or 0) * l.position * mult
                    th += (_ok(mg.theta) or 0) * l.position * mult
                    v += (_ok(mg.vega) or 0) * l.position * mult
                    if _ok(mg.impliedVol):
                        iv_s.append(mg.impliedVol)
                cost += l.averageCost * l.position / mult / base
                if _ok(l.marketPrice) is None:
                    no_mark = True            # a missing leg price must not look like a cheap close
                mark += (_ok(l.marketPrice) or 0) * l.position / base
                pnl += _ok(l.unrealizedPNL) or 0
                (shorts if l.position < 0 else longs).append(c.strike)
                rights.add(c.right)
            dte = _dte(exp)
            strat = _detect(legs, dte)
            if strat == "OPT" and saved:          # the saved position says what this is
                strat = _short_type(saved.get("type", "")) or "OPT"
            credit = cost < 0
            pct = ((-cost) - (-mark)) / (-cost) if credit and cost and not no_mark else None
            iv = sum(iv_s) / len(iv_s) if iv_s else None
            sigma = None
            if spot and iv and shorts and dte is not None:
                sd = spot * iv * math.sqrt(max(dte, 0.5) / 365)
                sigma = min(abs(s - spot) for s in shorts) / sd if sd else None
            loss_frac = (pnl / (abs(cost) * base * 100)) if cost else 0
            if dte == 0:
                stage, alert = "CLOSING", "expires today"
            elif pct is not None and pct >= prof_tgt:
                stage, alert = "EXIT READY", f"reached {prof_tgt:.0%} profit target"
            elif (sigma is not None and sigma < 1.0) or loss_frac <= -loss_exit * 0.5:
                stage = "WATCH"
                alert = f"short strike {sigma:.1f}σ from spot" if sigma is not None and sigma < 1.0 else \
                    f"loss {loss_frac:.0%} of credit"
            elif dte is not None and dte <= dte_exit and credit:
                stage, alert = "EXIT READY", f"{dte} DTE ≤ {dte_exit} exit rule"
            else:
                stage, alert = "WORKING", None
            beta_dollar = d * 100 * (spot or 0) * 0.01
            for k, val in (("delta", d), ("gamma", g), ("theta", th), ("vega", v), ("beta_dollar", beta_dollar)):
                tot[k] += val
            strikes = "/".join(f"{s:g}" for s in sorted(set(shorts + longs)))
            if rights == {"P"}:
                strikes += "p"
            elif rights == {"C"}:
                strikes += "c"
            out.append(dict(id=f"{sym}-{exp}" + (f"-{tag}" if tag else ""), sym=sym, strat=strat, exp=_exp_label(exp), expiry=exp, dte=dte,
                            strikes=strikes, qty=-base if credit else base, cost=abs(cost),
                            mark=None if no_mark else abs(mark), pnl=pnl,
                            delta=d, gamma=g, theta=th, vega=v, pct_tgt=pct, sigma=sigma, spot=spot,
                            shorts=sorted(shorts), longs=sorted(longs), stage=stage, alert=alert,
                            exit_rule=f"{prof_tgt:.0%} / {dte_exit} DTE" if credit else "manual",
                            legs=[dict(conId=l.contract.conId, qty=l.position, strike=l.contract.strike,
                                       right=l.contract.right) for l in legs]))
        for it in stocks:
            c = it.contract
            px = _ok(it.marketPrice)
            out.append(dict(id=f"{c.symbol}-STK", sym=c.symbol, strat="STK", exp="—", expiry="", dte=None,
                            strikes="—", qty=it.position, cost=it.averageCost, mark=px, pnl=_ok(it.unrealizedPNL),
                            delta=it.position / 100, gamma=0, theta=0, vega=0, pct_tgt=None, sigma=None, spot=px,
                            shorts=[], longs=[], stage="WORKING", alert=None, exit_rule="—", legs=[]))
            tot["delta"] += it.position / 100
            tot["beta_dollar"] += it.position * (px or 0) * 0.01
        greeks = {"src": "IB", **tot}
        return out, greeks

    def _equity(self, nav):
        if nav:
            self._nav_intraday.append(nav)
            del self._nav_intraday[:-500]
            hist = _read_json(NAV_HISTORY, {})
            today = date.today().isoformat()
            if hist.get(today) != round(nav, 2):
                hist[today] = round(nav, 2)
                _write_json(NAV_HISTORY, hist)
        hist = _read_json(NAV_HISTORY, {})
        days = sorted(hist)[-90:]
        series = [hist[d] for d in days[:-1]] + self._nav_intraday[-60:]
        labels = sorted({MONTHS[int(d[5:7]) - 1] for d in days}, key=MONTHS.index)
        return {"src": "IB", "series": series or [nav or 0], "labels": labels,
                "note": f"{len(days)} day(s) of NAV history in {NAV_HISTORY}"}

    def _load_nav_history(self):
        self._nav_intraday = []

    def _spx_bars(self, ib):
        t = self._und.get("SPX")
        if not t:
            return None
        bars = ib.reqHistoricalData(t.contract, "", "1 D", "5 mins", "TRADES", useRTH=True, formatDate=1)
        if not bars:
            return None
        closes = [b.close for b in bars]
        vol_px = [(b.close, b.volume if (b.volume or 0) > 0 else 1) for b in bars]
        vwap = sum(p * v for p, v in vol_px) / sum(v for _, v in vol_px)
        orng = bars[:6]   # first 30 minutes
        return {"path": closes, "vwap": vwap, "or_high": max(b.high for b in orng), "or_low": min(b.low for b in orng)}

    def _correlations(self, ib):
        from ib_async import Stock
        tickers = ["SPY", "QQQ", "IWM", "TLT", "GLD"]
        rets = {}
        for tk in tickers:
            c = Stock(tk, "SMART", "USD")
            ib.qualifyContracts(c)
            bars = ib.reqHistoricalData(c, "", "1 Y", "1 day", "ADJUSTED_LAST", useRTH=True, formatDate=1)
            cl = [b.close for b in bars]
            rets[tk] = [cl[i] / cl[i - 1] - 1 for i in range(1, len(cl))]
        n = min(len(r) for r in rets.values())
        if n < 60:
            return None
        rets = {k: v[-n:] for k, v in rets.items()}
        return {"src": "IB", "tickers": tickers, "corr": [[_corr(rets[a], rets[b]) for b in tickers] for a in tickers],
                "window": n}


def _corr(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = math.sqrt(sum((x - ma) ** 2 for x in a))
    vb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return cov / (va * vb) if va and vb else 0.0


def _split(legs, saved):
    """Split one symbol+expiry bucket of IB legs into the strategies positions.json says are open.

    IB reports legs, not strategies. A saved position is carved out only when every one of its legs
    is fully present in what IB holds; whatever is left over stays together as one more row.
    Returns [(tag, saved_position_or_None, legs)]; tag is None when the bucket is a single row.
    """
    from types import SimpleNamespace as NS
    by = {}
    for l in legs:
        key = (l.contract.right, float(l.contract.strike))
        if key in by:
            return [(None, None, legs)]           # same strike twice (another class): don't guess
        by[key] = l
    left = {k: float(l.position) for k, l in by.items()}
    matches = []
    for i, p in enumerate(saved or []):
        want = {}
        try:
            lots = abs(float(p.get("quantity") or p.get("qty") or p.get("contracts") or 1))
            for l in p.get("legs") or []:
                key = ("C" if str(l.get("type", "")).upper().startswith("C") else "P", float(l["strike"]))
                q = (-1 if str(l.get("action", "")).upper() == "SELL" else 1) * float(l.get("ratio", 1) or 1) * lots
                want[key] = want.get(key, 0.0) + q
        except (KeyError, TypeError, ValueError):
            continue
        if want and all(q and k in left and left[k] * q > 0 and abs(q) <= abs(left[k]) + 1e-9
                        for k, q in want.items()):
            for k, q in want.items():
                left[k] -= q
            tag = str(p.get("id") or i)
            if any(tag == m[0] for m in matches):   # executor ids repeat for same-day twins
                tag = f"{tag}#{i}"
            matches.append((tag, p, want))
    rest = {k: q for k, q in left.items() if abs(q) > 1e-9}
    if not matches:
        return [(None, None, legs)]
    if len(matches) == 1 and not rest:
        return [(None, matches[0][1], legs)]

    def part(k, q):
        l = by[k]
        share = q / float(l.position)
        upnl = l.unrealizedPNL * share if _ok(l.unrealizedPNL) is not None else l.unrealizedPNL
        return NS(contract=l.contract, position=q, averageCost=l.averageCost, marketPrice=l.marketPrice,
                  unrealizedPNL=upnl)
    out = [(tag, p, [part(k, q) for k, q in want.items()]) for tag, p, want in matches]
    if rest:
        out.append(("rest", None, [part(k, q) for k, q in rest.items()]))
    return out


def _detect(legs, dte) -> str:
    rights = [l.contract.right for l in legs]
    strikes = {l.contract.strike for l in legs}
    if dte == 0:
        # today's expiry is "0DTE" only when the legs are one structure; a mixed bundle stays OPT
        shape = _detect(legs, None)
        return "0DTE" if (shape != "OPT" or len(legs) == 1) else "OPT"
    if len(legs) == 4 and rights.count("P") == 2 and rights.count("C") == 2:
        return "IC"
    if len(legs) == 3 and len(set(rights)) == 1:
        return "BWB"
    if len(legs) == 2 and len(set(rights)) == 1:
        return "VERT"
    if len(legs) == 1 and legs[0].position > 0 and (dte or 0) > 180:
        return "LEAPS"
    if len(legs) == 2 and len(strikes) == 1:
        return "STRAD"
    return "OPT"


# ══════════════════════════════════ agents ══════════════════════════════════

class AgentFeed(threading.Thread):
    """Runs the repo's agents on a slow cadence and on demand."""

    def __init__(self, shared: Shared, config=None, orats=None, state=None, interval: float = 60.0):
        super().__init__(daemon=True, name="agent-feed")
        self.shared, self.config, self.orats, self.state, self.interval = shared, config, orats, state, interval
        self._halt = threading.Event()
        self._wake = threading.Event()
        self._last_scan = 0.0
        self._last_regime = 0.0
        self._last_catalog = 0.0
        self.force_scan = False

    def stop(self):
        self._halt.set()
        self._wake.set()

    def poke(self, scan: bool = False):
        self.force_scan = self.force_scan or scan
        self._wake.set()

    def run(self):
        orats_ok = bool(self.config and getattr(self.config.orats, "token", ""))
        self.shared.set_conn(orats=orats_ok)
        while not self._halt.is_set():
            self._wake.clear()     # cleared before the pass, so a poke during it triggers another
            for name, fn in (("positions", self._positions_file), ("tax", self._tax), ("margin", self._margin),
                             ("treasury", self._treasury), ("zerodte", self._zerodte), ("agents", self._agents),
                             ("regime", self._regime), ("scanner", self._scanner), ("catalog", self._catalog),
                             ("backtest", self._backtest_file)):
                if self._halt.is_set():
                    return
                try:
                    fn()
                except Exception as exc:
                    self.shared.error(name, exc)
            self._wake.wait(self.interval)

    # positions.json — entry dates / exit rules, and the fallback when IB is down
    def _state_positions(self) -> List[Dict]:
        if not self.state:
            return []
        return self.state.load_positions()

    def _ib_snapshot(self):
        return self.shared.snapshot()

    def _positions_file(self):
        if self.shared.conn.get("ib_ok"):
            # annotate live structures with entry dates from positions.json → NEW stage
            pos = [p for p in self._state_positions() if p.get("status", "OPEN") == "OPEN"]
            entered = {(p.get("symbol"), str(p.get("expiration", ""))[:10].replace("-", "")): p.get("entry_date")
                       for p in pos}
            with self.shared._lock:
                items = (self.shared.sections.get("positions") or {}).get("items") or []
                for it in items:
                    ed = entered.get((it["sym"], it.get("expiry", "")[:8]))
                    if ed and it.get("stage") == "WORKING":
                        try:
                            if (date.today() - date.fromisoformat(str(ed)[:10])).days < 3:
                                it["stage"] = "NEW"
                        except ValueError:
                            pass
            return
        pos = [p for p in self._state_positions() if p.get("status", "OPEN") == "OPEN"]
        if not pos:
            if (self.shared.sections.get("positions") or {}).get("src") == "FILE":
                self.shared.put(positions={"src": "FILE", "items": []})
            return
        items = []
        for p in pos:
            exp = str(p.get("expiration", ""))[:10]
            legs = p.get("legs") or []
            shorts = sorted(l["strike"] for l in legs if l.get("action") == "SELL")
            longs = sorted(l["strike"] for l in legs if l.get("action") == "BUY")
            dte = _dte(exp.replace("-", ""))
            items.append(dict(id=p.get("id"), sym=p.get("symbol", "?"), strat=_short_type(p.get("type", "")),
                              exp=_exp_label(exp.replace("-", "")), expiry=exp.replace("-", ""), dte=dte,
                              strikes="/".join(f"{s:g}" for s in sorted(shorts + longs)),
                              qty=(-1 if p.get("entry_credit") else 1) * abs(
                                  p.get("quantity") or p.get("qty") or p.get("contracts") or 1),
                              cost=p.get("entry_credit") or p.get("entry_cost"), mark=None, pnl=None, delta=None, theta=None,
                              pct_tgt=None, sigma=None, spot=p.get("entry_stock_price"), shorts=shorts, longs=longs,
                              stage="CLOSING" if dte == 0 else "WORKING", alert=None,
                              exit_rule=_rule_text(p.get("exit_rules")), legs=[]))
        self.shared.put(positions={"src": "FILE", "items": items})

    def _tax(self):
        from ..agents.tax import TaxAgent
        positions = self._state_positions()
        year = str(date.today().year)
        closed = []
        for p in positions:
            if p.get("status") != "CLOSED":
                continue
            when = str(p.get("exit_date") or p.get("close_date") or "")
            if when and not when.startswith(year):
                continue                      # prior tax year
            q = dict(p)                       # executors save realized_pnl / symbol
            q.setdefault("exit_pnl", p.get("realized_pnl") or 0)
            q.setdefault("ticker", p.get("symbol") or "")
            closed.append(q)
        res = TaxAgent(self.config.tax).run({"action": "summary", "positions": positions, "closed_ytd": closed})
        if not res.success:
            return
        data = dict(res.data)
        wash = TaxAgent(self.config.tax).run({"action": "wash_check", "positions": positions, "closed_ytd": closed})
        data["wash"] = len((wash.data or {}).get("violations", [])) if wash.success else 0
        self.shared.put(tax={"src": "AGENT", **data})

    def _nav(self) -> float:
        acct = (self.shared.sections.get("account") or {})
        return acct.get("nav") or self.config.portfolio.account_capital

    def _margin(self):
        from ..agents.margin import MarginAgent
        positions = self._state_positions()
        res = MarginAgent(self.config.margin).run({"action": "status", "positions": positions,
                                                   "account_capital": self._nav()})
        out = {"src": "AGENT", "limit_pct": self.config.margin.buying_power_max * 100}
        if res.success:
            out.update({k: res.data.get(k) for k in ("total_margin", "available_bp", "utilization_pct", "status",
                                                      "margin_type")})
            by = {}
            for d in res.data.get("positions", []) or []:
                key = d.get("type") or d.get("structure") or d.get("symbol") or "?"
                by[key] = by.get(key, 0) + (d.get("margin") or d.get("margin_req") or 0)
            if by:
                out["by_pos"] = sorted(by.items(), key=lambda kv: -kv[1])
        acct = self.shared.sections.get("account") or {}
        if acct.get("nav"):
            # live IB numbers beat the agent's estimate
            nav, maint = acct["nav"], acct.get("maint") or 0
            out.update({"src": "IB", "total_margin": maint, "available_bp": acct.get("excess_liq"),
                        "utilization_pct": maint / nav * 100})
            items = (self.shared.sections.get("positions") or {}).get("items") or []
            greeks = self.shared.sections.get("greeks") or {}
            out["stress"] = _stress(nav, maint, greeks, items)
        self.shared.put(margin=out)

    def _treasury(self):
        from ..agents.treasury import TreasuryAgent
        positions = self._state_positions()
        deployed = sum(p.get("max_risk", 0) or 0 for p in positions if p.get("status") == "OPEN")
        acct = self.shared.sections.get("account") or {}
        nav = self._nav()
        if acct.get("maint"):
            deployed = acct["maint"]
        res = TreasuryAgent(self.config.treasury).run({"account_capital": nav, "deployed": deployed,
                                                      "positions": positions})
        if not res.success:
            return
        d = dict(res.data)
        today = date.today()
        for r in d.get("ladder", []):
            try:
                md = date.fromisoformat(r["maturity_date"])
                r["days"] = (md - today).days
                r["maturity_date"] = f"{MONTHS[md.month - 1]} {md.day:02d}"
            except (KeyError, ValueError):
                pass
            r["yield"] = d.get("yield_rate", 0) * 100
        pc = self.config.portfolio
        items = (self.shared.sections.get("positions") or {}).get("items") or []
        by = {}
        for it in items:
            by[it["strat"]] = by.get(it["strat"], 0) + _capital(it)
        tiers = [("Core (LEAPS)", pc.leaps_pct * 100, by.get("LEAPS", 0)),
                 ("Income (IC)", pc.ic_pct * 100, by.get("IC", 0) + by.get("VERT", 0)),
                 ("Directional", pc.directional_pct * 100, by.get("0DTE", 0)),
                 ("Treasury", pc.treasury_pct * 100, d.get("tbill_allocation", 0)),
                 ("Margin buffer", pc.margin_buffer_pct * 100, nav * pc.margin_buffer_pct)]
        d["tiers"] = [(n, t, a / nav * 100 if nav else 0, a) for n, t, a in tiers]
        self.shared.put(treasury={"src": "AGENT", **d})

    def _zerodte(self):
        if not self.state:
            return
        entries = self.state.load_signals()
        today = date.today().isoformat()
        todays = [e for e in entries if str(e.get("timestamp", "")).startswith(today) and e.get("signals")]
        tickers = [e.get("ticker") for e in todays]
        primary = "SPX" if "SPX" in tickers else (tickers[-1] if tickers else None)
        todays = [e for e in todays if e.get("ticker") == primary]
        out = {"paused": PAUSE_FLAG.exists()}
        core = tuple(getattr(self.config.zero_dte, "core_signals", ()))
        thresh = getattr(self.config.zero_dte, "composite_min", 3)
        out["threshold"] = thresh
        if todays:
            last = todays[-1]
            sigs = last.get("signals") or {}

            def core_count(e):
                s = e.get("signals") or {}
                return sum(1 for k in core if (s.get(k) or {}).get("level") == "ACTION")

            out.update({"src": "FILE", "ticker": last.get("ticker", "SPX"),
                        "composite": last.get("composite") or "—", "core_count": core_count(last),
                        "action": "SIGNAL" if last.get("composite") else "HOLD",
                        "signals": [(k, (v or {}).get("value"), (v or {}).get("level", "—")) for k, v in sigs.items()],
                        "history": [core_count(e) for e in todays],
                        "decisions": [(str(e.get("timestamp", ""))[11:16], e.get("composite") or "—", core_count(e),
                                       "SIGNAL" if e.get("composite") else "HOLD",
                                       e.get("pipeline", "") + (f" active {e['active_direction']}"
                                                                if e.get("active_direction") else ""))
                                      for e in reversed(todays[-30:])]})
        bars = self.shared.sections.get("spx_bars")
        if bars:
            out.update({"spx_path": bars["path"], "vwap": bars["vwap"], "or_high": bars["or_high"],
                        "or_low": bars["or_low"], "src": out.get("src", "IB")})
        shadow = _read_json(SHADOW_FILE, None)
        if shadow:
            out["shadow"] = shadow
        if len(out) > 2:
            self.shared.put(zerodte=out)
        elif "zerodte" in self.shared.sections:
            self.shared.drop("zerodte")           # nothing current today: don't keep yesterday's

    def _agents(self):
        runs = _read_json(AGENT_RUNS, None)
        if runs:
            items = [tuple(r.get(k) for k in ("name", "group", "status", "last", "dur", "next", "runs", "err", "note"))
                     for r in runs]
            self.shared.put(agents={"src": "FILE", "items": items, "error_detail": ""})
            return
        from ..agents.manager import AgentManager
        mgr = AgentManager()
        reg = getattr(mgr, "registry", {}) or {}
        if not reg:
            return
        items = []
        for name in sorted(reg):
            cap = reg[name]
            risk = getattr(getattr(cap, "risk_level", None), "value", "—")
            items.append((name, getattr(cap, "agent_class", "") or risk, "idle", "—", "—", "—", "—", 0,
                          f"risk {risk}" + (" · approval" if getattr(cap, "requires_approval", False) else "")))
        self.shared.put(agents={"src": "AGENT", "items": items,
                                "error_detail": f"registry only — no run telemetry yet ({AGENT_RUNS} not found; "
                                                f"call apex_sharpe.tui.telemetry.record_run from your runners)"})

    def _regime(self):
        if not (self.orats and getattr(self.config.orats, "token", "")):
            return
        if time.time() - self._last_regime < 900:
            return
        self._last_regime = time.time()
        from ..agents.regime_classifier import VolSurfaceRegimeClassifier
        resp = self.orats.summaries("SPX")
        if not (resp and resp.get("data")):
            return
        res = VolSurfaceRegimeClassifier().classify(resp["data"][0])
        name = res.get("regime_name") or getattr(res.get("regime"), "value", str(res.get("regime")))
        hist = _read_json(REGIME_HISTORY, {})
        hist[date.today().isoformat()] = name
        _write_json(REGIME_HISTORY, hist)
        days = sorted(hist)
        letters = {"FEAR": "F", "NERVOUS": "N", "FLAT": "L", "COMPLACENT": "C", "GREED": "G"}
        seq = [hist[d] for d in days]
        out = {"src": "AGENT", "regime": name, "confidence": res.get("confidence"), "direction": res.get("direction"),
               "scores": res.get("scores") or {}, "history": "".join(letters.get(r, "?") for r in seq[-90:])}
        run_start = len(seq) - 1
        while run_start > 0 and seq[run_start - 1] == name:
            run_start -= 1
        out["since"] = days[run_start] if days else "—"
        m = res.get("metrics") or {}
        out["metrics"] = [(k, v, None) for k, v in list(m.items())[:6] if isinstance(v, (int, float))]
        if len(seq) >= 30:
            idx = {r: i for i, r in enumerate(REGIMES)}
            cnt = [[0] * 5 for _ in range(5)]
            for a, b in zip(seq, seq[1:]):
                if a in idx and b in idx:
                    cnt[idx[a]][idx[b]] += 1
            out["transitions"] = [[c / (sum(row) or 1) for c in row] for row in cnt]
        self.shared.put(regime=out)

    def _scanner(self):
        if not (self.orats and getattr(self.config.orats, "token", "")):
            return
        if not self.force_scan and time.time() - self._last_scan < 900:
            return
        self.force_scan, self._last_scan = False, time.time()
        from ..agents.scanner import ScannerAgent
        cfg = self.config.scanner
        res = ScannerAgent(cfg).run({"orats": self.orats})
        cands = []
        for c in (res.data or {}).get("candidates", []):
            legs = c.get("legs", [])
            sp = next((l for l in legs if l["type"] == "PUT" and l["action"] == "SELL"), {})
            sc = next((l for l in legs if l["type"] == "CALL" and l["action"] == "SELL"), {})
            pop = 1 - abs(sp.get("delta", 0)) - abs(sc.get("delta", 0))
            mp, ml = c.get("max_profit") or 0, c.get("max_loss") or 1
            ivr = c.get("iv_rank") or 0
            score = round(0.5 * min(ivr, 100) / 100 + 0.3 * pop + 0.2 * min(mp / ml, 1), 2)
            strikes = " · ".join(f"{a}/{b}{t}" for a, b, t in (
                (next((l['strike'] for l in legs if l['type'] == 'PUT' and l['action'] == 'BUY'), '?'),
                 sp.get("strike", "?"), "p"),
                (sc.get("strike", "?"),
                 next((l['strike'] for l in legs if l['type'] == 'CALL' and l['action'] == 'BUY'), '?'), "c")))
            width = max(c.get("put_width") or 0, c.get("call_width") or 0)
            cands.append(dict(sym=c["symbol"], ivr=ivr, iv=None, hv=None, skew=None,
                              exp=_exp_label(str(c.get("expiration", "")).replace("-", "")), dte=c.get("dte"),
                              width=width, credit=c.get("total_credit"), pop=pop, rr=mp / ml if ml else None,
                              score=score, strikes=strikes, spot=c.get("stock_price"),
                              be=(c.get("breakeven_lower"), c.get("breakeven_upper")), margin=ml, lots=None,
                              theta=None))
        cands.sort(key=lambda x: -(x["score"] or 0))
        self.shared.put(scanner={"src": "AGENT", "universe": len(cfg.watchlist), "candidates": cands,
                                 "filters": f"IVR > {cfg.iv_rank_min:g} · DTE {cfg.dte_min}-{cfg.dte_max} · "
                                            f"δ {cfg.short_delta:g}",
                                 "funnel": [("WATCHLIST", len(cfg.watchlist), ""),
                                            ("CANDIDATES", len(cands), f"-{len(cfg.watchlist) - len(cands)} no fit")],
                                 "ran": time.strftime("%H:%M")})
        self.shared.event("ScannerAgent", f"{len(cands)} candidates from {len(cfg.watchlist)} symbols")

    def _catalog(self):
        if time.time() - self._last_catalog < 3600:
            return
        self._last_catalog = time.time()
        d = getattr(getattr(self.config, "historical_data", None), "data_dir", "")
        if not d:
            return
        from ..data.historical_loader import HistoricalLoader
        loader = HistoricalLoader(d)
        avail = loader.available_tickers()
        series = []
        for cls, tickers in avail.items():
            for t in tickers[:6]:
                info = loader.ticker_info(t)
                if info.get("found") and info.get("rows"):
                    series.append((f"{t} {cls[:6]}", int(str(info.get("start"))[:4] or 2005),
                                   int(str(info.get("end"))[:4] or 2026), info["rows"], "A", ""))
        total = sum(len(v) for v in avail.values())
        self.shared.put(catalog={"src": "AGENT", "total": total, "size": d, "series": series[:30]})

    def _backtest_file(self):
        bt = _read_json(BACKTEST_FILE, None)
        if bt:
            self.shared.put(backtest={**bt, "src": "FILE"})
        elif "backtest" in self.shared.sections:
            self.shared.drop("backtest")


def _is_paper(account: str, port: int) -> bool:
    """The account id decides (IB paper ids start with D); the port only when no id is known."""
    if account:
        return account.startswith("D")
    return port in (4002, 7497)


def _check_mode(account: str, port: int, cfg_paper: bool):
    """Trading only: the account AND a standard port must both agree with IBCfg.paper."""
    want = "paper" if cfg_paper else "live"
    if not account:
        raise RuntimeError(f"no account id on :{port}, cannot confirm it is {want}")
    if account.startswith("D") != cfg_paper:
        raise RuntimeError(f"{account} on :{port} is {'paper' if account.startswith('D') else 'live'} but "
                           f"IBCfg.paper={cfg_paper}")
    if port in PORTS and (port in (4002, 7497)) != cfg_paper:
        raise RuntimeError(f":{port} is a {'paper' if port in (4002, 7497) else 'live'} port but "
                           f"IBCfg.paper={cfg_paper}")


def _capital(it) -> float:
    """Capital behind a structure: its worst loss at expiry when that is bounded, else market value."""
    qty = abs(it.get("qty") or 0)
    if it.get("strat") == "STK":
        return abs((it.get("mark") or 0) * qty)
    legs = [l for l in (it.get("legs") or []) if l.get("right") in ("P", "C") and l.get("strike")]
    if legs and len(legs) == len(it.get("legs") or []):
        if sum(l["qty"] for l in legs if l["right"] == "C") < 0:       # net short calls: loss is unbounded
            return abs((it.get("mark") or 0) * qty * 100)
        else:
            def payoff(s):
                return sum(l["qty"] * max(0.0, (s - l["strike"]) if l["right"] == "C" else (l["strike"] - s))
                           for l in legs)
            worst = min(payoff(s) for s in [0.0] + [l["strike"] for l in legs])
            premium = (it.get("cost") or 0) * qty * (1 if (it.get("qty") or 0) < 0 else -1)   # + received
            return max(0.0, -(worst + premium)) * 100
    shorts, longs = it.get("shorts") or [], it.get("longs") or []
    if shorts and longs:                                               # no leg detail (file fallback)
        width = max(min(abs(s - l) for l in longs) for s in shorts)
        return width * 100 * qty
    return abs((it.get("mark") or 0) * qty * 100)


def _short_type(t: str) -> str:
    return {"IRON_CONDOR": "IC", "BROKEN_WING_BUTTERFLY": "BWB", "LEAPS": "LEAPS", "PMCC": "PMCC"}.get(t, t[:5] or "?")


def _rule_text(rules) -> str:
    if not rules:
        return "—"
    out = []
    if rules.get("profit_target_pct"):
        out.append(f"{rules['profit_target_pct']:.0%}")
    if rules.get("dte_exit"):
        out.append(f"{rules['dte_exit']} DTE")
    return " / ".join(out) or "—"


def _stress(nav, maint, greeks, items):
    """Δ-Γ approximation of P&L under SPX shocks, expressed as margin used %."""
    out = []
    d1 = greeks.get("beta_dollar") or 0          # $ per 1% move
    gam = greeks.get("gamma") or 0
    spot = None
    for it in items:
        if it["sym"] in ("SPX", "SPY") and it.get("spot"):
            spot = it["spot"]
            break
    for shock, vix in ((-2, 3), (-5, 8), (-10, 15), (-15, 25)):
        # gamma per position on its own underlying's move; vega on the VIX points in the label
        pnl = d1 * shock + sum(0.5 * (it.get("gamma") or 0) * ((it.get("spot") or 0) * shock / 100) ** 2
                               + (it.get("vega") or 0) * vix for it in items)
        equity = nav + pnl
        used = maint / equity * 100 if equity > 0 else 999
        out.append((f"SPX {shock:+d}% VIX +{vix}", round(used), round(equity - maint)))
    return out
