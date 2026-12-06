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
if sys.argv[1] == "exec-out" and "tar cf" in a:
    sys.stdout.buffer.write(open(os.environ["FAKE_APPTAR_SRC"], "rb").read())
elif sys.argv[1] == "push" and "pj.appdata.tar" in a:
    shutil.copy(sys.argv[2], os.environ["FAKE_APPTAR_PUSHED"])
elif "tar xf" in a:
    import tarfile
    with tarfile.open(os.environ["FAKE_APPTAR_PUSHED"]) as t:
        open(os.environ["FAKE_KV"], "wb").write(t.extractfile("shared_prefs/pj.kv.xml").read())
elif "cat shared_prefs/%(pkg)s_preferences.xml" in a:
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
    name = a[a.index("--pattern") + 1]
    d = win(a[a.index("--dir") + 1])
    os.makedirs(d, exist_ok=True)
    shutil.copy(os.environ["FAKE_GH_REVISIT"] if name == "revisit.json.enc" else os.environ["FAKE_GH_ENC"], os.path.join(d, name))
elif a[:2] == ["run", "download"]:
    if os.environ.get("FAKE_GH_NO_ARTIFACT") or os.environ.get("FAKE_GH_DOWNLOAD_FAILS"):
        sys.exit(1)
    d = win(a[a.index("-D") + 1])
    os.makedirs(d, exist_ok=True)
    shutil.copy(os.environ["FAKE_GH_APPDATA"], os.path.join(d, "appdata.tar.enc"))
elif a[:2] == ["release", "view"]:
    sys.exit(1 if os.environ.get("FAKE_GH_NO_RELEASE") else 0)
elif a[:2] == ["release", "upload"]:
    shutil.copy(win(a[3]), os.environ["FAKE_GH_UPLOADED"])
