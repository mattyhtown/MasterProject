# X-keys mapping (MacroWorks 3.1 / X-keys XK-24)

X-keys has no display, so it sends **keystrokes** to the focused terminal. Two rules:
- Only use the chords from `keymap.py` (`F1–F11`, `Ctrl+Alt+<letter>`). Never bare letters.
- The terminal running `apex tui` must be focused. Put the console in its own tmux window / full-screen Space and assign one X-key to a "focus terminal" macro (MacroWorks → Launch → `open -a iTerm` or the Windows equivalent).

Generate the current table with:

```
python -m apex_sharpe keymap --xkeys
```

Default layout (XK-24, 4×6):

```
row 1  F1 PORT   F2 SCAN   F3 POS    F4 0DTE   F5 BT     F6 AGNT
row 2  F7 TAX    F8 CASH   F9 DATA   F10 REGM  F11 MACRO focus-term
row 3  C-M-c CLOSE  C-M-r ROLL  C-M-a ACK  C-M-p PAUSE  C-M-s SYNC  C-M-g REFRESH
row 4  —          —         —         —         —        C-M-S-k HALT (red cap)
```

Destructive keys (CLOSE, ROLL, HALT) stage on first press and need a second press within 3 s — the TUI footer shows the pending confirm. Use MacroWorks' "on release" mode so a held key doesn't auto-confirm.

Alternative without focus dependency: map each X-key to MacroWorks **Launch** → `python -m apex_sharpe cmd <verb>`. Works from any app, ~150 ms slower.
