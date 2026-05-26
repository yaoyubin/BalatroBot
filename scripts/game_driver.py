"""Persistent game driver — polls a command file, executes Python, writes result.

Usage:
  uv run python scripts/game_driver.py
  # then write commands to /tmp/cmd.txt, read result from /tmp/result.txt
"""
import json
import os
import sys
import time
import traceback

CMD_FILE = r"C:\Users\Yao\AppData\Local\Temp\balatro_cmd.txt"
RES_FILE = r"C:\Users\Yao\AppData\Local\Temp\balatro_res.txt"
DONE_FILE = r"C:\Users\Yao\AppData\Local\Temp\balatro_done.txt"

# clear stale
for f in (CMD_FILE, RES_FILE, DONE_FILE):
    if os.path.exists(f):
        os.remove(f)

# persistent namespace
ns = {}
exec("from bot.client import BalatroClient", ns)
exec("from datetime import datetime", ns)
exec("import json", ns)
exec("c = BalatroClient()", ns)

print("DRIVER READY", flush=True)

last_mtime = 0
while True:
    if not os.path.exists(CMD_FILE):
        time.sleep(0.3)
        continue
    mtime = os.path.getmtime(CMD_FILE)
    if mtime == last_mtime:
        time.sleep(0.3)
        continue
    last_mtime = mtime
    with open(CMD_FILE, 'r', encoding='utf-8') as f:
        code = f.read()
    if code.strip() == "__QUIT__":
        with open(RES_FILE, 'w', encoding='utf-8') as f:
            f.write("BYE")
        with open(DONE_FILE, 'w') as f:
            f.write("1")
        break
    result = ""
    try:
        # try eval first, then exec
        try:
            val = eval(code, ns)
            result = repr(val) if val is not None else "OK"
        except SyntaxError:
            exec(code, ns)
            result = ns.get('_out', 'OK')
            if not isinstance(result, str):
                result = repr(result)
    except Exception as e:
        result = f"ERROR: {type(e).__name__}: {e}\n{traceback.format_exc()}"
    with open(RES_FILE, 'w', encoding='utf-8') as f:
        f.write(str(result))
    with open(DONE_FILE, 'w') as f:
        f.write(str(time.time()))