elif a[0] == "api" and "/artifacts?name=" in a[1]:
    print(0 if os.environ.get("FAKE_GH_NO_ARTIFACT") else 1)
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
                        FAKE_PUSHED=str(self.tmp / "pushed"), FAKE_APPTAR_PUSHED=str(self.tmp / "pushed.tar"), PJ_SUPABASE_URL=f"http://127.0.0.1:{self.srv.server_port}",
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
        env = self.gh_env(PJ_APK_KEY=pw)
        apk = self.make_apk().as_posix()
        out = subprocess.run([self.bash(), "scripts/pj/upload_apk.sh", "pj-apk-test", apk], cwd=self.work, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        call = (self.tmp / "gh.log").read_text()
        self.assertIn("release create pj-apk-test", call)
        self.assertIn("app.apk.enc", call)
        self.assertNotIn(".apk", call.replace("app.apk.enc", ""))  # no plain .apk is attached
        self.assertNotIn(pw, out.stdout + out.stderr + call)
        refused = subprocess.run([self.bash(), "scripts/pj/upload_apk.sh", "t", apk], cwd=self.work, env=dict(env, PJ_APK_KEY=""), capture_output=True, text=True, timeout=30)
        self.assertNotEqual(refused.returncode, 0)  # no passphrase, no upload

    def test_fetch_apk_downloads_and_decrypts_the_release_file(self):
        if not shutil.which("openssl"):
            self.skipTest("no openssl")
        pw = "pass-" + "z" * 24
        apk = self.make_apk()
        enc = self.tmp / "app.apk.enc"
        subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", str(apk), "-out", str(enc), "-pass", "env:PJ_APK_KEY"],
                       env=dict(os.environ, PJ_APK_KEY=pw), check=True)
        self.assertNotIn(b"fake debug apk", enc.read_bytes())  # what a release holds is unreadable
        env = self.gh_env(PJ_APK_KEY=pw, FAKE_GH_ENC=str(enc), GH_REPO="owner/repo")
        outfile = self.work / "pj.apk"
        run = lambda e: subprocess.run([self.bash(), "scripts/pj/fetch_apk.sh", "pj-apk-test", "pj.apk"], cwd=self.work, env=e, capture_output=True, text=True, timeout=60)
        ok = run(env)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(outfile.read_bytes(), apk.read_bytes())  # the same bytes as the original
        self.assertIn("--pattern app.apk.enc", (self.tmp / "gh.log").read_text())
        self.assertNotIn(pw, ok.stdout + ok.stderr)
        outfile.unlink()
        bad = run(dict(env, PJ_APK_KEY="wrong-" + "q" * 24))
        self.assertNotEqual(bad.returncode, 0)  # a wrong passphrase leaves no APK behind
        self.assertFalse(outfile.exists() or (self.work / "pj.apk.part").exists())
        self.assertNotEqual(run(dict(env, PJ_APK_KEY="")).returncode, 0)

    def test_workflow_wires_the_two_secrets_to_the_right_steps(self):
        wf = (ROOT / ".github/workflows/agent-testers.yml").read_text(encoding="utf-8")
        self.assertIn("LIVE_VIEW_KEY: ${{ startsWith(matrix.persona, 'pj_') && secrets.LIVE_VIEW_KEY || '' }}", wf)
        self.assertIn("PJ_APK_KEY: ${{ inputs.android_build != '' && secrets.PJ_APK_KEY || '' }}", wf)

    # ---- returning testers: the app data is kept encrypted, put back before the app opens, and the task says "visit N" ----
    KEY = "appdata-key-" + "q" * 24
    SWITCHES = ('<map><string name="v2.engine">persona</string><string name="v2.backend">live</string>'
                '<string name="v2.debug.androidId">%s</string></map>')

    def app_tar(self, name="app.tar", device_id="feedfacecafe1234", kv=True):
        """A tar like the one `run-as tar` makes of the debug app: the device-id switch file and a database."""
        import io
        import tarfile
        path = self.tmp / name
        members = [("databases/chat.db", b"chat history marker xyz")]
        if kv:
            members.append(("shared_prefs/pj.kv.xml", (self.SWITCHES % device_id).encode()))
        with tarfile.open(path, "w") as t:
            for member, data in members:
                info = tarfile.TarInfo(member)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        return path

    def need_openssl(self):
        if not shutil.which("openssl"):
            self.skipTest("no openssl")

    def ssl_enc(self, src, dst, key=None):
        subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", str(src), "-out", str(dst), "-pass", "env:K"],
                       env=dict(os.environ, K=key or self.KEY), check=True)
        return dst

    def appdata(self, *args, key=None, **env):
        """appdata.sh with the stand-in adb and gh. key: the secret as the workflow gives it (a key file made in Git Bash ends in CRLF)."""
        e = self.gh_env(FAKE_APPTAR_SRC=str(self.tmp / "src.tar"), FAKE_APPTAR_PUSHED=str(self.tmp / "pushed.tar"), GH_REPO="owner/repo",
                        PJ_APPDATA_KEY=self.KEY + "\r\n" if key is None else key, **env)
        return subprocess.run([self.bash(), "scripts/pj/appdata.sh", *args], cwd=self.work, env=e, capture_output=True, text=True, timeout=90)

    def entry(self, **kw):
        return {"visit": 2, "score": "6", "asked": "1. A PDF button on the kundli page. From 6 to 8.",
                "text": "visit 2; last time you rated 6/10 and asked for: 1. A PDF button on the kundli page. From 6 to 8.", **kw}

    def test_app_data_encrypt_decrypt_round_trip(self):
        self.need_openssl()
        tar = self.app_tar()
        out = self.appdata("encrypt", str(tar), str(self.tmp / "a.enc"))  # the key has a CRLF at its end: it is stripped
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        blob = (self.tmp / "a.enc").read_bytes()
        self.assertNotIn(b"chat history marker", blob)  # what is uploaded is unreadable
        self.assertNotIn(b"feedfacecafe1234", blob)
        out = self.appdata("decrypt", str(self.tmp / "a.enc"), str(self.tmp / "back.tar"), key=self.KEY)  # a clean key opens it too
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual((self.tmp / "back.tar").read_bytes(), tar.read_bytes())
        self.assertNotIn(self.KEY, out.stdout + out.stderr)
        bad = self.appdata("decrypt", str(self.tmp / "a.enc"), str(self.tmp / "bad.tar"), key="wrong-" + "w" * 24)
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse((self.tmp / "bad.tar").exists() or (self.tmp / "bad.tar.part").exists())  # a wrong key leaves nothing
        self.assertNotEqual(self.appdata("encrypt", str(tar), str(self.tmp / "n.enc"), key="").returncode, 0)  # no key, no file
        self.assertFalse((self.tmp / "n.enc").exists())

    def test_pull_keeps_the_device_id_and_encrypt_saved_never_leaves_a_plain_file(self):
        self.need_openssl()
        shutil.copy(self.app_tar(), self.tmp / "src.tar")
        out = self.appdata("pull", "appdata.raw/pj_karan.tar")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        log = (self.tmp / "adb.log").read_text()
        self.assertIn("am force-stop " + PKG, log)  # the database is closed before it is copied
        self.assertIn("exec-out run-as " + PKG, log)
        raw = self.work / "appdata.raw/pj_karan.tar"
        self.assertEqual(raw.read_bytes(), (self.tmp / "src.tar").read_bytes())
        out = self.appdata("encrypt-saved", PERSONA="pj_karan")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        enc = self.work / "appdata.enc/appdata.tar.enc"
        self.assertTrue(enc.stat().st_size > 0)
        self.assertNotIn(b"chat history marker", enc.read_bytes())
        self.assertFalse(raw.exists())  # the plain tar is gone
        self.assertNotIn(self.KEY, out.stdout + out.stderr)
        # no key: nothing is encrypted, nothing is kept, and the run does not fail
        shutil.rmtree(self.work / "appdata.enc")
        self.appdata("pull", "appdata.raw/pj_karan.tar")
        out = self.appdata("encrypt-saved", PERSONA="pj_karan", key="")
        self.assertEqual(out.returncode, 0)
        self.assertIn("NOT kept", out.stdout)
        self.assertFalse((self.work / "appdata.enc").exists() or raw.exists())
        # data with no device-id switch inside is refused: the server would see another phone
        shutil.copy(self.app_tar(kv=False), self.tmp / "src.tar")
        out = self.appdata("pull", "appdata.raw/pj_nokv.tar")
        self.assertNotEqual(out.returncode, 0)
        self.assertFalse((self.work / "appdata.raw/pj_nokv.tar").exists())

    def test_fetch_downloads_and_decrypts_the_last_visit(self):
        self.need_openssl()
        tar = self.app_tar()
        js = self.tmp / "revisit.json"
        js.write_text(json.dumps({"pj_karan": self.entry()}), encoding="utf-8")
        e = dict(FAKE_GH_APPDATA=str(self.ssl_enc(tar, self.tmp / "appdata.tar.enc")),
                 FAKE_GH_REVISIT=str(self.ssl_enc(js, self.tmp / "revisit.json.enc")))
        out = self.appdata("fetch", PERSONA="pj_karan", PREV_RUN="555", REVISIT_TAG="rev-1", **e)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual((self.work / "prev/appdata.tar").read_bytes(), tar.read_bytes())
        self.assertEqual(json.loads((self.work / "prev/revisit.json").read_text(encoding="utf-8")), {"pj_karan": self.entry()})
        gh = (self.tmp / "gh.log").read_text()
        self.assertIn("run download 555", gh)
        self.assertIn("-n appdata-pj_karan", gh)
        self.assertIn("release download rev-1", gh)
        self.assertNotIn(self.KEY, out.stdout + out.stderr + gh)
        # no saved data for this person in that run: a fresh visit, said in the log, and the revisit text is still there
        out = self.appdata("fetch", PERSONA="pj_karan", PREV_RUN="555", REVISIT_TAG="rev-1", FAKE_GH_NO_ARTIFACT="1", **e)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("FRESH visit", out.stdout)
        self.assertFalse((self.work / "prev/appdata.tar").exists())
        self.assertTrue((self.work / "prev/revisit.json").exists())
        # the artifact is there but GitHub refuses the download (round 8: "503 Egress is over the account limit"): retried,
        # then the job stops instead of a fresh visit that would lose the person's data
        out = self.appdata("fetch", PERSONA="pj_karan", PREV_RUN="555", FAKE_GH_DOWNLOAD_FAILS="1", APPDATA_RETRY_WAITS="0 0", **e)
        self.assertNotEqual(out.returncode, 0)
        self.assertNotIn("FRESH visit", out.stdout)
        self.assertIn("could not be downloaded (3 tries", out.stderr)
        self.assertFalse((self.work / "prev/appdata.tar").exists())
        self.assertEqual((self.tmp / "gh.log").read_text().count("artifacts?name=appdata-pj_karan"), 4)  # 3 here + 1 above
        # a wrong or missing key stops the job instead of making a visit with the wrong story
        for k in ("wrong-" + "w" * 24, ""):
            out = self.appdata("fetch", PERSONA="pj_karan", PREV_RUN="555", key=k, **e)
            self.assertNotEqual(out.returncode, 0)
            self.assertFalse((self.work / "prev/appdata.tar").exists())

    def setup_returning(self, tar, with_json=True, **extra):
        (self.work / "prev").mkdir(exist_ok=True)
        if tar is not None:
            shutil.copy(tar, self.work / "prev/appdata.tar")
        if with_json:
            (self.work / "prev/revisit.json").write_text(json.dumps({"pj_karan": self.entry()}), encoding="utf-8")
        env = dict(self.env, FAKE_APPTAR_PUSHED=str(self.tmp / "pushed.tar"), PREV_RUN="555", **extra)
        return subprocess.run([self.bash(), "scripts/pj/setup_phone.sh"], cwd=self.work, env=env, capture_output=True, text=True, timeout=120)

    def test_setup_restores_the_saved_data_when_prev_run_is_set(self):
        out = self.setup_returning(self.app_tar())
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("RETURNING visit", out.stdout)
        log = (self.tmp / "adb.log").read_text()
        self.assertEqual(log.count("pm clear " + PKG), 1)
        self.assertIn("tar xf /data/local/tmp/pj.appdata.tar", log)
        self.assertIn("cmd alarm set-timezone Asia/Kolkata", log)  # India time stays
        self.assertFalse((self.tmp / "pushed").exists())  # no new device id is written ...
        self.assertIn("feedfacecafe1234", (self.tmp / "kv").read_text())  # ... the saved one is the one the app reads
        self.assertTrue((self.work / "results/pj_karan/watch.log").exists())  # the guest is tagged again (saved data may hold none)
        task = (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8")
        self.assertIn("This is a LATER visit (visit 2)", task)
        self.assertIn("results/pj_karan/visit2.md", task)
        self.assertIn("with everything you left in it last time", task)
        self.assertFalse((self.work / "prev/appdata.tar").exists() or (self.work / "prev/revisit.json").exists())  # nothing decrypted stays

    def test_setup_without_saved_data_falls_back_to_a_fresh_visit_and_says_so(self):
        out = self.setup_returning(None)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("FRESH visit", out.stdout)
        self.assertRegex((self.tmp / "kv").read_text(), r'v2.debug.androidId">[0-9a-f]{16}<')  # a new device id, as today
        self.assertTrue((self.tmp / "pushed").exists())
        task = (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8")
        self.assertIn("This is a LATER visit (visit 2)", task)  # the person still remembers what they asked for ...
        self.assertIn("remembers nothing of last time", task)  # ... but the phone does not
        # saved data that cannot be put back (no device-id switch inside) is also a fresh visit, never half a restore
        (self.tmp / "kv").unlink(missing_ok=True)
        (self.tmp / "adb.log").unlink()
        out = self.setup_returning(self.app_tar(kv=False))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("FRESH visit", out.stdout)
        self.assertEqual((self.tmp / "adb.log").read_text().count("pm clear " + PKG), 2)  # cleared again before the fresh start

    def test_setup_without_prev_run_is_the_fresh_visit_it_always_was(self):
        out = subprocess.run([self.bash(), "scripts/pj/setup_phone.sh"], cwd=self.work, env=self.env, capture_output=True, text=True, timeout=90)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("FRESH visit", out.stdout)
        self.assertNotIn("tar xf", (self.tmp / "adb.log").read_text())
        task = (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8")
        self.assertIn("This is your FIRST visit (visit 1)", task)
        self.assertIn("results/pj_karan/visit1.md", task)

    def test_make_task_writes_a_later_visit_from_the_pack(self):
        (self.work / "prev").mkdir()
        (self.work / "prev/revisit.json").write_text(json.dumps({"pj_karan": self.entry(visit=3), "pj_other": self.entry()}), encoding="utf-8")
        out = self.py("make_task.py", RETURNING="1")
        self.assertEqual(out.returncode, 0, out.stderr)
        task = (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8")
        self.assertIn("This is a LATER visit (visit 3). It is now about 9:05 am on Wednesday 02 December 2026", task)
        self.assertIn("Last time (visit 2) you rated the app 6/10 and asked for this:\n1. A PDF button on the kundli page. From 6 to 8.", task)
        self.assertIn("Your notes file (the one file you may write, at the end): results/pj_karan/visit3.md", task)
        self.assertIn("start with the one line the brief asks for about last time's change", task)
        self.assertNotIn("FIRST visit", task)
        self.assertNotIn("pj_other", task)
        # only the text field (an older pack): it is used as it is
        (self.work / "prev/revisit.json").write_text(json.dumps({"pj_karan": {"visit": 2, "text": "visit 2; last time you rated 4/10 and asked for: X"}}), encoding="utf-8")
        self.py("make_task.py")
        task = (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8")
        self.assertIn("visit 2; last time you rated 4/10 and asked for: X", task)
        self.assertIn("results/pj_karan/visit2.md", task)
        # no pack, no restore: the first visit, word for word as before
        (self.work / "prev/revisit.json").unlink()
        self.py("make_task.py")
        self.assertIn("This is your FIRST visit (visit 1).", (self.work / "results/pj_karan/task.txt").read_text(encoding="utf-8"))
        (self.work / "prev/revisit.json").write_text(json.dumps({"pj_karan": {"visit": 1, "text": "x"}}), encoding="utf-8")
        self.assertNotEqual(self.py("make_task.py").returncode, 0)  # a later visit is never visit 1

    NOTES = """# Visit 1, Anjali

## 6. Faults
- Overall the app is slow (low)

## 7. Scorecard
- Ease of use: 7. Easy questions.
- Overall: 6. Would not pay Rs 499; might return for the free daily question.

## 8. What would make it a 9 or 10 for me
1. A "PDF / WhatsApp" button on the kundli page. From 6 to 8.
2. A "Dosh" section in simple Hindi. From 8 to 9.

## 9. Anything else
not part of the ask
"""

    def rounds(self):
        base = self.tmp / "loops"
        for sid, files in (("anjali_f", {"visit1.md": self.NOTES}),
                           ("nandini_f", {"visit1.md": self.NOTES, "visit2.md": self.NOTES.replace("- Overall: 6.", "- Overall: 8.").replace("PDF", "NEWPDF")}),
                           ("broken_f", {"visit1.md": "# no scorecard\n"})):
            d = base / sid / "loop-05-github" / "run"
            d.mkdir(parents=True)
            for n, t in files.items():
                (d / n).write_text(t, encoding="utf-8")
        return (base / "*" / "loop-05-github").as_posix()

    def load_pack(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("revisit_pack", ROOT / "scripts/pj/revisit_pack.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_revisit_pack_builds_the_json_from_the_notes(self):
        glob_ = self.rounds()
        pack, problems = self.load_pack().build(glob_)
        self.assertEqual(sorted(pack), ["pj_anjali", "pj_nandini"])
        a = pack["pj_anjali"]
        self.assertEqual((a["visit"], a["score"]), (2, "6"))
        self.assertEqual(a["asked"], '1. A "PDF / WhatsApp" button on the kundli page. From 6 to 8.\n2. A "Dosh" section in simple Hindi. From 8 to 9.')
        self.assertEqual(a["text"], "visit 2; last time you rated 6/10 and asked for: " + a["asked"])
        self.assertNotIn("not part of the ask", a["asked"])  # section 8 ends at the next heading
        n = pack["pj_nandini"]
        self.assertEqual((n["visit"], n["score"]), (3, "8"))  # the highest visit<N>.md is the last one, the next is N+1
        self.assertIn("NEWPDF", n["asked"])
        self.assertEqual(len(problems), 1)  # the folder with no scorecard is named, not guessed
        self.assertIn("broken_f", problems[0])
        # the same pack goes through the command line (--dry prints it, uploads nothing)
        out = self.py("revisit_pack.py", glob_, "t", "--dry", **self.gh_env())
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout[out.stdout.index("{\n"):]), pack)
        self.assertFalse((self.tmp / "gh.log").exists())

    def test_revisit_pack_adds_where_the_change_is(self):
        glob_ = self.rounds()
        pack, problems = self.load_pack().build(glob_, {"pj_anjali": "Kundli page, top: 'Kundli PDF · 70 credits' ", "pj_nobody": "x"})
        a = pack["pj_anjali"]
        self.assertTrue(a["asked"].startswith('1. A "PDF / WhatsApp" button'))  # last time's ask stays first and whole
        self.assertTrue(a["asked"].endswith("\n\nWhere the makers say it is in the app now: Kundli page, top: 'Kundli PDF · 70 credits'"))
        self.assertNotIn("Where the makers", pack["pj_nandini"]["asked"])  # no line for someone the file does not name
        self.assertTrue(any("pj_nobody" in p for p in problems))  # a name with no notes is said, not dropped quietly
        w = self.tmp / "where.json"
        w.write_text(json.dumps({"pj_nandini": "Home, top card"}), encoding="utf-8")
        out = self.py("revisit_pack.py", glob_, "t", "--dry", "--where", str(w), **self.gh_env())
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Where the makers say it is in the app now: Home, top card", json.loads(out.stdout[out.stdout.index("{\n"):])["pj_nandini"]["asked"])

    def test_revisit_pack_uploads_only_the_encrypted_file(self):
        self.need_openssl()
        glob_ = self.rounds()
        up = self.tmp / "uploaded.enc"
        env = self.gh_env(PJ_APPDATA_KEY=self.KEY + "\r\n", FAKE_GH_UPLOADED=str(up), FAKE_GH_NO_RELEASE="1")
        out = self.py("revisit_pack.py", glob_, "rev-1", **env)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)  # exit 1: one folder was skipped, the rest went up
        gh = (self.tmp / "gh.log").read_text()
        self.assertIn("release create rev-1", gh)  # the release was not there
        self.assertIn("release upload rev-1", gh)
        self.assertIn("revisit.json.enc", gh)
        blob = up.read_bytes()
        self.assertNotIn(b"PDF", blob)  # unreadable
        self.assertNotIn(b"pj_anjali", blob)
        self.assertNotIn(self.KEY, out.stdout + out.stderr + gh)
        plain = self.tmp / "plain.json"
        subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", str(up), "-out", str(plain), "-pass", "env:K"], env=dict(os.environ, K=self.KEY), check=True)
        self.assertEqual(sorted(json.loads(plain.read_text(encoding="utf-8"))), ["pj_anjali", "pj_nandini"])  # the runner's decrypt line opens it
        # no key: nothing is sent at all
        (self.tmp / "gh.log").unlink()
        out = self.py("revisit_pack.py", glob_, "rev-1", **dict(env, PJ_APPDATA_KEY=""))
        self.assertNotEqual(out.returncode, 0)
        self.assertFalse((self.tmp / "gh.log").exists())

    def test_export_handles_every_visit_file(self):
        src = self.work / "runs/1/pj_karan/results/pj_karan"
        src.mkdir(parents=True)
        (src / "visit1.md").write_text("one", encoding="utf-8")
        (src / "visit2.md").write_text("two", encoding="utf-8")
        (src / "task.txt").write_text("t", encoding="utf-8")
        (src / "01.png").write_bytes(b"png")
        only = self.work / "runs/1/pj_nandini/results/pj_nandini"
        only.mkdir(parents=True)
        (only / "visit3.md").write_text("three", encoding="utf-8")
        out = subprocess.run([self.bash(), "scripts/pj/export.sh", "runs/1", "out"], cwd=self.work, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual((self.work / "out/karan_f/run/visit2.md").read_text(), "two")
        self.assertEqual((self.work / "out/karan_f/run/visit1.md").read_text(), "one")
        self.assertEqual((self.work / "out/nandini_f/run/visit3.md").read_text(), "three")
        self.assertNotIn("NO visit", out.stdout)

    def test_workflow_wires_the_returning_testers(self):
        wf = (ROOT / ".github/workflows/agent-testers.yml").read_text(encoding="utf-8")
        inputs = wf[wf.index("    inputs:\n"):wf.index("\npermissions:")]
        names = [l.strip()[:-1] for l in inputs.splitlines() if l.startswith("      ") and not l.startswith("       ") and l.rstrip().endswith(":")]
        self.assertIn("prev_run", names)
        self.assertIn("revisit_tag", names)
        self.assertLessEqual(len(names), 25)  # GitHub refuses a workflow with more inputs than that
        self.assertEqual(len(names), len(set(names)))
        # the key and the token are in the two host steps only, never in the emulator step the agent runs in
        emu = wf[wf.index("      - name: Emulator + agent\n"):wf.index("          script: bash scripts/android/run_agent.sh")]
        self.assertNotIn("PJ_APPDATA_KEY", emu)
        self.assertNotIn("GH_TOKEN", emu)
        self.assertIn("PREV_RUN:", emu)
        self.assertEqual(wf.count("PJ_APPDATA_KEY: ${{ secrets.PJ_APPDATA_KEY }}"), 2)
        self.assertIn('with: { name: "appdata-${{ matrix.persona }}", path: appdata.enc/, if-no-files-found: ignore, retention-days: 30 }', wf)
        self.assertLess(wf.index("appdata.sh encrypt-saved"), wf.index('name: "appdata-${{ matrix.persona }}"'))  # encrypt, then upload
        run = (ROOT / "scripts/android/run_agent.sh").read_text(encoding="utf-8")
        self.assertIn('appdata.sh pull "appdata.raw/$PERSONA.tar"', run)
        self.assertNotIn("PJ_APPDATA_KEY", run)  # the agent's script never sees the key


if __name__ == "__main__":
    unittest.main()
