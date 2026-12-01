"""MyPanditji testers (scripts/pj/): the task text, the pay/tag client against a stand-in tester-kit server, the phone setup and the
live view page. Offline. Every adb call goes to a stand-in (the ADB variable): no real phone or emulator is ever touched."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = "com.mypanditji.app.native"
PY = "python" if os.name == "nt" else "python3"
UID = "11111111-2222-3333-4444-555555555555"


def jwt(sub, anon=True):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'none'})}.{enc({'sub': sub, 'is_anonymous': anon, 'exp': int(time.time()) + 3600})}.sig"


FAKE_ADB = '''import os, shutil, sys
a = " ".join(sys.argv[1:])
open(os.environ["FAKE_ADB_LOG"], "a").write(a + "\\n")
if "cat shared_prefs/%(pkg)s_preferences.xml" in a:
    if not os.environ.get("FAKE_NO_GUEST"):
        sys.stdout.write(os.environ["FAKE_PREFS"])
elif "cat shared_prefs/pj.kv.xml" in a:
    if os.path.exists(os.environ["FAKE_KV"]):
        sys.stdout.write(open(os.environ["FAKE_KV"]).read())
elif "cp /data/local/tmp/pj.kv.xml" in a:
    shutil.copy(os.environ["FAKE_PUSHED"], os.environ["FAKE_KV"])
elif sys.argv[1] == "push" and sys.argv[2].endswith("pj.kv.xml") or (sys.argv[1] == "push" and "pj.kv.xml" in a):
    src = sys.argv[2]
    if not os.path.exists(src) and os.name == "nt":  # Git bash's mktemp path (/tmp/...) is not a Windows path
        import subprocess
        src = subprocess.run(["cygpath", "-w", src], capture_output=True, text=True).stdout.strip()
    shutil.copy(src, os.environ["FAKE_PUSHED"])
elif "getprop persist.sys.timezone" in a:
    print("Asia/Kolkata")
elif "date" in a:
    print("09 05 Wednesday 02 December 2026")
elif "screencap" in a:
    sys.stdout.buffer.write(b"\\x89PNG\\r\\n\\x1a\\nfake-screen")
''' % {"pkg": PKG}


class Kit(BaseHTTPRequestHandler):
    calls = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Kit.calls.append((body, dict(self.headers)))
        ok = self.headers.get("x-tester-kit-key") == "k" * 20
        ans = {"ok": True, "tagged": True} if body["action"] == "tag" else {"ok": True, "granted": 100, "balance": 120}
        self.send_response(200 if ok else 403)
        self.end_headers()
        self.wfile.write(json.dumps(ans if ok else {"ok": False, "reason": "forbidden"}).encode())

    def log_message(self, *a):
        pass


class PjTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "fake_adb.py").write_text(FAKE_ADB, encoding="utf-8")
        self.work = self.tmp / "work"
        shutil.copytree(ROOT / "scripts/pj", self.work / "scripts/pj", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "personas.json", self.work / "personas.json")
        self.srv = HTTPServer(("127.0.0.1", 0), Kit)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        Kit.calls = []
        prefs = "{&quot;access_token&quot;:&quot;%s&quot;}" % jwt(UID)
        self.env = dict(os.environ, ADB=f"{PY} {(self.tmp / 'fake_adb.py').as_posix()}", PERSONA="pj_karan", APP_ID=PKG,
                        FAKE_ADB_LOG=str(self.tmp / "adb.log"), FAKE_PREFS=prefs, FAKE_KV=str(self.tmp / "kv"),
                        FAKE_PUSHED=str(self.tmp / "pushed"), PJ_SUPABASE_URL=f"http://127.0.0.1:{self.srv.server_port}",
                        PJ_SUPABASE_ANON_KEY="anon-public", TESTER_KIT_KEY="k" * 20, PJ_NO_LIVEVIEW="1")

    def tearDown(self):
        self.srv.shutdown()

    def py(self, script, *args, **env):
        return subprocess.run([sys.executable, str(self.work / "scripts/pj" / script), *args], cwd=self.work,
                              env=dict(self.env, **env), capture_output=True, text=True, timeout=60)

    def test_personas_map_to_the_founders_people(self):
        people = json.loads((ROOT / "scripts/pj/people.json").read_text(encoding="utf-8"))
        rows = {p["id"]: p for p in json.loads((ROOT / "personas.json").read_text(encoding="utf-8")) if p["id"].startswith("pj_")}
        self.assertEqual(len(rows), len(people))
        self.assertEqual({r["source_id"] for r in rows.values()}, {p["id"] for p in people})
        self.assertEqual(rows["pj_karan"]["source_id"], "karan_f")
        self.assertEqual(rows["pj_nandini"]["source_id"], "nandini_f")
        # the person's own text is never in personas.json: the agent reads that file
        self.assertNotIn("Brewnest", (ROOT / "personas.json").read_text(encoding="utf-8"))

    def test_task_text_is_the_founders_text(self):
        out = self.py("make_task.py")
        self.assertEqual(out.returncode, 0, out.stderr)
        task = (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8")
        people = json.loads((ROOT / "scripts/pj/people.json").read_text(encoding="utf-8"))
        person = next(p for p in people if p["id"] == "karan_f")
        self.assertIn(json.dumps({k: v for k, v in person.items() if k != "id"}, ensure_ascii=False), task)
        self.assertIn("It is now about 9:05 am on Wednesday 02 December 2026 (you have a quiet moment with your tea", task)
        self.assertIn("Your notes file (the one file you may write, at the end): results/pj_karan/visit1.md", task)

    def test_pay_tags_then_grants_and_keeps_secrets_out_of_output(self):
        out = self.py("testerkit.py", "pay", "49")
        self.assertIn("Paid Rs 49: 100 credits", out.stdout, out.stderr)
        self.assertEqual([c[0]["action"] for c in Kit.calls], ["tag", "grant"])
        self.assertEqual(Kit.calls[0][0], {"action": "tag", "tester": "karan_f"})
        self.assertEqual(Kit.calls[1][0]["pack"], 49)
        self.assertTrue(Kit.calls[1][0]["key"].startswith("t"))
        h = {k.lower(): v for k, v in Kit.calls[1][1].items()}
        self.assertEqual(h["x-tester-kit-key"], "k" * 20)
        self.assertTrue(h["authorization"].startswith("Bearer "))
        self.assertNotIn("k" * 20, out.stdout + out.stderr)
        self.assertNotIn("Bearer", out.stdout + out.stderr)
        rec = json.loads((self.work / "results/pj_karan/payments.jsonl").read_text().splitlines()[0])
        self.assertEqual((rec["rupees"], rec["credits"], rec["ok"]), (49, 100, True))
        self.assertEqual((self.work / "results/pj_karan/uid.txt").read_text(), UID)

    def test_pay_refuses_a_price_that_is_not_a_pack_and_a_wrong_key(self):
        self.assertIn("not one of the credit packs", self.py("testerkit.py", "pay", "50").stdout)
        self.assertEqual(Kit.calls, [])
        out = self.py("testerkit.py", "pay", "49", TESTER_KIT_KEY="wrong" * 4)
        self.assertIn("cannot pay yet", out.stdout)  # the kit refused the tag: no payment is attempted
        self.assertFalse((self.work / "results/pj_karan/payments.jsonl").exists())

    def test_no_guest_yet_means_no_payment(self):
        self.assertIn("cannot pay yet", self.py("testerkit.py", "pay", "49", FAKE_NO_GUEST="1").stdout)
        self.assertEqual(Kit.calls, [])

    def test_a_signed_in_account_is_never_tagged(self):
        prefs = "{&quot;access_token&quot;:&quot;%s&quot;}" % jwt(UID, anon=False)
        self.assertEqual(self.py("testerkit.py", "tag", FAKE_PREFS=prefs).returncode, 1)
        self.assertEqual(Kit.calls, [])

    def bash(self):
        b = shutil.which("bash") or ""
        if "system32" in b.lower() or not b:
            self.skipTest("no Git/Linux bash first on PATH")
        return b

    def test_setup_phone(self):
        out = subprocess.run([self.bash(), "scripts/pj/setup_phone.sh"], cwd=self.work, env=self.env, capture_output=True, text=True, timeout=90)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        log = (self.tmp / "adb.log").read_text()
        self.assertIn("pm clear " + PKG, log)
        self.assertIn("cmd alarm set-timezone Asia/Kolkata", log)
        kv = (self.tmp / "kv").read_text()
        self.assertIn('v2.backend">live', kv)
        self.assertIn('v2.engine">persona', kv)
        self.assertRegex(kv, r'v2.debug.androidId">[0-9a-f]{16}<')
        self.assertTrue((self.work / "results/pj_karan/task.txt").exists())
        self.assertNotIn("k" * 20, out.stdout + out.stderr)

    def test_setup_refuses_another_app_and_missing_secrets(self):
        for env in (dict(self.env, APP_ID="com.other.app"), dict(self.env, TESTER_KIT_KEY="")):
            out = subprocess.run([self.bash(), "scripts/pj/setup_phone.sh"], cwd=self.work, env=env, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(out.returncode, 0)
        self.assertFalse((self.tmp / "adb.log").exists())  # nothing was cleared

    def test_live_view_serves_only_the_screen_under_the_token(self):
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        res = self.work / "results/pj_karan"; res.mkdir(parents=True)
        (res / "actions.tsv").write_text("0\tscreen\tx.xml\t1\t2\n1\tadb\tshell\tinput\ttap\t5\t6\n2\ttype\tmy secret birth date\n", encoding="utf-8")
        p = subprocess.Popen([sys.executable, str(self.work / "scripts/pj/liveview.py"), str(port), "a" * 32, "pj_karan"], cwd=self.work, env=self.env)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"{base}/{'a' * 32}/shot.jpg", timeout=2).read()
                    break
                except (urllib.error.URLError, OSError):
                    time.sleep(0.2)
            page = urllib.request.urlopen(f"{base}/{'a' * 32}/").read().decode()
            self.assertIn("pj_karan", page)
            self.assertIn("typing", page)  # the kind of the last action ...
            self.assertNotIn("secret", page)  # ... never what was typed
            self.assertTrue(urllib.request.urlopen(f"{base}/{'a' * 32}/shot.jpg").read())
            for bad in ("/", "/results/pj_karan/actions.tsv", f"/{'b' * 32}/", f"/{'a' * 32}/../personas.json", f"/{'a' * 32}/actions.tsv"):
                with self.assertRaises(urllib.error.HTTPError, msg=bad) as e:
                    urllib.request.urlopen(base + bad)
                self.assertEqual(e.exception.code, 404, bad)
        finally:
            p.kill()
            p.wait()


if __name__ == "__main__":
    unittest.main()
