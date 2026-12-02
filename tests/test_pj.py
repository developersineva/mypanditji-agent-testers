"""MyPanditji testers (scripts/pj/): the task text, the pay/tag client against a stand-in tester-kit server, the phone setup and the
live view page. Offline. Every adb call goes to a stand-in (the ADB variable): no real phone or emulator is ever touched."""
import base64
import hashlib
import hmac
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

# A stand-in for `gh`: "release download" copies the file named by FAKE_GH_ENC into --dir, "release create" records its arguments,
# "api" answers a run's jobs and each job's log (a log is public: it holds the tunnel host and never the full link).
FAKE_GH = '''import json, os, shutil, subprocess, sys
a = sys.argv[1:]
open(os.environ["FAKE_GH_LOG"], "a").write(" ".join(a) + "\\n")
def win(p):
    if not os.path.exists(p) and os.name == "nt":
        return subprocess.run(["cygpath", "-w", p], capture_output=True, text=True).stdout.strip()
    return p
if a[:2] == ["release", "download"]:
    shutil.copy(os.environ["FAKE_GH_ENC"], os.path.join(win(a[a.index("--dir") + 1]), "app.apk.enc"))
elif a[0] == "api" and a[-1].endswith("/jobs?per_page=100"):
    print(json.dumps([{"jobs": [{"id": 1, "name": "build"}, {"id": 2, "name": "android (pj_karan, 34)"}, {"id": 3, "name": "android (pj_nandini, 34)"}]}]))
elif a[0] == "api" and a[-1].endswith("/jobs/2/logs"):
    print("2026-12-02T09:00:01Z LIVE VIEW HOST for pj_karan: https://aaa-bbb.trycloudflare.com")
elif a[0] == "api" and a[-1].endswith("/jobs/3/logs"):
    print("2026-12-02T09:00:02Z some line\\n2026-12-02T09:00:03Z LIVE VIEW HOST for pj_nandini: https://ccc-ddd.trycloudflare.com")
'''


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

    # ---- the repo is public: the live view link is keyed, the APK is only ever encrypted ----
    GHX = None

    def gh_env(self, **extra):
        (self.tmp / "fake_gh.py").write_text(FAKE_GH, encoding="utf-8")
        return dict(self.env, GH=f"{PY} {(self.tmp / 'fake_gh.py').as_posix()}", FAKE_GH_LOG=str(self.tmp / "gh.log"), **extra)

    def test_live_view_token_is_an_hmac_of_run_and_persona(self):
        key = "k-live-view-" + "x" * 20
        want = hmac.new(key.encode(), b"123456:pj_karan", hashlib.sha256).hexdigest()[:32]
        out = self.py("liveview_links.py", "--token", "123456", "pj_karan", LIVE_VIEW_KEY=key)
        self.assertEqual(out.stdout.strip(), want, out.stderr)
        self.assertRegex(want, r"^[0-9a-f]{32}$")
        self.assertNotEqual(self.py("liveview_links.py", "--token", "123456", "pj_nandini", LIVE_VIEW_KEY=key).stdout.strip(), want)
        self.assertNotEqual(self.py("liveview_links.py", "--token", "123457", "pj_karan", LIVE_VIEW_KEY=key).stdout.strip(), want)
        self.assertNotEqual(self.py("liveview_links.py", "--token", "123456", "pj_karan", LIVE_VIEW_KEY=key + "y").stdout.strip(), want)
        self.assertNotIn(key, out.stdout + out.stderr)
        self.assertNotEqual(self.py("liveview_links.py", "--token", "1", "pj_karan", LIVE_VIEW_KEY="").returncode, 0)  # no key, no token

    def test_liveview_links_builds_full_links_from_the_hosts_in_the_logs(self):
        key = "k-live-view-" + "x" * 20
        out = self.py("liveview_links.py", "777", **self.gh_env(LIVE_VIEW_KEY=key))
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = dict(l.split("\t") for l in out.stdout.splitlines())
        for persona, host in (("pj_karan", "aaa-bbb"), ("pj_nandini", "ccc-ddd")):
            t = hmac.new(key.encode(), f"777:{persona}".encode(), hashlib.sha256).hexdigest()[:32]
            self.assertEqual(rows[persona], f"https://{host}.trycloudflare.com/{t}/")
        self.assertEqual(len(rows), 2)  # the non-pj job is skipped
        self.assertNotEqual(self.py("liveview_links.py", "777", LIVE_VIEW_KEY="").returncode, 0)

    def test_live_view_log_never_prints_the_link_and_needs_the_key(self):
        sh = (ROOT / "scripts/pj/liveview.sh").read_text(encoding="utf-8")
        for line in sh.splitlines():
            if not line.lstrip().startswith("#") and "echo" in line:
                self.assertNotIn("$TOKEN", line)  # nothing that goes to the log or the step summary holds the path
        self.assertNotIn("openssl rand", sh)  # no random fallback: the path always comes from the key
        out = subprocess.run([self.bash(), "scripts/pj/liveview.sh"], cwd=self.work, env=dict(self.env, LIVE_VIEW_KEY=""), capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0)
        self.assertIn("live view for pj_karan is off", out.stdout)  # without the key there is no tunnel and no link

    def make_apk(self):
        apk = self.tmp / "app.apk"
        apk.write_bytes(b"PK\x03\x04" + b"fake debug apk " * 100)
        return apk

    def test_upload_apk_puts_only_the_encrypted_file_in_the_release(self):
        if not shutil.which("openssl"):
            self.skipTest("no openssl")
        pw = "pass-" + "z" * 24
        env = self.gh_env(ARTIFACT_PASSPHRASE=pw)
        apk = self.make_apk().as_posix()
        out = subprocess.run([self.bash(), "scripts/pj/upload_apk.sh", "pj-apk-test", apk], cwd=self.work, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        call = (self.tmp / "gh.log").read_text()
        self.assertIn("release create pj-apk-test", call)
        self.assertIn("app.apk.enc", call)
        self.assertNotIn(".apk", call.replace("app.apk.enc", ""))  # no plain .apk is attached
        self.assertNotIn(pw, out.stdout + out.stderr + call)
        refused = subprocess.run([self.bash(), "scripts/pj/upload_apk.sh", "t", apk], cwd=self.work, env=dict(env, ARTIFACT_PASSPHRASE=""), capture_output=True, text=True, timeout=30)
        self.assertNotEqual(refused.returncode, 0)  # no passphrase, no upload

    def test_fetch_apk_downloads_and_decrypts_the_release_file(self):
        if not shutil.which("openssl"):
            self.skipTest("no openssl")
        pw = "pass-" + "z" * 24
        apk = self.make_apk()
        enc = self.tmp / "app.apk.enc"
        subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", str(apk), "-out", str(enc), "-pass", "env:ARTIFACT_PASSPHRASE"],
                       env=dict(os.environ, ARTIFACT_PASSPHRASE=pw), check=True)
        self.assertNotIn(b"fake debug apk", enc.read_bytes())  # what a release holds is unreadable
        env = self.gh_env(ARTIFACT_PASSPHRASE=pw, FAKE_GH_ENC=str(enc), GH_REPO="owner/repo")
        outfile = self.work / "pj.apk"
        run = lambda e: subprocess.run([self.bash(), "scripts/pj/fetch_apk.sh", "pj-apk-test", "pj.apk"], cwd=self.work, env=e, capture_output=True, text=True, timeout=60)
        ok = run(env)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(outfile.read_bytes(), apk.read_bytes())  # the same bytes as the original
        self.assertIn("--pattern app.apk.enc", (self.tmp / "gh.log").read_text())
        self.assertNotIn(pw, ok.stdout + ok.stderr)
        outfile.unlink()
        bad = run(dict(env, ARTIFACT_PASSPHRASE="wrong-" + "q" * 24))
        self.assertNotEqual(bad.returncode, 0)  # a wrong passphrase leaves no APK behind
        self.assertFalse(outfile.exists() or (self.work / "pj.apk.part").exists())
        self.assertNotEqual(run(dict(env, ARTIFACT_PASSPHRASE="")).returncode, 0)

    def test_workflow_wires_the_two_secrets_to_the_right_steps(self):
        wf = (ROOT / ".github/workflows/agent-testers.yml").read_text(encoding="utf-8")
        self.assertIn("LIVE_VIEW_KEY: ${{ startsWith(matrix.persona, 'pj_') && secrets.LIVE_VIEW_KEY || '' }}", wf)
        self.assertIn("ARTIFACT_PASSPHRASE: ${{ inputs.android_build != '' && secrets.ARTIFACT_PASSPHRASE || '' }}", wf)


if __name__ == "__main__":
    unittest.main()
