"""Operator stop flags written by the console (apex_sharpe.tui): HALT and the 0DTE pause.

Two plain files under APEX_DIR (default ~/.apex), read fresh on every call:

    HALT          stop opening anything, in every pipeline
    0dte.paused   stop the 0DTE / directional signal loops only

Closing an existing position is never blocked: a stop must not trap risk on the book.
"""
import os
from pathlib import Path
from typing import Optional


def _dir() -> Path:
    return Path(os.environ.get("APEX_DIR") or Path.home() / ".apex")


def halted() -> bool:
    return (_dir() / "HALT").exists()


def zero_dte_paused() -> bool:
    return halted() or (_dir() / "0dte.paused").exists()


def block_reason(zero_dte: bool = False) -> Optional[str]:
    """Why new entries are blocked right now, or None when they are allowed."""
    if halted():
        return f"HALT flag set ({_dir() / 'HALT'}) — remove the file to resume"
    if zero_dte and (_dir() / "0dte.paused").exists():
        return f"0DTE paused ({_dir() / '0dte.paused'}) — unpause from the console or remove the file"
    return None
