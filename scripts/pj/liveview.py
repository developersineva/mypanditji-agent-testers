"""Live view of one phone: a tiny web page with the emulator's screen, refreshed every ~2 seconds.
Usage: python3 scripts/pj/liveview.py <port> <token> <persona>     (started by scripts/pj/liveview.sh)

It serves exactly two things, both only under /<token>/ : the page, and the current screenshot (shot.jpg). Anything else is a 404.
The page shows the tester id, the screenshot and the KIND of the last action (tap, swipe, type...), never what was typed.
Listens on 127.0.0.1 only: the Cloudflare tunnel started by liveview.sh is the one way in.
It never touches the phone except for the screenshot, and stops by itself when the emulator is gone or after 3 hours."""
import io
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, TOKEN, PERSONA = int(sys.argv[1]), sys.argv[2], sys.argv[3]
ADB = shlex.split(os.environ.get("ADB", "adb"))
LOG = os.path.join("results", PERSONA, "actions.tsv")
MAX_SECONDS = 3 * 3600
state = {"shot": b"", "at": 0.0}

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Live view {tid}</title>
<style>body{{font:16px system-ui;margin:0;padding:16px;background:#111;color:#eee;text-align:center}}img{{max-width:100%;max-height:82vh;border-radius:12px}}
small{{color:#999}}</style></head><body><h3>{tid}</h3><img id="s" src="shot.jpg" alt="the phone">
<p id="a">{action}</p><small>refreshes every 2 seconds</small>
<script>
async function tick(){{try{{const r=await fetch('state?'+Date.now());const j=await r.json();document.getElementById('a').textContent=j.action;
document.getElementById('s').src='shot.jpg?'+Date.now();}}catch(e){{}}setTimeout(tick,2000);}}setTimeout(tick,2000);
</script></body></html>"""


def last_action():
    """The kind of the last thing the tester did, from the action log: no typed text, no screen contents."""
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()[-40:]
    except OSError:
        return "starting"
    for line in reversed(lines):
        p = line.split("\t")
        if len(p) > 1 and p[1] == "type":
            return "typing"
        if len(p) > 1 and p[1] == "screen":
            return "looking at the screen"
        if len(p) > 5 and p[1] == "adb":
            m = re.search(r"\b(tap|swipe|keyevent|monkey)\b", " ".join(p[2:]))
            if m:
                return {"tap": "tapping", "swipe": "scrolling / swiping", "keyevent": "pressing a key", "monkey": "opening the app"}[m.group(1)]
    return "working"


def grab():
    """One screenshot, shrunk to a small JPEG (Pillow is installed on the runner; without it the PNG is served as it is)."""
    r = subprocess.run([*ADB, "exec-out", "screencap", "-p"], capture_output=True, timeout=15)
    png = r.stdout[r.stdout.find(b"\x89PNG"):] if b"\x89PNG" in r.stdout else b""
    if not png:
        return None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(png)).convert("RGB")
        im.thumbnail((540, 1200))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=70)
        return out.getvalue()
    except Exception:
        return png


def loop():
    started, misses = time.time(), 0
    while time.time() - started < MAX_SECONDS:
        try:
            shot = grab()
        except (subprocess.TimeoutExpired, OSError):
            shot = None
        if shot:
            state["shot"], state["at"], misses = shot, time.time(), 0
        else:
            misses += 1
            if misses >= 5:  # the emulator is gone: the job is ending
                break
        time.sleep(2)
    os._exit(0)


class H(BaseHTTPRequestHandler):
    def reply(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        base = f"/{TOKEN}/"
        if not path.startswith(base):
            return self.reply(404, "text/plain", b"not found")
        what = path[len(base):]
        if what == "":
            self.reply(200, "text/html; charset=utf-8", PAGE.format(tid=PERSONA, action=last_action()).encode())
        elif what == "shot.jpg" and state["shot"]:
            self.reply(200, "image/jpeg" if state["shot"][:2] == b"\xff\xd8" else "image/png", state["shot"])
        elif what == "state":
            self.reply(200, "application/json", ('{"action": "%s"}' % last_action()).encode())
        else:
            self.reply(404, "text/plain", b"not found")

    def log_message(self, *a):  # nothing in the log: the path holds the token
        pass


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
