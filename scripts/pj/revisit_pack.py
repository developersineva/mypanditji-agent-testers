"""On YOUR laptop (not the runner): builds the "last time" text for the returning MyPanditji testers and uploads it ENCRYPTED.

  python3 scripts/pj/revisit_pack.py "<round_dir_glob>" <tag> [--repo owner/name] [--dry]

<round_dir_glob> matches the folders of the previous round, one per tester, for example
  "D:/pj-loop/tools/ai-testers/loops/*/loop-05-github"
Each folder holds the notes of that visit in run/visit<N>.md (or visit<N>.md directly). The person is the folder two levels up the
loops/ folder (karan_f); the runner's name for them is pj_karan (same rule as make_task.py). Per person, the HIGHEST visit<N>.md is
used: the overall score line of its scorecard and the whole of section 8 ("What would make it a 9 or 10 for me"), and the next visit is N+1.

The JSON (one entry per runner persona) is encrypted with PJ_APPDATA_KEY (env; never printed) and uploaded as the release asset
revisit.json.enc under <tag> (the release is created if it is not there). The workflow input revisit_tag is that tag.
--where <file.json> ({"pj_karan": "text"}) adds, per person, where the makers put last time's change in this build, so the
tester finds it (round 8: testers who could not find the change rated as if nothing had changed). It is added to the end of
"asked", the part make_task.py shows, so the runner needs no change. A name in the file that has no notes is an error.
--dry prints the JSON and uploads nothing. GH is only set by the tests, which put a stand-in there.
"""
import argparse
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_REPO = "developersineva/mypanditji-agent-testers"
SECTION8 = re.compile(r"^##\s*8\.?[^\n]*\n", re.M)
NEXT_HEADING = re.compile(r"^##\s", re.M)
OVERALL = re.compile(r"^\W*overall\b\W*?(\d+(?:\.\d+)?)", re.I | re.M)
VISIT_FILE = re.compile(r"^visit(\d+)\.md$")


def parse_notes(text):
    """(overall score as a string, the text of section 8 without its heading), or raises ValueError saying what is missing."""
    m = OVERALL.search(text)
    if not m:
        raise ValueError("no 'Overall: <score>' line in the scorecard")
    h = SECTION8.search(text)
    if not h:
        raise ValueError("no '## 8. What would make it a 9 or 10 for me' section")
    rest = text[h.end():]
    n = NEXT_HEADING.search(rest)
    asked = (rest[:n.start()] if n else rest).strip()
    if not asked:
        raise ValueError("section 8 is empty")
    score = m.group(1)
    return (score[:-2] if score.endswith(".0") else score), asked


def latest_notes(folder):
    """(N, path) of the highest visit<N>.md in <folder>/run/ or <folder>, or None."""
    best = None
    for d in (Path(folder) / "run", Path(folder)):
        if not d.is_dir():
            continue
        for f in d.iterdir():
            m = VISIT_FILE.match(f.name)
            if m and (best is None or int(m.group(1)) > best[0]):
                best = (int(m.group(1)), f)
        if best:
            return best
    return None


def source_id(folder):
    """karan_f for .../loops/karan_f/loop-05-github (the folder under a folder called loops)."""
    p = Path(folder).resolve()
    for child, parent in zip(p.parts[1:], p.parts):
        if parent == "loops":
            return child
    raise ValueError(f"{folder}: not under a folder called loops, so I cannot tell whose notes these are")


def persona_of(sid):
    return "pj_" + sid.rsplit("_", 1)[0]  # karan_f -> pj_karan, the same rule as make_task.py


