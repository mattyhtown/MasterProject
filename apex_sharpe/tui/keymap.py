"""Single source of truth for every operator action.

  id        stable name used everywhere
  chord     Textual binding (also what X-keys / any macro keyboard should send)
  verb      socket command string, space-separated
  deck      Stream Deck key index (15-key: 0-4 top row, 5-9, 10-14) or None
  label     tile text
  destructive  requires confirm (double-press within CONFIRM_SECONDS)
"""
from dataclasses import dataclass
from typing import Optional, List

CONFIRM_SECONDS = 3.0


@dataclass(frozen=True)
class Action:
    id: str
    chord: str
    verb: str
    label: str
    deck: Optional[int] = None
    destructive: bool = False
    tile: bool = False        # display-only tile fed by state events


ACTIONS: List[Action] = [
    # screens — F-keys, top deck row
    Action("portfolio", "f1", "screen portfolio", "PORT", deck=0),
    Action("scan",      "f2", "screen scan",      "SCAN", deck=1),
    Action("positions", "f3", "screen positions", "POS",  deck=2),
    Action("zerodte",   "f4", "screen zerodte",   "0DTE", deck=3),
    Action("backtest",  "f5", "screen backtest",  "BT"),
    Action("agents",    "f6", "screen agents",    "AGNT", deck=4),
    Action("tax",       "f7", "screen tax",       "TAX"),
    Action("treasury",  "f8", "screen treasury",  "CASH"),
    Action("data",      "f9", "screen data",      "DATA"),
    Action("regime",    "f10", "screen regime",   "REGIME"),
    Action("macros",    "f11", "screen macros",   "MACROS"),
    # actions — ctrl+alt chords, middle deck row
    Action("close_sel",  "ctrl+alt+c", "pos close",   "CLOSE\nsel",  deck=5, destructive=True),
    Action("roll_sel",   "ctrl+alt+r", "pos roll",    "ROLL\nsel",   deck=6, destructive=True),
    Action("ack_alert",  "ctrl+alt+a", "alert ack",   "ACK\nalert",  deck=7),
    Action("pause_0dte", "ctrl+alt+p", "0dte pause",  "PAUSE\n0DTE", deck=8),
    Action("ib_sync",    "ctrl+alt+s", "ib sync",     "SYNC\nIB",    deck=9),
    Action("halt",       "ctrl+alt+shift+k", "halt",  "HALT",        destructive=True),
    Action("refresh",    "ctrl+alt+g", "refresh",     "REFRESH"),
    Action("layout_next", "ctrl+alt+l", "layout next", "LAYOUT"),
    Action("layout_prev", "ctrl+alt+shift+l", "layout prev", "LAYOUT-"),
    # tiles — bottom deck row, press jumps to the relevant screen
    Action("tile_nav",    "", "screen portfolio", "NAV",    deck=10, tile=True),
    Action("tile_comp",   "", "screen zerodte",   "COMP",   deck=11, tile=True),
    Action("tile_margin", "", "screen tax",       "MGN",    deck=12, tile=True),
    Action("tile_alerts", "", "screen positions", "ALERTS", deck=13, tile=True),
    Action("tile_regime", "", "screen regime",    "REGIME", deck=14, tile=True),
]

BY_ID = {a.id: a for a in ACTIONS}
# first action wins for a verb (tiles reuse screen verbs)
BY_VERB = {}
for _a in ACTIONS:
    BY_VERB.setdefault(_a.verb, _a)
BY_DECK = {a.deck: a for a in ACTIONS if a.deck is not None}


def textual_bindings():
    """[(chord, action, label)] for Textual's BINDINGS."""
    return [(a.chord, f"verb('{a.verb}')", a.label.replace("\n", " ")) for a in ACTIONS if a.chord]


def print_table(xkeys: bool = False) -> None:
    if xkeys:
        # MacroWorks / X-keys: one row per key = chord to send
        print("KEY  SEND                LABEL        VERB")
        for i, a in enumerate(x for x in ACTIONS if x.chord):
            print(f"{i:>3}  {a.chord:<19} {a.label.replace(chr(10), ' '):<12} {a.verb}")
        return
    print(f"{'ID':<12} {'CHORD':<19} {'DECK':>4}  {'VERB':<18}")
    for a in ACTIONS:
        print(f"{a.id:<12} {a.chord or '-':<19} {str(a.deck) if a.deck is not None else '-':>4}  "
              f"{a.verb:<18} {'destructive' if a.destructive else ''}")
