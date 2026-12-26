"""Uses the finished app in a phone as a person does: it looks at the screen and touches it. The app does not know that it is being
tested, and it is the same APK that would be published.

    python3 android/tests/phone.py --app v1.apk --newer v2.apk --other other-key.apk --bank bank.apk --out pictures/

It needs a phone in adb that can be erased: start_phone.sh makes one. Every movement is invented.
"""
import argparse
import datetime
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET

APP, BANK, MAIN = "financetracker.ondevice", "financetracker.testbank", "financetracker.ondevice/.MainActivity"
FILES = "/sdcard/Download"
ADB = os.path.join(os.environ["ANDROID_HOME"], "platform-tools", "adb")
TODAY = datetime.date.today()
SHOPS = [("Invented Market", 42.10), ("Invented Bakery", 6.35), ("Invented Books", 18.90), ("Invented Cinema", 9.50), ("Invented Garden", 27.00), ("Invented Cafe", 3.20)]


def statement():
    """A few payments of this month and the one before, as Revolut writes them."""
    rows, left = ["Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance"], 900.0
    first = TODAY.replace(day=1)
    for month in ((first - datetime.timedelta(days=1)).replace(day=1), first):
        for i, (shop, amount) in enumerate(SHOPS):
            day = month + datetime.timedelta(days=i * 4 if month != first else min(i, TODAY.day - 1))
            left -= amount
            rows.append(f"Card Payment,Current,{day} 1{i}:00:00,{day} 1{i}:00:00,{shop},-{amount:.2f},0.00,EUR,COMPLETED,{left:.2f}")
    return "\n".join(rows) + "\n"


def adb(*args, text=True, check=True, seconds=60):
    done = subprocess.run([ADB, *args], capture_output=True, text=text, timeout=seconds)
    if check and done.returncode:
        raise RuntimeError(f"adb {' '.join(args)}: {done.stdout}{done.stderr}")
    return done.stdout


def shell(command, **how):
    return adb("shell", command, **how).strip()


