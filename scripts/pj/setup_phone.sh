#!/usr/bin/env bash
# MyPanditji, one fresh phone for one tester. Called by scripts/android/run_agent.sh for pj_* personas, after the APK is installed
# and before the app is opened. The same steps as tools/ai-testers/setup.py of the founder's kit:
#   1 clear the debug app  2 write the debug switches the app reads (live back end, the real guide engine, a NEW device id)
#   3 India time  4 the person's gallery photos  5 the task text with the phone's clock  6 tag the new guest as a test account
# Needs on the runner: PERSONA, APP_ID, PJ_SUPABASE_URL, PJ_SUPABASE_ANON_KEY, TESTER_KIT_KEY (the workflow passes them).
# RETURNING visit (workflow input prev_run): when prev/appdata.tar is there (made by `appdata.sh fetch`), the person's saved app data is
# put back instead of the new device id, India time stays, the guest is tagged again (harmless; needed when the saved data holds no guest). Without
# that file it is a fresh visit, and the log says so. Nothing here prints a secret.
set -uo pipefail
PKG=com.mypanditji.app.native
adb() { command ${ADB:-adb} "$@"; }   # ADB is only set by the tests, which put a stand-in there
[ "$APP_ID" = "$PKG" ] || { echo "::error::pj setup: the APK is '$APP_ID', not $PKG: refusing to clear it"; exit 1; }
for v in PJ_SUPABASE_URL PJ_SUPABASE_ANON_KEY TESTER_KIT_KEY; do
  [ -n "${!v:-}" ] || { echo "::error::pj setup: the secret behind $v is empty: the guest could not be tagged as a test account"; exit 1; }
done
# pj_karan -> karan_f (the id in the founder's own personas.json)
SRC=$(python3 -c 'import json,sys; print(next(p["source_id"] for p in json.load(open("personas.json", encoding="utf-8")) if p["id"] == sys.argv[1]))' "$PERSONA") \
  || { echo "::error::pj setup: $PERSONA is not in personas.json"; exit 1; }
mkdir -p "results/$PERSONA"

# 1: a clean app
adb shell am force-stop "$PKG"
adb shell pm clear "$PKG" >/dev/null

# returning visit: the saved app data goes back in before the app ever opens (the device id and debug switches are inside it)
RETURNING=0
if [ -n "${PREV_RUN:-}" ] && [ -s prev/appdata.tar ]; then
  if bash scripts/pj/appdata.sh push prev/appdata.tar; then RETURNING=1
  else echo "::warning::pj setup: the saved app data of $PERSONA could not be put back: FRESH visit"; adb shell pm clear "$PKG" >/dev/null; fi
elif [ -n "${PREV_RUN:-}" ]; then
  echo "::warning::pj setup: no saved app data for $PERSONA from run $PREV_RUN: FRESH visit"
fi
rm -f prev/appdata.tar   # the plain data does not stay on the runner
export RETURNING

# 2: the debug switches the app reads (live back end, the real guide engine, a NEW device id: a new "phone" to the server, so the free
# first answer and per-phone limits start fresh, like a new install). A debug build only: a release build has no switch.
if [ "$RETURNING" = 0 ]; then
AID=$(openssl rand -hex 8)
KV=$(mktemp)
printf '%s\n' "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>" '<map>' \
  '    <string name="v2.engine">persona</string>' '    <string name="v2.backend">live</string>' \
  "    <string name=\"v2.debug.androidId\">$AID</string>" '</map>' > "$KV"
adb push "$KV" /data/local/tmp/pj.kv.xml >/dev/null && adb shell chmod 644 /data/local/tmp/pj.kv.xml
rm -f "$KV"
write_switches() {
  adb shell "run-as $PKG mkdir -p shared_prefs && run-as $PKG cp /data/local/tmp/pj.kv.xml shared_prefs/pj.kv.xml"
  local got; got=$(adb shell "run-as $PKG cat shared_prefs/pj.kv.xml" 2>/dev/null)
  case "$got" in *'v2.backend">live'*'v2.engine">persona'*|*'v2.engine">persona'*'v2.backend">live'*) case "$got" in *"$AID"*) return 0 ;; esac ;; esac
  return 1
}
if ! write_switches; then   # run-as can refuse while adbd is root (run_agent.sh may have run `adb root` for the language)
  adb unroot >/dev/null 2>&1; adb wait-for-device; sleep 2
  write_switches || { echo "::error::pj setup: the debug switches were not written (is this a debug build?)"; exit 1; }
fi
echo "pj setup: FRESH visit (new guest, new device id)"
else
echo "pj setup: RETURNING visit (saved app data restored: same guest, same device id, guest tagged again)"
fi

# 3: India time (the app and the guide read the phone's clock)
adb shell settings put global auto_time_zone 0
adb shell cmd alarm set-timezone Asia/Kolkata >/dev/null 2>&1
echo "time zone: $(adb shell getprop persist.sys.timezone | tr -d '\r')"

# 4: this person's own photos in the gallery, if the persona has any (palm, face, floor plan): scripts/pj/photos/<id>/
adb shell 'rm -f /sdcard/Pictures/pj_*' >/dev/null 2>&1
for f in scripts/pj/photos/"$SRC"/*; do
  [ -f "$f" ] || continue
  name="pj_$(basename "$f")"
  adb push "$f" "/sdcard/Pictures/$name" >/dev/null
  adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d "file:///sdcard/Pictures/$name" >/dev/null 2>&1
  echo "gallery: $name"
done

# 5: the task text, with the phone's clock
python3 scripts/pj/make_task.py || exit 1
rm -f prev/revisit.json

# 6: tag the new guest as a test account the moment it exists (the new app makes it only after the opening pages: language, topic, pandit)
rm -f "results/$PERSONA/watch.stop"
# its lines ("guest tagged ...") go to the job log as well as to results/<id>/watch.log; run_agent.sh stops it at the end
# Also on a RETURNING visit (round 14, Deepa): saved data from a visit whose agent never ran holds no guest yet, so the guest made today
# was never tagged, and every test-only path (the Vastu plan read for credits) refused it as a real free user. Tagging again is safe.
( python3 scripts/pj/testerkit.py watch 2>&1 | tee -a "results/$PERSONA/watch.log" ) &
# 6b: the screen is awake, unlocked and stays on before the app opens. Round 22: the first picture of Alok, Santosh and Sunil was pure
# black (every pixel 0,0,0, no status bar), i.e. the emulator's display was not drawn, and they marked the app down for a black screen.
adb shell input keyevent KEYCODE_WAKEUP >/dev/null 2>&1 || true
adb shell svc power stayon true >/dev/null 2>&1 || true
adb shell wm dismiss-keyguard >/dev/null 2>&1 || true
# 7: the live view, for the founder to watch this phone (never blocks for more than two minutes, never fails the run)
[ -n "${PJ_NO_LIVEVIEW:-}" ] || timeout 120 bash scripts/pj/liveview.sh || true   # the tests set PJ_NO_LIVEVIEW
echo "pj setup done for $PERSONA ($SRC)"
