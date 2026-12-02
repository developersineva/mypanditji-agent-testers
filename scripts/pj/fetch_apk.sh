#!/usr/bin/env bash
# The android_build step for MyPanditji: downloads the ENCRYPTED debug APK from a release of this repo and decrypts it.
# Usage (as the android_build input):  bash "$GITHUB_WORKSPACE/scripts/pj/fetch_apk.sh" <tag> <out.apk>      (apk_path = <out.apk>)
# Env: ARTIFACT_PASSPHRASE (the workflow passes it to this step when android_build is set), GH_TOKEN, GH_REPO or GITHUB_REPOSITORY.
# The release holds only app.apk.enc (made by scripts/pj/upload_apk.sh); the same openssl line as the workflow's "Encrypt APK" step.
# GH is only set by the tests, which put a stand-in there. The passphrase is never printed.
set -euo pipefail
TAG=${1:?usage: fetch_apk.sh <tag> <out.apk>}; OUT=${2:?usage: fetch_apk.sh <tag> <out.apk>}
[ -n "${ARTIFACT_PASSPHRASE:-}" ] || { echo "fetch_apk: ARTIFACT_PASSPHRASE is empty" >&2; exit 1; }
gh() { command ${GH:-gh} "$@"; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
gh release download "$TAG" --repo "${GH_REPO:-${GITHUB_REPOSITORY:?no repo}}" --pattern 'app.apk.enc' --dir "$TMP" --clobber
[ -s "$TMP/app.apk.enc" ] || { echo "fetch_apk: release $TAG has no app.apk.enc" >&2; exit 1; }
openssl enc -d -aes-256-cbc -pbkdf2 -in "$TMP/app.apk.enc" -out "$OUT.part" -pass env:ARTIFACT_PASSPHRASE \
  || { rm -f "$OUT.part"; echo "fetch_apk: could not decrypt (wrong passphrase?)" >&2; exit 1; }
# an APK is a zip: a wrong key can sometimes "decrypt" to junk, so check the magic bytes
[ "$(head -c 2 "$OUT.part")" = "PK" ] || { rm -f "$OUT.part"; echo "fetch_apk: the decrypted file is not an APK" >&2; exit 1; }
mv "$OUT.part" "$OUT"
echo "fetch_apk: $TAG -> $OUT ($(wc -c <"$OUT" | tr -d ' ') bytes)"
