# The Android app

The site of the app, with all its files inside, shown in a WebView. **It has no internet permission**, nor any other, so Android refuses every connection. It has one library (`androidx.webkit`, with the few pieces of AndroidX that it needs) and no trackers.

## Read it

| File | What it does |
|---|---|
| [`AndroidManifest.xml`](app/src/main/AndroidManifest.xml) | What the app is allowed to do: nothing |
| [`Site.java`](app/src/main/java/financetracker/ondevice/Site.java) | Answers the page with the files of the site, and stops everything else |
| [`MainActivity.java`](app/src/main/java/financetracker/ondevice/MainActivity.java) | The window: the page, choosing files, going back |
| [`Bridge.java`](app/src/main/java/financetracker/ondevice/Bridge.java), [`platform.js`](app/src/main/res/raw/platform.js) | Both sides of what the page can ask: save, share, and take what was shared |
| [`Inbox.java`](app/src/main/java/financetracker/ondevice/Inbox.java) | The statements that other apps share |
| [`Screen.java`](app/src/main/java/financetracker/ondevice/Screen.java) | The bars, the camera and the keyboard |
| [`PagesActivity.java`](app/src/main/java/financetracker/ondevice/PagesActivity.java) | Help, privacy and licences, without scripts |
| [`tools/check_apk.py`](tools/check_apk.py) | Looks for permissions and changed files inside the finished APK |
| [`tests/phone.py`](tests/phone.py) | Uses the finished APK in a phone, as a person |

## Build it

You need Python 3.11, Node 22, JDK 17 and the Android SDK, in `ANDROID_HOME`. From the root of the repository:

```bash
python3 src/backend/device/build.py --android --out build/site --url <the site> --source <this repository>
android/gradle.sh assembleRelease
android/tools/sign.sh android/app/build/outputs/apk/release/app-release-unsigned.apk mine.apk      # with a key for tests
python3 android/tools/check_apk.py mine.apk --site build/site
```

`gradle.sh` downloads Gradle and checks it. The checksum of everything else is in `gradle/verification-metadata.xml`, for Linux. In another system, or after changing a version, write it again with `android/gradle.sh --write-verification-metadata sha256 assembleRelease` and look at what changes.

`assembleTrial` makes the same app with another name, FT TEST. It can be next to the real one, with its own data.

## Check the one that is published

- **Permissions:** `aapt2 dump permissions FinanceTracker.apk` lists none. With the app installed, `adb shell dumpsys package financetracker.ondevice | grep INTERNET` writes nothing.
- **On the phone,** *Settings → Apps → FinanceTracker* says that no permissions were requested and that no data was used. The first one is not a proof: Android does not count internet there, and an app that has it can say the same.
- **The site inside** is the one of this code, file by file: `check_apk.py` compares it.
- **Who signed it:** `apksigner verify --print-certs FinanceTracker.apk`. The certificate is in the notes of each release and does not change.

## The data

It is in the private storage of the app. Closing it, restarting the phone and installing a newer version on top keep it. It is lost if you:

- uninstall the app, unless you ask Android to keep its data, or delete its data in the settings of the phone;
- change to another phone: it is not in the copies of Android. Save a copy in the app and restore it there.

**A rare case.** The WebView can delete what pages saved when the phone is almost out of space, and it has no way to be told not to. Its code only does it if deleting would free enough, and this app saves a few MB, so it is very unlikely. It is one more reason to have a copy.

Three things can never change, because the data belongs to them: the name `financetracker.ondevice`, the address `https://appassets.androidplatform.net/app/`, and the signing key.

## Limits

- Without internet permission the app cannot connect, but it can hand a file or an address to another app that can. It only does it when you touch *Share*, *Save* or a link, and Android or the app asks first. Links are only to the pages of this project.
- It needs Android 10 and a WebView of 2023 or later. The WebView is updated by the store of the phone.
- It cannot tell you about new versions. The page of the releases can be watched with [Obtainium](https://github.com/ImranR98/Obtainium), that needs only its address.
