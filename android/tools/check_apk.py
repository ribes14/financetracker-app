"""Looks inside a finished APK, that is what people install, and not at the code it was made from.

    python3 android/tools/check_apk.py app.apk --site build/site [--id financetracker.ondevice] [--certificate SHA-256] [--about about.json]

It fails if the app asks for any permission, can be opened by others where it should not, can be debugged, lets its data go in the
copies of Android, is not of the version of android/version.txt, or its site is not, file by file, the one of --site.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OF_THE_BUILD = re.compile(r"classes\d*\.dex|resources\.arsc|AndroidManifest\.xml|res/.*|META-INF/.*|DebugProbesKt\.bin")


def tool(name, *args):
    versions = [p for p in glob.glob(os.path.join(os.environ["ANDROID_HOME"], "build-tools", "*", name)) if "-" not in p.split(os.sep)[-2]]
    path = max(versions, key=lambda p: [int(n) for n in p.split(os.sep)[-2].split(".")])
    return subprocess.run([path, *args], check=True, capture_output=True, text=True).stdout


def manifest(apk):
    """The manifest inside the APK: [(element, {attribute: value}, its parents)]."""
    out, open_ = [], []
    for line in tool("aapt2", "dump", "xmltree", "--file", "AndroidManifest.xml", apk).splitlines():
        depth = len(line) - len(line.lstrip())
        if m := re.match(r"\s*E: ([\w.-]+)", line):
            open_ = [(d, n) for d, n in open_ if d < depth]
            out.append((m[1], {}, [n for _, n in open_]))
            open_.append((depth, m[1]))
        elif m := re.match(r"\s*A: (?:[^=]*?:)?([\w.]+)(?:\(0x[0-9a-f]+\))?=(?:\"(.*?)\"|(\S+))", line):
            out[-1][1][m[1]] = m[2] if m[2] is not None else m[3]
    return out


def certificate(apk):
    said = tool("apksigner", "verify", "--print-certs", apk)
    found = re.findall(r"certificate SHA-256 digest: ([0-9a-f]{64})", said)
    return found[0] if len(set(found)) == 1 else None, re.findall(r"certificate DN: (.*)", said)[:1]


def look(apk, site, name, wanted=None, version=None):
    """(what is wrong, what it is)."""
    wrong = []

    def must(yes, what):
        if not yes:
            wrong.append(what)
    if not version:
        with open(os.path.join(HERE, "version.txt"), encoding="utf-8") as f:
            version = f.read().strip()
    parts = [int(n) for n in version.split(".")]
    all_ = manifest(apk)
    root = next(a for n, a, _ in all_ if n == "manifest")
    app = next(a for n, a, _ in all_ if n == "application")
    sdk = next(a for n, a, _ in all_ if n == "uses-sdk")
    if asked := [a.get("name", n) for n, a, _ in all_ if "permission" in n]:
        wrong.append(f"it asks for or declares permissions: {asked}")
    must(root["package"] == name, f"it is {root['package']}, not {name}")
    must(root["versionName"].removesuffix("-test") == version and int(root["versionCode"], 0) == parts[0] * 10000 + parts[1] * 100 + parts[2], f"its version is {root['versionName']} ({root['versionCode']})")
    must(app.get("allowBackup") == "false", "Android can copy its data")
    must("dataExtractionRules" in app, "nothing is said about copies to another phone")
    for k in ("debuggable", "testOnly", "networkSecurityConfig", "sharedUserId"):
        must(app.get(k, "false") == "false" and k not in root, f"it has {k}")
    must(app.get("usesCleartextTraffic") == "false", "usesCleartextTraffic")
    parts_ = {n: [a for e, a, p in all_ if e == n and p[-1:] == ["application"]] for n in ("activity", "activity-alias", "service", "receiver", "provider")}
    opened = [a["name"] for of in parts_.values() for a in of if a.get("exported") != "false"]
    must(opened == ["financetracker.ondevice.MainActivity"], f"others can open {opened}")
    must(not parts_["service"] and not parts_["activity-alias"] and [a["name"] for a in parts_["provider"]] == ["androidx.core.content.FileProvider"], "it has parts that are not of this app")

    with zipfile.ZipFile(apk) as z:
        inside = {n for n in z.namelist() if not n.endswith("/")}
        mine = {n.removeprefix("assets/") for n in inside if n.startswith("assets/")}
        with open(os.path.join(site, "SHA256SUMS.txt"), encoding="utf-8") as f:
            sums = dict(reversed(line.rstrip("\n").split("  ", 1)) for line in f)
        must(mine - {"SHA256SUMS.txt"} == set(sums), f"the files of the site are not the same: {sorted((mine - {'SHA256SUMS.txt'}) ^ set(sums))[:5]}")
        different = [n for n in sorted(mine & set(sums)) if hashlib.sha256(z.read(f"assets/{n}")).hexdigest() != sums[n]]
        must(not different, f"these files are not the ones of the site: {different[:5]}")
        rest = [n for n in inside if not n.startswith("assets/") and not OF_THE_BUILD.fullmatch(n)]
        must(not rest, f"it has files that nobody expects: {rest[:5]}")
        about = json.loads(z.read("assets/version.json"))
    finger, who = certificate(apk)
    must(finger, "it is not signed by one key")
    if wanted:
        must(finger == re.sub(r"[^0-9a-f]", "", wanted.lower()), "it is NOT signed with the key of the published versions. Nobody could update")
    with open(apk, "rb") as f:
        raw = f.read()
    return wrong, {"id": root["package"], "version": root["versionName"], "code": int(root["versionCode"], 0), "site": about["version"], "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                   "certificate": finger, "signed_by": who[0] if who else "", "android_min": int(sdk["minSdkVersion"], 0), "android_target": int(sdk["targetSdkVersion"], 0)}


def main():
    ask = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ask.add_argument("apk")
    ask.add_argument("--site", required=True)
    ask.add_argument("--id", default="financetracker.ondevice")
    ask.add_argument("--version")
    ask.add_argument("--certificate", help="the SHA-256 of the certificate it has to be signed with")
    ask.add_argument("--about", help="write there what the APK is")
    asked = ask.parse_args()
    wrong, about = look(asked.apk, asked.site, asked.id, asked.certificate, asked.version)
    print(json.dumps(about, indent=1))
    if wrong:
        sys.exit("ERROR: " + "\n       ".join(wrong))
    print("No permissions at all. The site inside is the one that was built, file by file.")
    if asked.about:
        with open(asked.about, "w", encoding="utf-8") as f:
            json.dump(about, f, indent=1)


if __name__ == "__main__":
    main()
