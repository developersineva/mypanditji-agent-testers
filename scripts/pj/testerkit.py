"""MyPanditji test kit on a CI emulator: the replacement of tag.py + grant.cjs + whoami.py of the founder's own kit.

  python3 scripts/pj/testerkit.py pay <49|99|249|499|999>   the tester's only money command (the agent may run only this one)
  python3 scripts/pj/testerkit.py watch                     background, started by setup_phone.sh: tags the guest once it exists
  python3 scripts/pj/testerkit.py tag                       one try to tag the guest

Env: PERSONA (pj_karan...), PJ_SUPABASE_URL, PJ_SUPABASE_ANON_KEY, TESTER_KIT_KEY (the function's secret).
The guest's session token is read from the debug app's storage (run-as) and sent only to the tester-kit function.
Nothing secret is ever printed or written: not the token, not the kit key.
"""
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request

PACKS = {49: 100, 99: 220, 249: 580, 499: 1200, 999: 2700}  # same table as the function and the founder's phone.py
PKG = "com.mypanditji.app.native"
ADB = shlex.split(os.environ.get("ADB", "adb"))  # the real adb; the tests put a stand-in here
PERSONA = os.environ.get("PERSONA", "")
OUT = os.path.join("results", PERSONA)
UID_FILE = os.path.join(OUT, "uid.txt")


def source_id():
    """pj_karan -> karan_f: the id of the person in the founder's own personas.json (copied in scripts/pj/people.json)."""
    people = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "people.json"), encoding="utf-8"))
    return next(p["id"] for p in people if "pj_" + p["id"].rsplit("_", 1)[0] == PERSONA)


def guest():
    """(user id, is_anonymous, access token, expiry) of the guest signed in on the emulator, or None."""
    r = subprocess.run([*ADB, "shell", f"run-as {PKG} cat shared_prefs/{PKG}_preferences.xml"], capture_output=True, timeout=30)
    x = r.stdout.decode("utf-8", "replace").replace("&quot;", '"')
    found = None
    for tok in re.findall(r'"access_token"\s*:\s*"([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"', x):
        part = tok.split(".")[1]
        part += "=" * (-len(part) % 4)
        try:
            c = json.loads(base64.urlsafe_b64decode(part))
        except (ValueError, json.JSONDecodeError):
            continue
        if c.get("sub"):
            found = (c["sub"], bool(c.get("is_anonymous")), tok, c.get("exp", 0))
    return found


def call(token, body):
    """One call of the tester-kit function. Returns (http status, parsed answer)."""
    url = os.environ["PJ_SUPABASE_URL"].rstrip("/") + "/functions/v1/tester-kit"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "apikey": os.environ["PJ_SUPABASE_ANON_KEY"],
                 "Authorization": f"Bearer {token}", "x-tester-kit-key": os.environ["TESTER_KIT_KEY"],
                 "User-Agent": "mobile-agent-testers/1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except ValueError:
            return e.code, {"ok": False, "reason": "http_" + str(e.code)}
    except (urllib.error.URLError, TimeoutError) as e:
        return 0, {"ok": False, "reason": "network: " + str(getattr(e, "reason", e))[:80]}


def tag():
    """True when the guest is tagged as a test account (uid.txt then holds its id)."""
    if os.path.exists(UID_FILE):
        return True
    g = guest()
    if not g or not g[1] or g[3] < time.time() + 30:  # no guest yet, or a signed-in one, or a token about to expire
        return False
    status, ans = call(g[2], {"action": "tag", "tester": source_id()})
    if status == 200 and ans.get("tagged"):
        os.makedirs(OUT, exist_ok=True)
        with open(UID_FILE, "w") as f:
            f.write(g[0])
        print("guest tagged", g[0][:8], flush=True)
        return True
    print("tag refused:", status, ans.get("reason"), flush=True)
    return False


def watch():
    print("tagger: waiting for the guest to appear", flush=True)
    stop = os.path.join(OUT, "watch.stop")  # run_agent.sh makes it when the agent is done: the step must not wait for this loop
    for _ in range(400):  # about 40 minutes: a visit is shorter
        if os.path.exists(stop):
            return
        if tag():  # prints "guest tagged <id>" once
            return
        time.sleep(6)
    print("tagger: no guest tagged in 40 minutes", flush=True)


def pay(price):
    rupees = int(re.sub(r"[^0-9]", "", price) or 0)
    if rupees not in PACKS:
        print("That is not one of the credit packs (49, 99, 249, 499, 999). A plan cannot be paid on this test phone: "
              "write down what you chose and why.")
        return
    if not tag():
        print("This phone cannot pay yet. Write down what you chose and the price, and carry on.")
        return
    g = guest()
    status, ans = call(g[2], {"action": "grant", "pack": rupees, "key": f"t{int(time.time())}"}) if g else (0, {})
    ok = status == 200 and ans.get("ok") is True
    with open(os.path.join(OUT, "payments.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "rupees": rupees, "credits": PACKS[rupees], "ok": ok,
                            "reason": None if ok else ans.get("reason")}) + "\n")
    print(f"Paid Rs {rupees}: {PACKS[rupees]} credits are on the way. Close the payment page (back) and open your wallet again."
          if ok else "The payment did not go through. Write down what happened.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if not PERSONA:
        sys.exit("PERSONA must be set")
    if cmd == "pay" and len(sys.argv) == 3:
        pay(sys.argv[2])
    elif cmd == "watch":
        watch()
    elif cmd == "tag":
        sys.exit(0 if tag() else 1)
    else:
        sys.exit(__doc__)
