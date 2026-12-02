#!/usr/bin/env bash
# Live view of this phone, for the founder to WATCH it: a small page with the emulator's screen (scripts/pj/liveview.py) behind a
# Cloudflare quick tunnel, under a path nobody can guess: the HMAC of "<run id>:<persona>" under the secret LIVE_VIEW_KEY.
# The repo and its logs are PUBLIC, so the log prints the tunnel HOST only; the full link is built on the founder's machine with
# scripts/pj/liveview_links.py <run id> (needs the same key). No key = no live view.
# Started by scripts/pj/setup_phone.sh, waits at most ~90 s for the tunnel, prints the host ONCE, then everything keeps running
# in the background until the job ends.
# Any failure here is a warning: the test goes on without a live view.
# cloudflared: the official release, a pinned version, checked against its SHA-256 before it is run.
PERSONA=${PERSONA:?}
[ -n "${LIVE_VIEW_KEY:-}" ] || { echo "::warning::live view for $PERSONA is off: the LIVE_VIEW_KEY secret is empty"; exit 0; }
CF_VERSION=2026.11.1
CF_SHA256=97bb3b02d23a5980fc9c15a1a270e692da1923f103f920d5b16d4931d5ab55e7   # cloudflared-linux-amd64
DIR=${RUNNER_TEMP:-/tmp}/liveview-$PERSONA; mkdir -p "$DIR" "results/$PERSONA"
LOGF="results/$PERSONA/liveview.log"
warn() { echo "::warning::live view for $PERSONA is off: $1"; exit 0; }

BIN=$DIR/cloudflared
curl -fsSL --max-time 60 -o "$BIN" "https://github.com/cloudflare/cloudflared/releases/download/$CF_VERSION/cloudflared-linux-amd64" || warn "cloudflared did not download"
[ "$(sha256sum "$BIN" | cut -d' ' -f1)" = "$CF_SHA256" ] || { rm -f "$BIN"; warn "cloudflared failed its checksum (not run)"; }
chmod +x "$BIN"

TOKEN=$(python3 scripts/pj/liveview_links.py --token "${GITHUB_RUN_ID:-local}" "$PERSONA") || warn "no token"   # 32 hex characters, key from the environment
PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])') || warn "no free port"
# The page and the tunnel live in one background group: when the page stops (emulator gone, or 3 hours), the tunnel is closed too.
# --protocol http2 (TCP) and --edge-ip-version 4: a runner has no IPv6, and QUIC (UDP) is the first thing a locked-down network drops.
(
  python3 scripts/pj/liveview.py "$PORT" "$TOKEN" "$PERSONA" >>"$LOGF" 2>&1 &
  PAGE=$!
  "$BIN" tunnel --no-autoupdate --protocol http2 --edge-ip-version 4 --url "http://127.0.0.1:$PORT" >"$DIR/tunnel.log" 2>&1 &
  TUN=$!
  wait "$PAGE"; echo "liveview.py stopped (exit $?)" >>"$LOGF"; kill "$TUN" 2>/dev/null
) >/dev/null 2>&1 &

URL=""
for _ in $(seq 1 45); do   # up to 90 seconds
  sleep 2
  URL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$DIR/tunnel.log" 2>/dev/null | head -1)
  [ -n "$URL" ] && break
done
if [ -z "$URL" ]; then
  # Say why, in the job log. cloudflared's own log holds no secret (the page's token is never in it).
  echo "---- cloudflared log (last 20 lines) ----"; tail -n 20 "$DIR/tunnel.log" 2>/dev/null || echo "(no log)"
  echo "---- live view page log (last 5 lines) ----"; tail -n 5 "$LOGF" 2>/dev/null || echo "(no log)"
  warn "the tunnel did not come up in 90 seconds"
fi
{
  echo "LIVE VIEW HOST for $PERSONA: $URL"
  echo "(the full link needs the key: LIVE_VIEW_KEY=... python3 scripts/pj/liveview_links.py ${GITHUB_RUN_ID:-<run id>})"
} | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
