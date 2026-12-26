#!/usr/bin/env bash
# Signs an APK:   sign.sh unsigned.apk signed.apk
#
#   KEYSTORE            the file with the key
#   KEYSTORE_PASSWORD   its password. It is read from the environment, so it is not seen in the list of processes or in a log
#
# Without KEYSTORE it makes a key that is thrown away: good to try the app, and useless to publish it.
set -euo pipefail
sdk=${ANDROID_HOME:?where the Android SDK is}
tools=$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -name '[0-9]*' ! -name '*-*' | sort -V | tail -n 1)
if [ -z "${KEYSTORE:-}" ]; then
  KEYSTORE=${TEST_KEYSTORE:-$(mktemp -d)/test.p12}
  export KEYSTORE_PASSWORD=only-for-tests
  if [ ! -f "$KEYSTORE" ]; then
    keytool -genkeypair -keystore "$KEYSTORE" -storetype PKCS12 -storepass:env KEYSTORE_PASSWORD -alias financetracker \
      -keyalg RSA -keysize 2048 -validity 30 -dname "CN=TEST KEY - NOT A RELEASE" 2>/dev/null
  fi
fi
"$tools/zipalign" -f -P 16 4 "$1" "$2.aligned"
"$tools/apksigner" sign --ks "$KEYSTORE" --ks-key-alias financetracker --ks-pass env:KEYSTORE_PASSWORD \
  --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true --out "$2" "$2.aligned"
rm -f "$2.aligned" "$2.idsig"
"$tools/apksigner" verify "$2"
