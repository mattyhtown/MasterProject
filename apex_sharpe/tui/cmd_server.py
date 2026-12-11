"""Unix-socket command + event bus for the console.

Protocol (newline-delimited JSON):
  client → server   {"verb": "pos close", "args": [], "yes": false, "src": "deck"}
  server → client   {"ok": true, "msg": "...", "staged": false}

Events (state.sock, server → subscribers, fire-and-forget):
  {"t": "state", "nav_pct": 0.49, "composite": 0.31, "margin_pct": 41, "alerts": 3,
   "regime": "FLAT", "staged": "close_sel"|null, "paused": false}
"""
import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict

from .keymap import BY_VERB, CONFIRM_SECONDS

MIN_CONFIRM_GAP = 0.4    # seconds; a retry or double delivery inside this is not a confirmation

APEX_DIR = Path(os.environ.get("APEX_DIR", Path.home() / ".apex"))
CMD_SOCK = APEX_DIR / "cmd.sock"
STATE_SOCK = APEX_DIR / "state.sock"

Handler = Callable[[str, list, str], Awaitable[Dict[str, Any]]]


class CommandServer:
    def __init__(self, handler: Handler, stage_key: Callable[[str], Any] = None):
        self.handler = handler
        self.stage_key = stage_key or (lambda verb: None)   # what a staged verb is bound to
        self._staged_key: Dict[str, Any] = {}
        self._owned = False
        self._staged: Dict[str, float] = {}      # verb -> staged_at
        self._subs: set = set()
        self._servers: list = []
        self.log: list = []                      # last N commands, newest first
        self.staged_verb = None                  # for the footer

    async def start(self):
        APEX_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(APEX_DIR, 0o700)                 # sockets are reachable by the console user only
        if CMD_SOCK.exists():
            import socket
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.settimeout(0.5)
            try:
                probe.connect(str(CMD_SOCK))
                raise OSError("another console is already serving this APEX_DIR")
            except (ConnectionRefusedError, FileNotFoundError, socket.timeout):
                pass                              # stale socket from a dead console
            finally:
                probe.close()
        for p in (CMD_SOCK, STATE_SOCK):
            if p.exists():
                p.unlink()
        old = os.umask(0o177)
        try:
            self._servers.append(await asyncio.start_unix_server(self._on_cmd, path=str(CMD_SOCK)))
            self._servers.append(await asyncio.start_unix_server(self._on_sub, path=str(STATE_SOCK)))
        finally:
            os.umask(old)
        self._owned = True

    async def stop(self):
        for s in self._servers:
            s.close()
        if not self._owned:
            return                                # never remove another console's sockets
        for p in (CMD_SOCK, STATE_SOCK):
            try:
                p.unlink()
            except FileNotFoundError:
                pass

    async def _on_cmd(self, reader, writer):
        try:
            line = await reader.readline()
            req = json.loads(line or b"{}")
            res = await self.dispatch(req.get("verb", ""), req.get("args", []),
                                      req.get("yes") is True, req.get("src", "sock"))
            writer.write((json.dumps(res, default=str) + "\n").encode())
            await writer.drain()
        except Exception as exc:  # never let a bad client kill the server
            try:
                writer.write((json.dumps({"ok": False, "msg": str(exc)}) + "\n").encode())
                await writer.drain()
            except Exception:
                pass
        finally:
            writer.close()

    async def dispatch(self, verb: str, args: list, yes: bool, src: str) -> Dict[str, Any]:
        action = BY_VERB.get(verb)
        now = time.time()
        if action and action.destructive and not yes:
            staged_at = self._staged.get(verb)
            key = self.stage_key(verb)
            # confirm only a deliberate second press on the same target: not a duplicate
            # delivery (< MIN_CONFIRM_GAP) and not after the selection moved
            if (staged_at is None or now - staged_at > CONFIRM_SECONDS
                    or now - staged_at < MIN_CONFIRM_GAP or self._staged_key.get(verb) != key):
                self._staged.clear()              # one staged action at a time
                self._staged_key.clear()
                self._staged[verb] = now
                self._staged_key[verb] = key
                self.staged_verb = verb
                await self.publish({"staged": action.id})
                asyncio.get_running_loop().call_later(CONFIRM_SECONDS, self._expire, verb)
                res = {"ok": True, "staged": True,
                       "msg": f"{verb}: press again within {CONFIRM_SECONDS:.0f}s to confirm"}
                self._record(src, verb, res)
                return res
            self._staged.pop(verb, None)
            self.staged_verb = None
            await self.publish({"staged": None})
        try:
            res = await self.handler(verb, args, src)
        except Exception as exc:
            res = {"ok": False, "msg": f"{type(exc).__name__}: {exc}"}
        self._record(src, verb, res)
        return res

    def _expire(self, verb: str):
        if verb in self._staged and time.time() - self._staged[verb] >= CONFIRM_SECONDS:
            self._staged.pop(verb, None)
            if self.staged_verb == verb:
                self.staged_verb = None
            asyncio.ensure_future(self.publish({"staged": None}))

    def _record(self, src, verb, res):
        self.log.insert(0, {"t": time.strftime("%H:%M:%S"), "src": src, "verb": verb,
                            "ok": res.get("ok"), "msg": res.get("msg", "")})
        del self.log[50:]

    # -- event bus ------------------------------------------------------
    async def _on_sub(self, reader, writer):
        self._subs.add(writer)
        try:
            await reader.read()          # block until client disconnects
        finally:
            self._subs.discard(writer)

    async def publish(self, event: Dict[str, Any]):
        data = (json.dumps({"t": "state", **event}, default=str) + "\n").encode()
        for w in list(self._subs):
            try:
                w.write(data)
                await w.drain()
            except Exception:
                self._subs.discard(w)
