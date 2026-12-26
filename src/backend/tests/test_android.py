"""The Android app, as far as it can be looked at without the Android SDK: what must never change, and what must never appear.
The finished APK is looked at by android/tools/check_apk.py, and used in a phone by android/tests/phone.py."""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from device import build
from tests.test_device import python, site  # noqa: F401  (fixtures)

ANDROID = Path(build.SRC).parent / "android"
MAIN = ANDROID / "app" / "src" / "main"
NAME = "{http://schemas.android.com/apk/res/android}"


def test_the_name_and_the_address_that_hold_the_data_are_the_same_for_ever():
    """With another one of these two, Android or the WebView gives an empty app to who had data. Do not change this test."""
    assert re.findall(r'applicationId = "(.*)"', (ANDROID / "app" / "build.gradle.kts").read_text()) == ["financetracker.ondevice"]
    code = (MAIN / "java/financetracker/ondevice/Site.java").read_text()
    assert 'ORIGIN = "https://" + WebViewAssetLoader.DEFAULT_DOMAIN' in code and 'APP = "/app/"' in code and "setDomain" not in code and "setProfile" not in code


def test_it_asks_for_nothing_and_only_one_window_is_open_to_others():
    root = ET.parse(MAIN / "AndroidManifest.xml").getroot()
    assert not [e.tag for e in root.iter() if "permission" in e.tag]
    app = root.find("application")
    assert app.get(f"{NAME}allowBackup") == "false" and app.get(f"{NAME}debuggable") is None
    assert [e.get(f"{NAME}name") for e in app if e.get(f"{NAME}exported") == "true"] == [".MainActivity"]


def test_it_takes_the_same_kinds_of_file_as_the_installed_site():
    share = json.loads((Path(build.DEVICE) / "manifest.webmanifest").read_text())["share_target"]["params"]["files"][0]["accept"]
    inside = {e.get(f"{NAME}mimeType") for e in ET.parse(MAIN / "AndroidManifest.xml").getroot().iter("data")}
    assert inside == {k for k in share if "/" in k}


def test_the_version_can_be_a_version_of_android():
    assert re.fullmatch(r"\d+\.\d{1,2}\.\d{1,2}\n", (ANDROID / "version.txt").read_text())


def test_both_languages_have_the_same_texts():
    said = {lang: {e.get("name"): len(re.findall("%s", e.text)) for e in ET.parse(MAIN / f"res/{lang}/values.xml").getroot().iter("string")} for lang in ("values", "values-es")}
    assert said["values"] == said["values-es"] and len(said["values"]) > 10


def test_the_icon_is_the_one_of_the_site():
    svg, icon = (Path(build.FRONTEND) / "icons/maskable.svg").read_text(), (MAIN / "res/drawable/icon_front.xml").read_text()
    line = re.search(r'<path d="([^"]+)"', svg)[1]
    assert re.sub(r"[, ]", "", line) in re.sub(r"[, ]", "", icon)
    assert set(re.findall(r"#[0-9a-f]{6}", svg)) <= set(re.findall(r"#[0-9a-f]{6}", icon))


def test_the_site_only_speaks_of_the_app_once_it_exists(site, python):  # noqa: F811
    about = {"url": "https://example.net/finance/", "source": "https://example.com/code"}
    with_it = build.site(about | {"android": "yes"})[0]
    said = lambda files: [n for n, b in files.items() if n.endswith(".html") and re.search(rb"(?i)\bAPK\b", b)]
    assert said(site) == [] and "android" not in json.loads(site["version.json"])
    assert sorted(said(with_it)) == ["ayuda/index.html", "en/help/index.html", "en/index.html", "en/privacy/index.html", "index.html", "privacidad/index.html"]
    assert b"Apache License" in with_it["en/licences/index.html"] and b"Apache License" not in site["en/licences/index.html"]
    assert b"https://example.com/code/releases/latest/download/FinanceTracker.apk" in with_it["index.html"]


@pytest.mark.parametrize("name", ["gradle.sh", "tools/sign.sh", "tests/build.sh", "tests/start_phone.sh"])
def test_the_scripts_stop_at_the_first_problem(name):
    text = (ANDROID / name).read_text()
    assert "set -euo pipefail" in text and "set -x" not in text and (ANDROID / name).stat().st_mode & 0o100


def test_the_notes_of_a_release_say_how_to_check_it(monkeypatch):
    monkeypatch.syspath_prepend(str(ANDROID / "tools"))
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    import notes
    least = int(re.search(r"minSdk = (\d+)", (ANDROID / "app" / "build.gradle.kts").read_text())[1])
    said = notes.notes({"android_min": least, "certificate": "ab" * 32, "size": 20600000, "version": "1.0.0", "code": 10000, "site": "5173", "sha256": "cd" * 32}, "What is new\n")
    assert said.startswith("What is new\n") and "cd" * 32 in said and ":".join(["AB"] * 32) in said and "Android 10" in said and "{" not in said
