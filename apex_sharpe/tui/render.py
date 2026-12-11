"""Small Rich helpers shared by the views: colours, money, bars, sparklines, block charts."""
from typing import Iterable, List, Optional, Sequence

from rich import box
from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

GREEN, RED, AMBER, BLUE, DIM, FG = "#5fb36a", "#e06c5b", "#e0b45b", "#6a9fe0", "#8a8a82", "#cfcfc6"
SEL = "bold on #2b3340"     # selected row
BOX = box.SQUARE
SPARKS = "▁▂▃▄▅▆▇█"


def signed(v, fmt="{:+,.0f}", zero_dim=False) -> Text:
    if v is None:
        return Text("—", style=DIM)
    try:
        s = fmt.format(v)
    except (ValueError, TypeError):
        return Text(str(v))
    if v > 0:
        return Text(s, style=GREEN)
    if v < 0:
        return Text(s, style=RED)
    return Text(s, style=DIM if zero_dim else FG)


def money(v, decimals=0) -> str:
    if v is None:
        return "—"
    return f"{'-' if v < 0 else ''}${abs(v):,.{decimals}f}"


def num(v, fmt="{:,.2f}") -> str:
    if v is None:
        return "—"
    try:
        return fmt.format(v)
    except (ValueError, TypeError):
        return str(v)


def bar(frac: Optional[float], width: int = 12, fill="█", empty="░", style=FG) -> Text:
    if frac is None:
        return Text(empty * width, style=DIM)
    frac = max(0.0, min(1.0, frac))
    n = int(round(frac * width))
    t = Text(fill * n, style=style)
    t.append(empty * (width - n), style=DIM)
    return t


def gauge(v: Optional[float], lo=-1.0, hi=1.0, width=25, style=FG) -> Text:
    """Centre-zero gauge: ░░░░█░░░░ with the marker at v."""
    if v is None:
        return Text("░" * width, style=DIM)
    pos = int(round((min(hi, max(lo, v)) - lo) / (hi - lo) * (width - 1)))
    t = Text("░" * pos, style=DIM)
    t.append("█", style=style)
    t.append("░" * (width - pos - 1), style=DIM)
    return t


def spark(series: Sequence[float], width: Optional[int] = None) -> str:
    vals = [v for v in series if v is not None]
    if not vals:
        return ""
    if width and len(vals) > width:
        step = len(vals) / width
        vals = [vals[int(i * step)] for i in range(width)]
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1.0
    return "".join(SPARKS[int((v - lo) / rng * (len(SPARKS) - 1))] for v in vals)


def block_chart(series: Sequence[float], width: int = 70, height: int = 6, style=BLUE,
                y_fmt="{:,.0f}", marks: Iterable = ()) -> Text:
    """Multi-row block chart (each column a bar), y-axis labels on the left."""
    vals = [v for v in series if v is not None]
    if not vals:
        return Text("no data", style=DIM)
    if len(vals) != width and len(vals) > 1:   # resample to fill the width
        step = (len(vals) - 1) / (width - 1)
        vals = [vals[int(round(i * step))] for i in range(width)]
    lo, hi = min(vals), max(vals)
    for m in marks:
        lo, hi = min(lo, m), max(hi, m)
    rng = (hi - lo) or 1.0
    levels = [(v - lo) / rng * height * 8 for v in vals]
    out = Text()
    for row in range(height, 0, -1):
        label = y_fmt.format(lo + rng * row / height)
        out.append(f"{label:>9}┤", style=DIM)
        for lv in levels:
            full = lv - (row - 1) * 8
            ch = "█" if full >= 8 else (SPARKS[int(full) - 1] if full >= 1 else " ")
            out.append(ch, style=style)
        out.append("\n")
    out.append(" " * 9 + "└" + "─" * len(vals), style=DIM)
    return out


def src_tag(section: dict) -> Text:
    s = (section or {}).get("src", "SAMPLE")
    col = {"IB": GREEN, "AGENT": BLUE, "FILE": BLUE, "SAMPLE": AMBER}.get(s, DIM)
    return Text(f" {s} ", style=f"bold black on {col}")


def panel(body, title: str, section: Optional[dict] = None, **kw) -> Panel:
    t = Text(f" {title} ", style="bold")
    if section is not None:
        t.append(" ")
        t.append_text(src_tag(section))
    kw.setdefault("border_style", DIM)
    return Panel(body, title=t, title_align="left", box=BOX, padding=(0, 1), **kw)


def table(*cols, **kw) -> Table:
    t = Table(box=None, pad_edge=False, show_edge=False, header_style=f"bold {DIM}", expand=kw.pop("expand", True),
              **kw)
    for c in cols:
        if isinstance(c, tuple):
            t.add_column(c[0], justify=c[1])
        else:
            t.add_column(c)
    return t


def keys(*pairs) -> Text:
    """Footer hint line: keys('⏎', 'stage', 's', 'size')."""
    t = Text(" ")
    for k, label in zip(pairs[::2], pairs[1::2]):
        t.append(k, style="bold white")
        t.append(f" {label}  ", style=DIM)
    return t


def stack(*items) -> Group:
    return Group(*[i for i in items if i is not None])
