"""Live terminal feed of the dashboard: prints every log entry the moment the server makes it.

    python sim/watch.py                     # default http://localhost:8000
    python sim/watch.py --url http://192.168.1.10:8000
Reads the same Server-Sent Events stream (/api/stream) that the admin page uses.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request

COLOURS = {"offer": "33", "unit": "36", "alert": "91", "merge": "95", "duplicate": "90", "suggest": "96", "route": "94", "assign": "93",
           "status": "92", "callback": "93", "note": "97", "reset": "90"}


def show(e: dict) -> None:
    c = COLOURS.get(e["kind"], "0")
    print(f"\033[{c}m[{e['at'][11:19]}] {e['kind'].upper():9} {e.get('event_id') or '-':8}  {e['text']}\033[0m",
          flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:8000")
    args = ap.parse_args()
    os.system("")  # enables ANSI colours in the Windows console
    base = args.url.rstrip("/")
    with urllib.request.urlopen(f"{base}/api/log", timeout=5) as r:
        history = json.load(r)
    print(f"--- {len(history)} earlier log entries ---")
    for e in history:
        show(e)
    print("--- live (Ctrl+C to stop) ---", flush=True)
    while True:
        try:
            with urllib.request.urlopen(f"{base}/api/stream", timeout=30) as r:
                event = "message"
                for raw in r:
                    line = raw.decode("utf-8").rstrip("\r\n")
                    if line.startswith("event: "):
                        event = line[7:]
                    elif line.startswith("data: ") and event == "message":
                        show(json.loads(line[6:]))
                    elif not line:
                        event = "message"  # blank line ends an SSE message; fleet position pushes are skipped
        except KeyboardInterrupt:
            return
        except OSError as err:
            print(f"\033[90m(connection lost: {err}; retrying in 2 s)\033[0m", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
