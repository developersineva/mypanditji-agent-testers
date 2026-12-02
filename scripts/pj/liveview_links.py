"""Live view links for the founder. The token in each link is an HMAC of the run and the persona under the secret LIVE_VIEW_KEY, so the
job log (public) shows only the tunnel host and nobody without the key can build the full link.

  token(key, run_id, persona)          the 32 hex characters used as the path (also used by scripts/pj/liveview.sh via --token)
  python3 scripts/pj/liveview_links.py <run id>     run on YOUR machine, LIVE_VIEW_KEY in your environment, `gh` logged in:
                                                    prints each persona's full link, read from the hosts the run's job logs print
  python3 scripts/pj/liveview_links.py --token <run id> <persona>      prints the token only (used inside the job)
The key is read from the environment only and is never printed."""
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys

HOST_LINE = re.compile(r"LIVE VIEW HOST for (pj_[a-z0-9_]+): (https://[a-z0-9-]+\.trycloudflare\.com)")


def token(key, run_id, persona):
    """First 32 hex characters of HMAC-SHA256(key, "<run_id>:<persona>")."""
    if not key:
        raise ValueError("LIVE_VIEW_KEY is empty")
    return hmac.new(key.encode(), f"{run_id}:{persona}".encode(), hashlib.sha256).hexdigest()[:32]


def hosts_in(log_text):
    """{persona: host} from the text of one job log (the last host a persona printed wins)."""
    return {p: h for p, h in HOST_LINE.findall(log_text)}


def gh(*args):
    r = subprocess.run([*os.environ.get("GH", "gh").split(), *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {r.stderr.strip()[:200]}")
    return r.stdout


def links(key, run_id):
    jobs = json.loads(gh("api", "--paginate", "--slurp", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page=100"))
    found = {}
    for page in jobs:
        for job in page.get("jobs", []):
            if "pj_" not in job.get("name", ""):
                continue
            try:
                text = gh("api", f"repos/{{owner}}/{{repo}}/actions/jobs/{job['id']}/logs")
            except RuntimeError:
                continue  # the job has no log yet (still queued)
            found.update(hosts_in(text))
    return {p: f"{h}/{token(key, run_id, p)}/" for p, h in sorted(found.items())}


def main(argv):
    key = os.environ.get("LIVE_VIEW_KEY", "")
    if len(argv) == 4 and argv[1] == "--token":
        print(token(key, argv[2], argv[3]))
        return 0
    if len(argv) != 2 or not argv[1].isdigit():
        print(__doc__.split("\n\n")[0] if False else "usage: LIVE_VIEW_KEY=... python3 scripts/pj/liveview_links.py <run id>", file=sys.stderr)
        return 2
    if not key:
        print("LIVE_VIEW_KEY is not set in your environment", file=sys.stderr)
        return 1
    out = links(key, argv[1])
    for persona, url in out.items():
        print(f"{persona}\t{url}")
    if not out:
        print("no live view host found in the logs of this run (jobs not started yet, or the tunnel did not come up)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
