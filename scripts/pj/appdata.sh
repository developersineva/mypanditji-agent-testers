#!/usr/bin/env bash
# MyPanditji RETURNING testers: keep one tester's app data from a visit, and put it back for the next visit.
#   appdata.sh pull <out.tar>           save: copy the debug app's data (shared_prefs incl. the guest session and the device-id switch
#                                       pj.kv.xml, databases, files) out of the phone into a plain tar. Run at the end of a visit, on the phone.
#   appdata.sh push <in.tar>            restore: write that tar into the (just cleared) app, before it opens. Returns 1 if the restored
#                                       data does not carry the debug switches and the device id: the caller then makes a fresh visit.
#   appdata.sh encrypt <in> <out>       aes-256-cbc + pbkdf2 under PJ_APPDATA_KEY (the same openssl line as fetch_apk.sh)
#   appdata.sh decrypt <in> <out>       the reverse; a wrong key leaves no <out>
#   appdata.sh encrypt-saved            host step after the visit: appdata.raw/$PERSONA.tar -> appdata.enc/appdata.tar.enc, the plain
#                                       tar is always deleted; no key = nothing is uploaded (never an unencrypted file)
#   appdata.sh fetch                    host step before the visit (inputs prev_run / revisit_tag): downloads and decrypts
#                                       prev/appdata.tar (run $PREV_RUN, artifact appdata-$PERSONA) and prev/revisit.json (release $REVISIT_TAG)
# Env: PERSONA, PJ_APPDATA_KEY, PREV_RUN, REVISIT_TAG, GH_TOKEN/GH_REPO (gh). The key is never printed. ADB and GH are only set by
# the tests, which put stand-ins there. The key is read with tr -d '\r\n': a key made with `openssl rand -hex 32 > file` in Git Bash ends in CRLF.
set -uo pipefail
PKG=com.mypanditji.app.native
DEV=/data/local/tmp/pj.appdata.tar
adb() { MSYS_NO_PATHCONV=1 command ${ADB:-adb} "$@"; }   # Git Bash on Windows would turn /data/local/tmp/... into a Windows path
gh() { command ${GH:-gh} "$@"; }

have_key() {
  PJ_APPDATA_KEY=$(printf '%s' "${PJ_APPDATA_KEY:-}" | tr -d '\r\n'); export PJ_APPDATA_KEY
  [ -n "$PJ_APPDATA_KEY" ]
}
enc() {  # <in> <out>
  have_key || { echo "::error::appdata: PJ_APPDATA_KEY is empty" >&2; return 1; }
  openssl enc -aes-256-cbc -pbkdf2 -salt -in "$1" -out "$2.part" -pass env:PJ_APPDATA_KEY && [ -s "$2.part" ] \
    || { rm -f "$2.part"; echo "::error::appdata: could not encrypt" >&2; return 1; }
  mv "$2.part" "$2"
}
dec() {  # <in> <out> <tar|json>: a wrong key can sometimes "decrypt" to junk, so the result must be what it should be
  have_key || { echo "::error::appdata: PJ_APPDATA_KEY is empty" >&2; return 1; }
  openssl enc -d -aes-256-cbc -pbkdf2 -in "$1" -out "$2.part" -pass env:PJ_APPDATA_KEY 2>/dev/null \
    || { rm -f "$2.part"; echo "::error::appdata: could not decrypt $(basename "$1") (wrong PJ_APPDATA_KEY?)" >&2; return 1; }
  case "${3:-tar}" in
    tar) tar tf - <"$2.part" >/dev/null 2>&1 ;;   # via stdin: GNU tar takes C:/x as host:file
    json) python3 -c 'import json,sys; json.load(open(sys.argv[1], encoding="utf-8"))' "$2.part" 2>/dev/null ;;
  esac || { rm -f "$2.part"; echo "::error::appdata: $(basename "$1") decrypted to something that is not ${3:-tar} (wrong PJ_APPDATA_KEY?)" >&2; return 1; }
  mv "$2.part" "$2"
}
retry_unroot() {  # run-as can refuse while adbd is root (run_agent.sh may have run `adb root` for the language)
  adb unroot >/dev/null 2>&1; adb wait-for-device; sleep 2
}

