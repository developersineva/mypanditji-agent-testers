#!/usr/bin/env bash
# Run on YOUR machine: encrypts a debug APK and puts ONLY the encrypted file in a release of this repo (the repo is public).
# Usage: ARTIFACT_PASSPHRASE=... bash scripts/pj/upload_apk.sh <tag> <path/to/app.apk> [title]
# The passphrase is the repo secret ARTIFACT_PASSPHRASE (set it in your environment first; it is never printed).
# The plain APK never leaves your machine. Needs `gh` (logged in to this repo) and openssl.
# Later: run the workflow with android_build='bash "$GITHUB_WORKSPACE/scripts/pj/fetch_apk.sh" <tag> pj.apk' and apk_path=pj.apk
# GH is only set by the tests.
set -euo pipefail
TAG=${1:?usage: upload_apk.sh <tag> <apk> [title]}; APK=${2:?usage: upload_apk.sh <tag> <apk> [title]}; TITLE=${3:-$TAG}
[ -n "${ARTIFACT_PASSPHRASE:-}" ] || { echo "upload_apk: set ARTIFACT_PASSPHRASE in your environment first" >&2; exit 1; }
[ -s "$APK" ] || { echo "upload_apk: $APK is missing or empty" >&2; exit 1; }
[ "$(head -c 2 "$APK")" = "PK" ] || { echo "upload_apk: $APK is not an APK (a zip)" >&2; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$APK" -out "$TMP/app.apk.enc" -pass env:ARTIFACT_PASSPHRASE
[ -s "$TMP/app.apk.enc" ] || { echo "upload_apk: encryption produced nothing" >&2; exit 1; }
command ${GH:-gh} release create "$TAG" "$TMP/app.apk.enc" --title "$TITLE" --notes "Encrypted APK (AES-256, ARTIFACT_PASSPHRASE). Not readable without the key." --prerelease
echo "upload_apk: $TAG holds only app.apk.enc ($(wc -c <"$TMP/app.apk.enc" | tr -d ' ') bytes)"
