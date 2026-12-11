"""Agent run telemetry for the F6 AGENTS screen.

The repo's agents keep no run history, so F6 shows the registry only until runners report.
Wrap any scheduled run with `record_run` (or the `timed` context manager) and F6 lights up:

    from apex_sharpe.tui.telemetry import timed
    with timed("ZeroDTEAgent", "strategy", next_run="15m"):
        agent.run(ctx)
"""
import json
import time
from contextlib import contextmanager

from .feeds import AGENT_RUNS, _read_json, _write_json


def record_run(name: str, group: str, ok: bool, duration_s: float, next_run: str = "—", note: str = ""):
    rows = {r["name"]: r for r in _read_json(AGENT_RUNS, [])}
    r = rows.get(name, {"name": name, "group": group, "runs": 0, "err": 0})
    r.update({"group": group, "status": "ok" if ok else "error", "last": time.strftime("%H:%M:%S"),
              "dur": f"{duration_s:.1f}s", "next": next_run, "note": note})
    r["runs"] = (r.get("runs") or 0) + 1
    r["err"] = (r.get("err") or 0) + (0 if ok else 1)
    rows[name] = r
    _write_json(AGENT_RUNS, sorted(rows.values(), key=lambda x: x["name"]))


@contextmanager
def timed(name: str, group: str, next_run: str = "—"):
    t0 = time.time()
    try:
        yield
    except Exception as exc:
        record_run(name, group, False, time.time() - t0, next_run, note=f"{type(exc).__name__}: {exc}"[:60])
        raise
    record_run(name, group, True, time.time() - t0, next_run)
