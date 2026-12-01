#!/usr/bin/env bash
# Live view of this phone, for the founder to WATCH it: a small page with the emulator's screen (scripts/pj/liveview.py) behind a
# Cloudflare quick tunnel, under a random path nobody can guess. Started by scripts/pj/setup_phone.sh, waits at most ~40 s for the
# tunnel, prints the address ONCE, then everything keeps running in the background until the job ends.
# Any failure here is a warning: the test goes on without a live view.
# cloudflared: the official release, a pinned version, checked against its SHA-256 before it is run.
PERSONA=${PERSONA:?}
CF_VERSION=2026.11.1
CF_SHA256=97bb3b02d23a5980fc9c15a1a270e692da1923f103f920d5b16d4931d5ab55e7   # cloudflared-linux-amd64
DIR=${RUNNER_TEMP:-/tmp}/liveview-$PERSONA; mkdir -p "$DIR" "results/$PERSONA"
LOGF="results/$PERSONA/liveview.log"
warn() { echo "::warning::live view for $PERSONA is off: $1"; exit 0; }

BIN=$DIR/cloudflared
curl -fsSL --max-time 60 -o "$BIN" "https://github.com/cloudflare/cloudflared/releases/download/$CF_VERSION/cloudflared-linux-amd64" || warn "cloudflared did not download"
[ "$(sha256sum "$BIN" | cut -d' ' -f1)" = "$CF_SHA256" ] || { rm -f "$BIN"; warn "cloudflared failed its checksum (not run)"; }
chmod +x "$BIN"

TOKEN=$(openssl rand -hex 16)   # 32 hex characters
PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])') || warn "no free port"
# The page and the tunnel live in one background group: when the page stops (emulator gone, or 3 hours), the tunnel is closed too.
(
  python3 scripts/pj/liveview.py "$PORT" "$TOKEN" "$PERSONA" >>"$LOGF" 2>&1 &
  PAGE=$!
  "$BIN" tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" >"$DIR/tunnel.log" 2>&1 &
  TUN=$!
  wait "$PAGE"; kill "$TUN" 2>/dev/null
) >/dev/null 2>&1 &

URL=""
for _ in $(seq 1 20); do
  sleep 2
  URL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$DIR/tunnel.log" 2>/dev/null | head -1)
  [ -n "$URL" ] && break
done
[ -n "$URL" ] || warn "the tunnel did not come up in 40 seconds"
{
  echo "================ LIVE VIEW for $PERSONA ================"
  echo "$URL/$TOKEN/"
  echo "(open it in a browser; it stops when the job ends)"
} | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