cmd=${1:-}; shift || true
case "$cmd" in
  encrypt) enc "$@" ;;
  decrypt) dec "$1" "$2" tar ;;

  pull)
    out=${1:?usage: appdata.sh pull <out.tar>}
    # 5 Dec: a bare force-stop could kill the app while SharedPreferences.apply() was still writing, leaving only
    # pj.kv.xml.bak, so the data was refused and the tester came back FRESH (Ritika, Riya, Deepa, Santosh, Alok ...).
    # HOME first: the activity stops, and Android waits for pending prefs writes on stop; then force-stop.
    adb shell input keyevent KEYCODE_HOME >/dev/null 2>&1 || true
    sleep 3
    adb shell am force-stop "$PKG"
    # only the folders that exist (a missing one would stop tar); cache and the lib link are not the person's data
    grab() { adb exec-out "run-as $PKG sh -c 'tar cf - \$(ls -d shared_prefs databases files datastore 2>/dev/null)'" > "$out.part" 2>/dev/null; }
    has_kv() { tar tf - <"$out.part" 2>/dev/null | grep -qE '(^|/)shared_prefs/pj\.kv\.xml$'; }
    mkdir -p "$(dirname "$out")"
    grab
    if ! tar tf - <"$out.part" >/dev/null 2>&1; then retry_unroot; grab; fi
    if ! tar tf - <"$out.part" >/dev/null 2>&1; then rm -f "$out.part"; echo "appdata: could not read the app's data (is this a debug build?)" >&2; exit 1; fi
    # only the backup copy survived an interrupted write: put it back in place inside the app, then read again
    if ! has_kv && tar tf - <"$out.part" 2>/dev/null | grep -qE '(^|/)shared_prefs/pj\.kv\.xml\.bak$'; then
      adb shell "run-as $PKG cp shared_prefs/pj.kv.xml.bak shared_prefs/pj.kv.xml" >/dev/null 2>&1 && grab
      has_kv && echo "appdata: pj.kv.xml restored from its .bak before saving"
    fi
    # the device id must travel with the data, or the server sees a different phone
    has_kv \
      || { rm -f "$out.part"; echo "appdata: the saved data has no shared_prefs/pj.kv.xml (the device-id switch): not keeping it" >&2; exit 1; }
    mv "$out.part" "$out"
    echo "appdata: saved $(wc -c <"$out" | tr -d ' ') bytes of app data"
    ;;

  push)
    in=${1:?usage: appdata.sh push <in.tar>}
    [ -s "$in" ] || { echo "appdata: no tar at $in" >&2; exit 1; }
    adb shell am force-stop "$PKG"
    adb push "$in" "$DEV" >/dev/null && adb shell chmod 644 "$DEV" || { echo "appdata: could not push the tar to the phone" >&2; exit 1; }
    put() { adb shell "run-as $PKG tar xf $DEV" >/dev/null 2>&1; }
    check() {  # the debug switches and the device id came back
      local got; got=$(adb shell "run-as $PKG cat shared_prefs/pj.kv.xml" 2>/dev/null)
      case "$got" in *'v2.backend">live'*) case "$got" in *'v2.engine">persona'*) case "$got" in *'v2.debug.androidId">'?*) return 0 ;; esac ;; esac ;; esac
      return 1
    }
    put; check || { retry_unroot; put; }
    adb shell "rm -f $DEV" >/dev/null 2>&1
    check || { echo "appdata: the restored data lacks the debug switches or the device id" >&2; exit 1; }
    echo "appdata: restored the app data (same device id)"
    ;;

  encrypt-saved)
    p=${PERSONA:?PERSONA is empty}; raw="appdata.raw/$p.tar"
    [ -f "$raw" ] || { echo "appdata: nothing saved for $p"; exit 0; }
    rc=0
    if have_key; then
      mkdir -p appdata.enc && enc "$raw" appdata.enc/appdata.tar.enc && echo "appdata: encrypted for $p ($(wc -c <appdata.enc/appdata.tar.enc | tr -d ' ') bytes)" || rc=1
    else
      echo "::warning::appdata: PJ_APPDATA_KEY is not set: the app data of $p is NOT kept (a returning visit needs it)"
    fi
    rm -f "$raw"
    exit $rc
    ;;

  fetch)
    p=${PERSONA:?PERSONA is empty}; repo=${GH_REPO:-${GITHUB_REPOSITORY:-}}
    mkdir -p prev; rm -f prev/appdata.tar prev/revisit.json
    have_key || { echo "::error::appdata: PJ_APPDATA_KEY is empty: a returning visit cannot read its saved data" >&2; exit 1; }
    T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
    if [ -n "${PREV_RUN:-}" ]; then
      # A failed download is not "no saved data": GitHub can refuse artifact downloads for a while ("503 Egress is over the
      # account limit", round 8). Retry, and ask whether the artifact exists; only a missing one makes a fresh visit.
      R=$repo; [ -n "$R" ] || R='{owner}/{repo}'
      got=""; n=""; tries=0
      for w in 0 ${APPDATA_RETRY_WAITS:-20 60 120}; do
        [ "$w" = 0 ] || sleep "$w"
        tries=$((tries + 1)); rm -rf "$T/a"
        if gh run download "$PREV_RUN" ${repo:+--repo "$repo"} -n "appdata-$p" -D "$T/a" >/dev/null 2>&1 && [ -s "$T/a/appdata.tar.enc" ]; then got=1; break; fi
        n=$(gh api "repos/$R/actions/runs/$PREV_RUN/artifacts?name=appdata-$p" --jq '[.artifacts[] | select(.expired | not)] | length' 2>/dev/null | tr -d '[:space:]')
        [ "$n" = 0 ] && break
      done
      if [ -n "$got" ]; then
        dec "$T/a/appdata.tar.enc" prev/appdata.tar tar || exit 1
        echo "appdata: $p comes back with the app data of run $PREV_RUN"
      elif [ "$n" = 0 ]; then
        echo "::warning::appdata: no saved app data for $p in run $PREV_RUN (that visit did not save it, or it is older than 30 days): $p makes a FRESH visit"
      else
        echo "::error::appdata: appdata-$p is in run $PREV_RUN but could not be downloaded ($tries tries; GitHub's artifact limit?): stopping rather than a FRESH visit that would lose $p's data. Re-run this job later." >&2
        exit 1
      fi
    fi
    if [ -n "${REVISIT_TAG:-}" ]; then
      gh release download "$REVISIT_TAG" ${repo:+--repo "$repo"} --pattern revisit.json.enc --dir "$T/r" --clobber >/dev/null 2>&1 && [ -s "$T/r/revisit.json.enc" ] \
        || { echo "::error::appdata: release $REVISIT_TAG has no revisit.json.enc" >&2; exit 1; }
      dec "$T/r/revisit.json.enc" prev/revisit.json json || exit 1
      python3 -c 'import json,sys; d=json.load(open("prev/revisit.json", encoding="utf-8")); print("appdata: revisit text for", sys.argv[1] + ":", "yes" if sys.argv[1] in d else "NO (not in the pack)")' "$p"
    fi
    ;;

  *) echo "usage: appdata.sh pull|push|encrypt|decrypt|encrypt-saved|fetch" >&2; exit 2 ;;
esac
