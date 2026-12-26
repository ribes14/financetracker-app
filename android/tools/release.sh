#!/usr/bin/env bash
# From the APK without signature to what is published:   release.sh v1.0.0 unsigned.apk site/ out/
#
#   ANDROID_KEYSTORE       the file with the key, in base64
#   KEYSTORE_PASSWORD      its password
#   ANDROID_CERTIFICATE    the SHA-256 of its certificate, that is public: with another key nobody could update
#
# Without them it stops. The key is only written in a folder that is deleted at the end, and nothing of it is printed.
set -euo pipefail
tag=$1 unsigned=$2 site=$3 out=$4
here=$(cd "$(dirname "$0")/.." && pwd)
version=$(cat "$here/version.txt")
[ "$tag" = "v$version" ] || { echo "ERROR: the tag is $tag and android/version.txt says $version. Nothing was published."; exit 1; }
for what in ANDROID_KEYSTORE KEYSTORE_PASSWORD ANDROID_CERTIFICATE; do
  [ -n "${!what:-}" ] || { echo "ERROR: $what is missing, and without the key of the app nothing is published."; exit 1; }
done
private=$(mktemp -d)
trap 'rm -rf "$private"' EXIT
(umask 077; printf '%s' "$ANDROID_KEYSTORE" | base64 --decode > "$private/key.p12")
unset ANDROID_KEYSTORE
mkdir -p "$out"
KEYSTORE=$private/key.p12 "$here/tools/sign.sh" "$unsigned" "$out/FinanceTracker.apk"
rm -rf "$private"
unset KEYSTORE_PASSWORD
python3 "$here/tools/check_apk.py" "$out/FinanceTracker.apk" --site "$site" --certificate "$ANDROID_CERTIFICATE" --about "$out/about.json"
(cd "$out" && sha256sum FinanceTracker.apk > SHA256SUMS.txt)
python3 "$here/tools/notes.py" "$out/about.json" > "$out/notes.md"
