# APEX-SHARPE operator console

A Textual terminal console with screens F1–F11. Each screen has the wireframe's 2–4 layouts (1a–1ag), and `[` / `]` switches between them. It reads live from IB Gateway/TWS and from this repo's agents. A section with no live source shows the wireframe sample numbers, tagged **SAMPLE**.

```
pip install textual ib_async            # + streamdeck pillow for the deck daemon
python -m apex_sharpe tui               # live
python -m apex_sharpe tui --sample      # wireframe data only, no connections
python -m apex_sharpe cmd screen scan   # drive the running console from a shell / cron / Alfred
python -m apex_sharpe keymap --xkeys    # chord table for MacroWorks
python tools/deck/deckd.py              # Stream Deck tiles + keys
```

## Keys
F1–F11: screens · `[` `]` or ctrl+alt+l: switch layouts (the choice is saved to `~/.apex/tui.json`) · j/k or ↑↓: select a row · h/l: previous/next card · r: refresh (on F2 it also rescans) · `:`: command palette (type a verb, a screen or a layout id such as `1k`) · q: quit.
ctrl+alt chords come from `keymap.py`: c close, r roll, a acknowledge, p pause 0DTE, s sync IB, g refresh, shift+k HALT. Destructive chords need a second press within 3 s.

## Where each section comes from
Every panel title shows a source tag: **IB** (live), **AGENT** (a repo agent computed it), **FILE** (a state file), **SAMPLE** (wireframe numbers).

| Screen | Live source | Falls back to sample when |
|---|---|---|
| F1 Portfolio | IB: NetLiq, cash, maint margin, daily P&L, portfolio grouped into structures, model greeks | no Gateway |
| F2 Scan | `ScannerAgent` on ORATS every 15 min, or press `r` on F2 | no `ORATS_TOKEN` |
| F3 Positions | IB marks and greeks, with stages from the `MonitorCfg` rules (profit target, DTE exit, loss); `positions.json` entry dates mark NEW | no Gateway (then `positions.json` is shown with no marks) |
| F4 0DTE | the signal log `ZeroDTEAgent` writes (`state.load_signals`) and SPX 5-min bars from IB | no signals today |
| F5 Backtest | `~/.apex/backtest.json` (same shape as `sample.SAMPLE["backtest"]`) | file missing |
| F6 Agents | `~/.apex/agent_runs.json` (written by `telemetry.timed`), otherwise the `AgentManager` registry | — |
| F7 Tax & Margin | `TaxAgent` summary and wash check; IB margin; stress from Δ-Γ | — |
| F8 Treasury | `TreasuryAgent` ladder; tiers from `PortfolioCfg` against live structures | — |
| F9 Data | `DataCatalogAgent` on `HISTORICAL_DATA_DIR`; 252-day correlations from IB daily bars | no data dir / no Gateway |
| F10 Regime | `VolSurfaceRegimeClassifier` on ORATS SPX every 15 min; history kept in `~/.apex/regime_history.json` | no `ORATS_TOKEN` |
| F11 Macros | `keymap.py` and the live command log | — |

## IB connection
Read-only (the default), the console tries ports 4001, 4002, 7496 and 7497 on `IBCfg.host` and uses the first that answers. With trading on it does not autodetect: `IBCfg.paper` picks the ports (4002/7497 for paper, 4001/7496 for live), and it refuses an account whose paper/live status disagrees with `IBCfg.paper`. Set `APEX_IB_PORT` / `APEX_IB_HOST` to pin one. It uses client id `IBCfg.client_id + 50`, or `APEX_TUI_CLIENT_ID`, so it doesn't collide with the pipelines. If the Gateway drops, the IB sections go back to sample data and nothing can be closed.

## Trading safety
- By default nothing is sent. With `APEX_TUI_TRADING=1`, **close** sends one LMT order at the current mid, on the account shown. One leg goes out as a plain order; several legs go out as a combo.
- Close needs a second press 0.4–3 s after the first, on the same selected position. Moving the selection, or a duplicate delivery of the same command, stages again instead of confirming.
- Close is refused when an order on those contracts is already working, when a leg has no two-sided quote, when the legs don't form one recognised structure, and from the kanban layout (1j), which has no row cursor.
- IB reports legs, not strategies. Legs with the same symbol and expiry are split into the strategies `positions.json` lists as open, when every leg of a saved strategy is present in the account; each gets its own row and its own close. Legs no saved strategy explains stay together as one row (tag `rest`). Where two strategies share a strike, IB's average cost for that strike is blended across both.
- **Pause and HALT** are honoured by the repo's agents (`apex_sharpe/governance/halt.py`): HALT stops every executor from opening positions and stops the IC scan; pause or HALT idles the 0DTE and directional loops. Closing a position is never blocked.
- **roll** closes the position. Re-open the replacement from F2.
- **HALT** writes `~/.apex/HALT` and `~/.apex/0dte.paused`. With trading on, it also sends `reqGlobalCancel`.
- **pause 0DTE** toggles `~/.apex/0dte.paused`. `ZeroDTEAgent` and the pipelines do not read these flags yet. Add a check in their loops to make pause and HALT stop them.
- `~/.apex` is created private (0700) and the sockets 0600. Anyone who can use the command socket can run every verb, including `--yes`.
