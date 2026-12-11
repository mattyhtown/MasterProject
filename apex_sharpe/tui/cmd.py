"""`python -m apex_sharpe cmd <verb...> [--yes]` — send one command to the running console."""
import json
import socket
import sys

from .cmd_server import CMD_SOCK


def send(argv, src="cli", timeout=5.0) -> str:
    yes = "--yes" in argv
    words = [a for a in argv if a != "--yes"]
    if not words:
        return "usage: apex cmd <verb> [args] [--yes]"
    from .keymap import BY_VERB
    # verbs are 1-2 words (see keymap.BY_VERB); the rest are args
    verb, args = " ".join(words[:2]), words[2:]
    if verb not in BY_VERB:
        verb, args = words[0], words[1:]
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(CMD_SOCK))
    except (FileNotFoundError, ConnectionRefusedError):
        return "console not running (no ~/.apex/cmd.sock) — start: python -m apex_sharpe tui"
    s.sendall((json.dumps({"verb": verb, "args": args, "yes": yes, "src": src}) + "\n").encode())
    res = json.loads(s.makefile().readline() or "{}")
    s.close()
    return res.get("msg", "ok" if res.get("ok") else "error")


if __name__ == "__main__":
    print(send(sys.argv[1:]))
