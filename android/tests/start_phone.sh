#!/usr/bin/env bash
# Starts a phone that does not exist, without a screen, in a computer with KVM (the ones of GitHub Actions):   start_phone.sh [36]
# Not 37.0: without a graphics card, that Android closes itself when it keeps the picture of an app (hasReadColorBufferDma).
# The Android SDK checks what it downloads. The phone is deleted with the computer.
set -euo pipefail
export ANDROID_AVD_HOME=${ANDROID_AVD_HOME:-$HOME/.android/avd}        # each tool looks in a different place
mkdir -p "$ANDROID_AVD_HOME"
echo "This computer: $(nproc) processors, $(free -m | awk '/Mem/ {print $2}') MB"
image="system-images;android-${1:-36};default;x86_64"        # Android alone: the services of Google keep a small computer busy
manager=$(find "$ANDROID_HOME/cmdline-tools" -path '*/bin/sdkmanager' | sort -V | tail -n 1)
if [ ! -w /dev/kvm ]; then sudo chmod 666 /dev/kvm; fi
(yes || true) 2>/dev/null | "$manager" --install "$image" emulator platform-tools > sdk.log 2>&1 || { tail -n 20 sdk.log; exit 1; }
echo no | "$(dirname "$manager")/avdmanager" create avd --force --name phone --package "$image" --device medium_phone > /dev/null
df -h "$ANDROID_AVD_HOME" | tail -n 1        # it needs about 8 GB
nohup "$ANDROID_HOME/emulator/emulator" -avd phone -no-window -no-audio -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader_indirect -memory 4096 -cores "$(nproc)" > emulator.log 2>&1 &
phone=$!
adb=$ANDROID_HOME/platform-tools/adb
for _ in $(seq 150); do
  if [ "$($adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; then break; fi
  kill -0 $phone 2>/dev/null || break
  sleep 2
done
[ "$($adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] || { tail -n 30 emulator.log; exit 1; }
# Right after starting, the system can still stop and start again: it has to be there for a while
steady=0
for _ in $(seq 60); do
  case "$($adb shell pm path android 2>&1 || true)" in package:*) steady=$((steady + 1)) ;; *) steady=0 ;; esac
  if [ $steady -ge 10 ]; then break; fi
  sleep 1
done
$adb logcat -b crash -d > emulator-crash.log 2>&1 || true
[ $steady -ge 10 ] || { echo "The phone does not settle: $($adb shell pm path android 2>&1)"; tail -n 40 emulator-crash.log; exit 1; }
$adb shell settings put global hide_error_dialogs 1
# And until it has finished what it does the first time: a slow computer is not what is being tested
for _ in $(seq 25); do
  if [ "$($adb shell cat /proc/loadavg | cut -d. -f1)" -lt 3 ]; then break; fi
  sleep 2
done
for what in window_animation_scale transition_animation_scale animator_duration_scale; do $adb shell settings put global $what 0; done
$adb shell settings put secure show_ime_with_hard_keyboard 1
$adb shell locksettings set-disabled true || true
$adb shell svc power stayon true
echo "Android $($adb shell getprop ro.build.version.release_or_codename), $($adb shell dumpsys webviewupdate | grep -m1 'Current WebView package' | xargs)"
