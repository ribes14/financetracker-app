#!/usr/bin/env bash
# Everything that the tests of the app need, in the folder $1:
#   app.apk      the app as it would be published, signed with a key that is made now and thrown away
#   newer.apk    a newer version, with another site inside and the same key
#   other.apk    the same, with another key: Android must refuse it
#   bank.apk     the app that shares statements
#   FinanceTracker-<version>-TEST.apk     to try it on a real phone, next to the real one
# SITE_URL and SOURCE_URL are the ones of the site, as in build.py.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:?the folder}
mkdir -p "$out"
version=$(cat android/version.txt)
newer=${version%.*}.$((${version##*.} + 1))
site() { python3 src/backend/device/build.py --android --out "$1" --cache build/cache "${@:2}"; }
site build/site | tee "$out/site.txt"
site build/newer --url https://newer.example | tail -n 2
made=android/app/build/outputs/apk
android/gradle.sh --console=plain "${@:2}" assembleRelease assembleTrial
cp $made/release/app-release-unsigned.apk "$out/unsigned.apk"
cp $made/trial/app-trial-unsigned.apk "$out/trial-unsigned.apk"
android/gradle.sh --console=plain :app:assembleRelease -PappVersion="$newer" -Psite="$PWD/build/newer"
cp $made/release/app-release-unsigned.apk "$out/newer-unsigned.apk"

keys=$(mktemp -d)
trap 'rm -rf "$keys"' EXIT
sign() { TEST_KEYSTORE=$keys/$1.p12 KEYSTORE= android/tools/sign.sh "$2" "$3"; }
sign one "$out/unsigned.apk" "$out/app.apk"
sign one "$out/newer-unsigned.apk" "$out/newer.apk"
sign two "$out/newer-unsigned.apk" "$out/other.apk"
sign two android/tests/bank/build/outputs/apk/release/bank-release-unsigned.apk "$out/bank.apk"
sign one "$out/trial-unsigned.apk" "$out/FinanceTracker-$version-TEST.apk"
python3 android/tools/check_apk.py "$out/app.apk" --site build/site --about "$out/about.json"
python3 android/tools/check_apk.py "$out/newer.apk" --site build/newer --version "$newer" > /dev/null
python3 android/tools/check_apk.py "$out/FinanceTracker-$version-TEST.apk" --site build/site --id financetracker.ondevice.trial > /dev/null
echo "$newer" > "$out/newer.txt"

# What publishes it, with a key of now in the place of the real one. Without the key, or with another one, it has to stop
key() { base64 -w0 "$keys/$1.p12"; }
certificate=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["certificate"])' "$out/about.json")
release() { KEYSTORE_PASSWORD=only-for-tests ANDROID_CERTIFICATE=$certificate ANDROID_KEYSTORE=$1 android/tools/release.sh "$2" "$out/unsigned.apk" build/site "$out/release" >> "$out/said.txt" 2>&1; }
release "$(key one)" "v$version" || { cat "$out/said.txt"; exit 1; }
for wrong in ":v$version" "$(key two):v$version" "$(key one):v0.0.1"; do
  if release "${wrong%:*}" "${wrong##*:}"; then echo "ERROR: it published without the right key or tag"; exit 1; fi
done
if grep -qF -e "$(key two | cut -c 1-60)" -e only-for-tests "$out/said.txt"; then echo "ERROR: the key is in the log"; exit 1; fi
(cd "$out" && sha256sum "FinanceTracker-$version-TEST.apk" > "FinanceTracker-$version-TEST.apk.sha256")