def build(pattern, where=None):
    """({persona: entry}, [problems]) from every folder the glob matches; where = {persona: where the change is now}."""
    pack, problems = {}, []
    folders = sorted(p for p in glob.glob(pattern) if os.path.isdir(p))
    if not folders:
        problems.append(f"{pattern}: no folder matches")
    for folder in folders:
        try:
            sid = source_id(folder)
            found = latest_notes(folder)
            if not found:
                raise ValueError("no visit<N>.md")
            n, path = found
            score, asked = parse_notes(path.read_text(encoding="utf-8"))
            persona = persona_of(sid)
            if persona in pack:
                raise ValueError(f"{persona} is already in the pack (from another folder)")
        except ValueError as e:
            problems.append(f"{folder}: {e}")
            continue
        if (where or {}).get(persona):
            asked += "\n\nWhere the makers say it is in the app now: " + where[persona].strip()
        pack[persona] = {"visit": n + 1, "score": score, "asked": asked,
                         "text": f"visit {n + 1}; last time you rated {score}/10 and asked for: {asked}"}
    for persona in sorted(set(where or {}) - set(pack)):
        problems.append(f"--where names {persona}, who has no notes in {pattern}")
    return pack, problems


def openssl():
    found = shutil.which("openssl")
    if found:
        return found
    for guess in (r"C:\Program Files\Git\usr\bin\openssl.exe", r"C:\Program Files (x86)\Git\usr\bin\openssl.exe"):
        if os.path.exists(guess):
            return guess
    sys.exit("revisit_pack: openssl not found (it comes with Git for Windows: ...\\Git\\usr\\bin)")


def encrypt(data, out):
    """aes-256-cbc + pbkdf2 under PJ_APPDATA_KEY, the same as scripts/pj/appdata.sh; the key stays in the environment."""
    key = os.environ.get("PJ_APPDATA_KEY", "").replace("\r", "").replace("\n", "")  # a key file made in Git Bash ends in CRLF
    if not key:
        sys.exit("revisit_pack: set PJ_APPDATA_KEY in the environment (the same value as the repo secret)")
    plain = Path(out).with_suffix(".plain")
    plain.write_text(data, encoding="utf-8")
    try:
        r = subprocess.run([openssl(), "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", str(plain), "-out", str(out), "-pass", "env:PJ_APPDATA_KEY"],
                           env=dict(os.environ, PJ_APPDATA_KEY=key), capture_output=True, text=True)
    finally:
        plain.unlink(missing_ok=True)  # the readable file never stays on disk
    if r.returncode != 0 or not Path(out).stat().st_size:
        Path(out).unlink(missing_ok=True)
        sys.exit("revisit_pack: openssl could not encrypt")


def gh(*args):
    return subprocess.run([*shlex.split(os.environ.get("GH", "gh")), *args], capture_output=True, text=True)


def upload(enc_file, tag, repo):
    if gh("release", "view", tag, "--repo", repo).returncode != 0:
        r = gh("release", "create", tag, "--repo", repo, "--title", tag, "--prerelease",
               "--notes", "Encrypted pack for returning testers. Nothing in it is readable without the key.")
        if r.returncode != 0:
            sys.exit(f"revisit_pack: could not create release {tag}: {r.stderr.strip()}")
    r = gh("release", "upload", tag, str(enc_file), "--repo", repo, "--clobber")
    if r.returncode != 0:
        sys.exit(f"revisit_pack: could not upload to release {tag}: {r.stderr.strip()}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("round_dir_glob")
    ap.add_argument("tag")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--dry", action="store_true", help="print the JSON, upload nothing")
    ap.add_argument("--where", help="JSON file {persona: where the change is in this build}")
    a = ap.parse_args(argv)
    where = json.loads(Path(a.where).read_text(encoding="utf-8")) if a.where else None
    pack, problems = build(a.round_dir_glob, where)
    for p in problems:
        print("skipped:", p, file=sys.stderr)
    if not pack:
        sys.exit("revisit_pack: nothing to pack")
    data = json.dumps(pack, ensure_ascii=False, indent=1, sort_keys=True)
    for persona, e in sorted(pack.items()):
        print(f"{persona}: visit {e['visit']}, last overall {e['score']}")
    if a.dry:
        print(data)
        return 0
    with tempfile.TemporaryDirectory() as t:
        enc_file = Path(t) / "revisit.json.enc"
        encrypt(data, enc_file)
        upload(enc_file, a.tag, a.repo)
    print(f"uploaded revisit.json.enc ({len(pack)} people) to release {a.tag} of {a.repo}"
          + (f"; {len(problems)} folder(s) skipped" if problems else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
