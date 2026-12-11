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
The console tries ports 4001, 4002, 7496 and 7497 on `IBCfg.host` and uses the first that answers. Set `APEX_IB_PORT` / `APEX_IB_HOST` to pin one. It uses client id `IBCfg.client_id + 50`, or `APEX_TUI_CLIENT_ID`, so it doesn't collide with the pipelines. It connects **read-only** by default.

## Trading safety
- By default nothing is sent. With `APEX_TUI_TRADING=1`, **close** sends one combo LMT order at the current mid. The legs carry the closing actions, so the order is always BUY, and a net credit shows as a negative limit. It needs a double press.
- **roll** closes the position. Re-open the replacement from F2.
- **HALT** writes `~/.apex/HALT` and `~/.apex/0dte.paused`. With trading on, it also sends `reqGlobalCancel`.
- **pause 0DTE** toggles `~/.apex/0dte.paused`. `ZeroDTEAgent` does not read that flag yet. Add a check in its poll loop to make the pause stop it.