class Phone:
    def __init__(self, out):
        self.out = out
        os.makedirs(out, exist_ok=True)

    def nodes(self):
        """What is on the screen: [(text, id, centre)]."""
        for _ in range(8):
            raw = adb("exec-out", "uiautomator dump /dev/tty", check=False)
            if "</hierarchy>" in raw:
                break
            time.sleep(0.5)
        else:
            return []
        self.last = raw[raw.index("<?xml"):raw.index("</hierarchy>") + 12]
        out = []
        for n in ET.fromstring(self.last).iter("node"):
            x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", n.get("bounds")))
            if x2 > x1 and y2 > y1:
                out += [(t, n.get("resource-id", ""), ((x1 + x2) // 2, (y1 + y2) // 2)) for t in {n.get("text", ""), n.get("content-desc", "")} if t]
        if any("isn't responding" in t for t, _, _ in out):                 # another part of the phone, not the app: a slow computer
            for text, _, (x, y) in out:
                if text == "Wait":
                    shell(f"input tap {x} {y}")
            time.sleep(1)
            return self.nodes()
        return out

    def see(self, pattern, seconds=30, scroll=False):
        """The place of the last thing on the screen whose text is like that. `scroll`: it can be further down."""
        limit = time.time() + seconds
        while True:
            found = [at for text, _, at in self.nodes() if re.search(pattern, text)]
            if found and scroll and found[-1][1] > 1950:              # under the bar of the bottom, that would take the touch
                shell("input swipe 540 1500 540 1100 400")
                time.sleep(0.6)
                if time.time() < limit:
                    continue
            if found:
                return found[-1]
            if time.time() > limit:
                raise AssertionError(f"Waited {seconds} s and there is no {pattern!r} on the screen")
            if scroll:
                shell("input swipe 540 1500 540 700 250")
            time.sleep(0.4)

    def has(self, pattern):
        return any(re.search(pattern, text) for text, _, _ in self.nodes())

    def touch(self, pattern, seconds=30, scroll=False):
        x, y = self.see(pattern, seconds, scroll)
        if scroll:                                  # it was still moving
            time.sleep(0.6)
            x, y = self.see(pattern, 5, scroll=True)
        shell(f"input tap {x} {y}")

    def back(self):
        shell("input keyevent BACK")
        time.sleep(0.8)

    def picture(self, name):
        time.sleep(0.6)
        with open(os.path.join(self.out, f"{name}.png"), "wb") as f:
            f.write(adb("exec-out", "screencap -p", text=False))

    def front(self):
        return re.search(r"topResumedActivity=.*? (\S+/\S+)", shell("dumpsys activity activities"))[1]

    # ------------------------------------------------------------ the app
    def open(self):
        """Opens the app and waits until its data is on the screen. The seconds that it took, that the phone itself counts."""
        adb("logcat", "-c")
        shell(f"am start -W -n {MAIN}")
        return self.drawn()

    def drawn(self, seconds=150):
        limit = time.time() + seconds
        while time.time() < limit:
            if m := re.search(r"Fully drawn financetracker\.ondevice\S*: \+(?:(\d+)m)?(?:(\d+)s)?(\d+)ms", adb("logcat", "-d", "-s", "ActivityTaskManager:I")):
                return int(m[1] or 0) * 60 + int(m[2] or 0) + int(m[3]) / 1000
            if time.time() > limit - seconds + 40 and self.has("^Month$") and not self.has("^Opening"):       # just after starting, the phone may not write it
                return seconds
            time.sleep(0.3)
        raise AssertionError("the app did not open")

    def close(self):
        shell(f"am force-stop {APP}")

    def open_again(self):
        shell(f"am start -n {MAIN}")
        self.see("^Month$", 30)

    def open_after_closing(self):
        self.close()
        time.sleep(1)
        return self.open()

    def settings(self):
        self.touch("Toggle navigation menu")
        self.touch("^Settings$")
        self.see("^Your data$|^Your goals$|^Appearance$|^Restore a copy|^About$")
        for _ in range(4):                          # every screen starts where the one before was scrolled
            shell("input swipe 540 700 540 1900 120")
        self.see("^Your goals$")

    def choose(self, name):
        """In the window of Android to choose a file."""
        if not self.has(re.escape(name)):
            self.touch("Show roots", 15)
            self.touch("^Downloads$", 15)
        self.touch(re.escape(name), 15, scroll=False)


def restart():
    adb("reboot")
    time.sleep(8)
    adb("wait-for-device", seconds=120)
    limit = time.time() + 240
    while shell("getprop sys.boot_completed", check=False) != "1":
        assert time.time() < limit, "the phone did not start again"
        time.sleep(1)
    time.sleep(5)
    shell("wm dismiss-keyguard", check=False)


def user(app):
    return re.search(r"(?:appId|userId)=(\d+)", shell(f"dumpsys package {app}"))[1]


def try_to_connect(app):
    """What happens when the user of that app, that is on the screen, connects to this computer. Android stops the ones that are not seen."""
    return shell(f"su {user(app)} sh -c '(printf \"GET / HTTP/1.0\\r\\n\\r\\n\"; sleep 2) | nc -w 4 10.0.2.2 {PORT}' 2>&1", check=False)


class Here(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"HERE")

    def log_message(self, *a):
        pass


def memory():
    """MB of the app and of the process where its page runs."""
    pss = lambda who: int(re.search(r"TOTAL(?: PSS)?:?\s+(\d+)", shell(f"dumpsys meminfo {who}"))[1]) / 1024
    page = [line.split()[1] for line in shell("ps -A -o USER,PID,NAME").splitlines() if "webview" in line and "sandboxed" in line]
    return {"app": round(pss(APP)), "page": round(sum(pss(p) for p in page))}


def spent():
    """Seconds of processor of the app and its page since they started. The clock of a busy phone says little of a real one."""
    return sum(float(m[1]) * 60 + float(m[2]) for line in shell("ps -A -o TIME+,ARGS").splitlines()
               if (APP in line or "sandboxed" in line) and (m := re.match(r"\s*(\d+):(\d+\.\d+)", line)))


# ---------------------------------------------------------------- what is tried, in order: each one starts where the one before ended
def nothing_can_connect(p, a):
    adb("root")
    time.sleep(2)
    adb("wait-for-device")
    shell(f"am start -W -n {BANK}/.Share --ez stay true")
    time.sleep(1)
    control = try_to_connect(BANK)
    p.open()
    said = try_to_connect(APP)
    shell(f"am force-stop {BANK}")
    print(f"       with the permission: {control[-60:]!r}, the app: {said[-60:]!r}")
    assert "HERE" in control, "the control does not work: an app with the permission should connect"
    assert "HERE" not in said, "the app can connect"
    p.close()
    shell("cmd connectivity airplane-mode enable")
    assert "permission.INTERNET" not in shell(f"dumpsys package {APP}")


def it_starts_without_network(p, a):
    a["first start"] = p.open()
    p.see("Attach statements|Import|statement", 20)
    p.picture("1-first-start")
    # Whether the page can be debugged is not looked at here: in the phones for developers, as this one, it always can (SharedStatics.java
    # of Chromium). In the rest it depends on the APK being debuggable, and check_apk.py looks at that
    with open(os.path.join(p.out, "start.log"), "w", encoding="utf-8") as f:
        f.write(shell("ps -A -T -o TIME+,PID,CMD,ARGS | grep -E 'financetracker|sandboxed' | sort -r | head -40", check=False) + "\n")
        f.write(adb("logcat", "-d", "-v", "time", f"--pid={shell(f'pidof {APP}')}") + shell("top -b -n 1 -m 12"))


def a_statement_is_imported(p, a):
    with open("statement.csv", "w", encoding="utf-8") as f:
        f.write(statement())
    adb("push", "statement.csv", f"{FILES}/statement.csv")
    p.touch("^Import statements or add")
    p.touch("^Attach statements$")
    p.choose("statement.csv")
    p.see("Ready to import")
    p.picture("2-review")
    p.touch(r"^Import 12 movements$")
    p.see("Here is your money", 60)
    p.touch("^See my months$")
    p.see("Invented|Where it went", 20, scroll=True)


def back_is_the_one_of_the_web(p, a):
    p.touch("^Year$")
    p.touch("^Accounts$")
    p.back()
    p.see("^How your money flowed$|^Previous year$", 10)
    p.settings()
    p.touch("^Save a copy", scroll=True)
    p.see("Password")
    p.back()                                        # closes the window, and stays in Settings
    p.see("^Your goals$", 10)
    assert not p.has("Password \\(optional\\)")
    for _ in range(9):
        if APP not in p.front():
            break
        p.back()
    assert APP not in p.front(), "back does not leave the app"
    assert shell(f"pidof {APP}"), "it was closed, and opening it again would take seconds"


def shared_with_the_app_open(p, a):
    p.open_again()
    adb("logcat", "-c")
    shell(f"am start -n {BANK}/.Share --es to {APP} --ei files 1")
    p.see("Ready to import", 60)
    p.see("Invented Shop 1", 10, scroll=True)


def several_shared_with_the_app_closed(p, a):
    p.close()
    shell(f"am start -n {BANK}/.Share --es to {APP} --ei files 3")
    p.see("Ready to import", 60)
    p.see("^Import 3 movements$", 20)              # the first one was there: it is not twice
    p.picture("3-shared")
    p.touch("^Import 3 movements$")
    p.see("^Attach statements$", 30)


def it_is_there(p):
    p.touch("^Accounts$")
    p.see("Revolut", 20)
    p.touch("^Month$")
    p.see("Invented", 20, scroll=True)


def the_data_is_there_after_closing(p, a):
    times = []
    for _ in range(3):
        times.append((p.open_after_closing(), spent()))
    a["start with data"], a["processor to start"] = (sorted(t)[1] for t in zip(*times))
    it_is_there(p)
    a["memory"] = memory()
    p.picture("4-month")


def the_data_is_there_after_restarting(p, a):
    restart()
    p.open()
    it_is_there(p)


def a_copy_is_saved(p, a):
    p.settings()
    p.touch("^Save a copy", scroll=True)
    time.sleep(2)
    p.touch("^Save file$")
    p.see("^(SAVE|Save)$", 20)
    p.picture("5-saving")
    p.touch("^(SAVE|Save)$")
    p.see("Last copy on", 30, scroll=True)
    found = shell("find /sdcard/ -name 'financetracker-copy-*' -size +1k 2>/dev/null")
    assert found.count("\n") == 0 and found.endswith(".tar.gz"), found
    a["copy"] = os.path.basename(found)


def the_copy_brings_everything_back(p, a):
    p.settings()
    p.touch("^Delete everything", scroll=True)
    p.see("It cannot be undone")
    p.touch("^Delete everything$")
    p.see("Attach statements|Start|start", 60)
    time.sleep(3)
    p.settings()
    p.touch("^Restore a copy", scroll=True)
    p.touch("^Choose a file$")
    p.choose(a["copy"])
    p.see("The copy has", 30)
    p.see("15 movements", 5)
    p.touch("^Use this copy$")
    p.see("Invented|Month", 60)
    time.sleep(3)
    it_is_there(p)


def a_copy_is_shared(p, a):
    p.settings()
    p.touch("^Save a copy", scroll=True)
    time.sleep(2)
    p.touch("^Share")
    p.see("FinanceTracker copy", 20)
    assert not p.has("^FinanceTracker$"), "it offers to share the copy with itself"
    p.back()
    p.see("Save a copy", 10)
    assert not p.has("Copy shared"), "it says that it was shared, and the menu was closed"
    p.back()


def another_key_cannot_replace_it(p, a):
    said = subprocess.run([ADB, "install", "-r", a["other"]], capture_output=True, text=True)
    assert "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in said.stdout + said.stderr, said


def a_newer_version_keeps_the_data(p, a):
    adb("install", "-r", a["newer"], seconds=120)
    p.open()
    it_is_there(p)
    p.settings()
    p.see(r"Android app \d+\.\d+\.\d+", 40, scroll=True)
    assert p.has(r"Android app " + re.escape(a["newer version"])), "it is not the newer one"
    p.picture("6-version")


def links_and_help(p, a):
    p.settings()
    p.touch("^Help$", scroll=True)
    p.see("Back to the app", 20)
    p.see("Installed version", 5)
    p.picture("7-help")
    p.back()
    p.see("Technical details", 20)
    p.touch("^New versions$", scroll=True)
    p.see("Open in your browser", 10)
    p.picture("8-link")
    p.touch("^(CANCEL|Cancel)$")
    assert APP in p.front()


def in_dark(p, a):
    p.close()
    shell("cmd uimode night yes")
    p.open()
    it_is_there(p)
    p.picture("9-dark")
    p.touch("^Import statements or add")
    p.touch("^Add one by hand$")
    time.sleep(3)
    shell("input tap 540 1740")                     # the field "What was it?". With the cursor there, the phone does not say what is on the screen
    time.sleep(4)
    p.picture("10-keyboard")
    assert "mInputShown=true" in shell("dumpsys input_method"), "there is no keyboard"
    p.back()
    p.back()
    shell("cmd uimode night no")


def what_android_says_of_it(p, a):
    """What the help tells people to look at, and what the same screen says of an app that does have internet."""
    said = {}
    for app in (BANK, APP):
        shell("am force-stop com.android.settings")
        shell(f"am start -a android.settings.APPLICATION_DETAILS_SETTINGS -d package:{app}")
        p.see("^Permissions$", 20)
        time.sleep(2)
        p.picture("11-permissions" if app == APP else "11-permissions-with-internet")
        said[app] = [t for t, _, _ in p.nodes() if re.search("ermission|data", t)]
        print(f"       {app}: {said[app]}")
    assert "No permissions requested" in said[APP]
    p.touch("^Permissions$")
    time.sleep(2)
    p.picture("11-inside")


def uninstalling_it_asks_about_the_data(p, a):
    shell(f"am start -a android.intent.action.DELETE -d package:{APP}")
    p.see("Keep .* of app data|Keep app data|app data", 15)
    p.picture("12-uninstall")
    p.touch("^(CANCEL|Cancel)$")


STEPS = [nothing_can_connect, it_starts_without_network, a_statement_is_imported, back_is_the_one_of_the_web, shared_with_the_app_open, several_shared_with_the_app_closed,
         the_data_is_there_after_closing, the_data_is_there_after_restarting, a_copy_is_saved, the_copy_brings_everything_back, a_copy_is_shared, another_key_cannot_replace_it,
         a_newer_version_keeps_the_data, links_and_help, in_dark, what_android_says_of_it, uninstalling_it_asks_about_the_data]


def too_old(asked):
    """A phone whose WebView is older than what the app needs: Android 10 as it came, that nobody has updated."""
    p = Phone(asked.out)
    adb("install", asked.app, seconds=120)
    shell(f"am start -W -n {MAIN}")
    p.see("Android System WebView", 30)
    p.picture("old-webview")
    p.touch("(?i)^Try again$")
    p.see("Android System WebView", 10)
    print("ok     an old WebView is explained")


def main():
    global PORT
    ask = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for name in ("app", "newer", "other", "bank", "out"):
        ask.add_argument(f"--{name}", required=name in ("app", "out"))
    ask.add_argument("--newer-version")
    ask.add_argument("--old", action="store_true", help="the phone has an old WebView (start_phone.sh 29)")
    asked = ask.parse_args()
    if asked.old:
        return too_old(asked)
    server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Here)
    PORT = server.server_port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    p, about = Phone(asked.out), {"newer": asked.newer, "newer version": asked.newer_version, "other": asked.other}
    for apk in (asked.app, asked.bank):
        adb("install", apk, seconds=120)
    failed, begun = [], time.time()
    for step in STEPS:
        name, from_ = step.__name__.replace("_", " "), time.time()
        if failed and from_ - begun > 900:             # something is very wrong, and the time is counted
            print(f"-      {name}: not tried")
            continue
        try:
            step(p, about)
            print(f"ok     {name} ({time.time() - from_:.0f} s)", flush=True)
        except Exception as e:                      # the next ones say more, and each run of the phone is expensive
            failed.append(name)
            print(f"FAILED {name} ({time.time() - from_:.0f} s): {type(e).__name__}: {e}", flush=True)
            kept = f"failed-{step.__name__}"
            p.picture(kept)
            with open(os.path.join(asked.out, f"{kept}.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(f"{t!r} {i} {at}" for t, i, at in p.nodes()) + "\n\n" + adb("logcat", "-d", "-t", "400", check=False))
            shell("input keyevent HOME")
            p.close()
            try:
                p.open()
            except Exception as again:
                print(f"       and it did not open again: {again}")
    with open(os.path.join(asked.out, "measures.json"), "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in about.items() if k in ("first start", "start with data", "processor to start", "memory")}, f, indent=1)
    print(open(f.name, encoding="utf-8").read())
    sys.exit(f"Failed: {failed}" if failed else 0)


if __name__ == "__main__":
    main()
