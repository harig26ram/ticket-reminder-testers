"""Exercise the published Android APKs on the mobile-agent-testers emulator."""
import datetime
import json
import re
import sqlite3
import subprocess
import time
import traceback
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = "com.ticketreminder"
ROOT = Path("results/upgrade")
ROOT.mkdir(parents=True, exist_ok=True)
REPORT = ROOT / "checks.json"
checks = {}


def adb(*args, check=True, timeout=30):
    return subprocess.run(["adb", *args], check=check, timeout=timeout, capture_output=True).stdout


def shell(*args):
    return adb("shell", *map(str, args)).decode(errors="replace")


def save(name, data):
    (ROOT / name).write_bytes(data if isinstance(data, bytes) else data.encode())


def record(name, value):
    checks[name] = value
    save("checks.json", json.dumps(checks, indent=2))
    print(f"{name}: {value}", flush=True)


def screenshot(name):
    image = adb("exec-out", "screencap", "-p")
    save(name + ".png", image)
    return image


def tree():
    # The current device UI may briefly be busy during a screen transition.
    adb("shell", "uiautomator", "dump", "/sdcard/upgrade-ui.xml", check=False, timeout=12)
    return adb("exec-out", "cat", "/sdcard/upgrade-ui.xml", check=False)


def find(nodes, labels, *, substring=False, min_y=0):
    # Compose can expose a decorative icon with the same label as the action.
    nodes = list(nodes)
    clickable = {child for node in nodes if node.get("clickable") == "true" for child in node.iter()}
    nodes.sort(key=lambda node: node not in clickable)
    for label in labels:
        for node in nodes:
            attrs = node.attrib
            if attrs.get("enabled") != "true":
                continue
            values = [attrs.get("text", ""), attrs.get("content-desc", "")]
            values += [attrs.get("resource-id", "").split("/")[-1]]
            if any(label == value or (substring and label in value) for value in values):
                coords = list(map(int, re.findall(r"\d+", attrs.get("bounds", ""))))
                if len(coords) == 4 and coords[0] < coords[2] and min_y <= coords[1] < coords[3]:
                    return coords
    return None


def swipe(direction):
    x, y = dimensions()
    low, high = int(y * .33), int(y * .77)
    shell("input", "swipe", x // 2, *( (high, x // 2, low) if direction == "down"
                                      else (low, x // 2, high) ), 370)


def dimensions():
    return tuple(map(int, re.findall(r"(\d+)x(\d+)", shell("wm", "size"))[-1]))


def seek(*labels, seconds=25, tap=True, scroll=None, substring=False, optional=False, min_y=0):
    until = time.monotonic() + seconds
    latest = b""
    while time.monotonic() < until:
        try:
            latest = tree()
            node = find(ET.fromstring(latest).iter("node"), labels, substring=substring, min_y=min_y)
        except (ET.ParseError, subprocess.TimeoutExpired):
            continue
        if node:
            if tap:
                left, top, right, bottom = node
                shell("input", "tap", (left + right) // 2, (top + bottom) // 2)
                time.sleep(.36)
            return True
        if scroll:
            swipe(scroll)
        else:
            time.sleep(.4)
    if optional:
        return False
    save("failed-ui.xml", latest)
    screenshot("failed-ui")
    raise AssertionError(f"Could not find {labels}")


def evidence(name):
    screenshot(name)
    save(name + ".xml", tree())


def package_snapshot(label):
    info = shell("dumpsys", "package", PACKAGE)
    alarms = shell("dumpsys", "alarm")
    save(label + "-package.txt", info)
    save(label + "-alarm.txt", alarms)
    return re.search(r"versionName=(\S+)", info)[1]


def rows(label):
    directory = ROOT / (label + "-database")
    directory.mkdir(exist_ok=True)
    base = f"/data/user/0/{PACKAGE}/databases/booking.db"
    for suffix in ("", "-wal"):
        path = base + suffix
        exists = adb("shell", "ls", path, check=False).decode(errors="replace")
        if exists.strip() == path:
            (directory / ("booking.db" + suffix)).write_bytes(adb("exec-out", "cat", path))
    with sqlite3.connect(directory / "booking.db") as db:
        db.row_factory = sqlite3.Row
        return {table: [dict(row) for row in db.execute(f"select * from {table} order by id")]
                for table in ("routes", "trips")}


def open_app():
    shell("am", "start", "-n", PACKAGE + "/.MainActivity")


def visit(*labels):
    seek(*labels, seconds=28)
    time.sleep(.7)


def create_route(number, day, after_save=None, evidence_prefix="128"):
    visit("Add route", "Add Route")
    seek("Train number or name", substring=True)
    shell("input", "text", number)
    time.sleep(2.5)
    shell("input", "keyevent", "4")
    # Store a separate set of alerts for each route. Three months ahead keeps
    # both general booking alert dates in the future in every calendar month.
    seek("Choose journey date", scroll="down", seconds=45)
    for _ in range(3):
        seek("Next month", "next", seconds=12)
    seek(str(day), seconds=12)
    seek("OK", "ok", "button1", seconds=12)
    evidence(f"{evidence_prefix}-preview-{number}")
    seek("Save", seconds=30)
    seek("Check PNR", seconds=30, tap=False)
    if after_save is not None:
        after_save()
    visit("Back")
    seek("Routes", seconds=30, tap=False)
    seek(number, seconds=30, tap=False, substring=True, scroll="up")


def supply_missing_examples():
    """Populate missing synthetic data if a timetable or start-up layout blocks the editor."""
    shell("am", "force-stop", PACKAGE)
    rows("fixture-source")
    db_path = ROOT / "fixture-source" / "booking.db"
    patched = ROOT / "fixture.db"
    with sqlite3.connect(db_path) as source, sqlite3.connect(patched) as target:
        source.backup(target)
        now = datetime.datetime.now(datetime.timezone.utc)
        for offset, fixture in enumerate([
            ("20602", "Bodi to Chennai QA", "BDNK", "MAS", 75300, 28500, "SLEEPER"),
            ("20607", "Chennai to Mysuru QA", "MAS", "MYS", 21000, 44400, "CHAIR_CAR"),
        ]):
            number, name, origin, destination, departure, arrival, travel_class = fixture
            route = target.execute("select id from routes where trainNumber = ?", (number,)).fetchone()
            if route is None:
                route_id = target.execute(
                    """insert into routes (trainNumber, name, fromStationCode, toStationCode,
                       departureTime, arrivalTime, travelClass, tatkalEnabled, scheduleCached, createdAt)
                       values (?, ?, ?, ?, ?, ?, ?, 1, 0, ?)""",
                    (number, name, origin, destination, departure, arrival, travel_class,
                     int(now.timestamp() * 1000)),
                ).lastrowid
            else:
                route_id = route[0]
            if target.execute("select 1 from trips where routeId = ?", (route_id,)).fetchone() is None:
                day = now.date() + datetime.timedelta(days=84 + 3 * offset)
                target.execute(
                    "insert into trips (routeId, journeyDate, createdAt) values (?, ?, ?)",
                    (route_id, day.isoformat(), int(now.timestamp() * 1000)),
                )
        target.commit()
        target.execute("pragma journal_mode=delete")
    base = f"/data/user/0/{PACKAGE}/databases/booking.db"
    adb("push", str(patched), "/data/local/tmp/upgrade-fixture.db")
    shell("cp", "/data/local/tmp/upgrade-fixture.db", base)
    shell("rm", "-f", base + "-wal", base + "-shm")
    open_app()
    # The app's own boot receiver reads the seeded trips and schedules reminders.
    adb("reboot")
    adb("wait-for-device", timeout=110)
    until = time.monotonic() + 100
    while shell("getprop", "sys.boot_completed").strip() != "1":
        assert time.monotonic() < until, "Emulator failed to reboot"
        time.sleep(2)
    shell("input", "keyevent", "82")
    adb("root")
    adb("wait-for-device")
    open_app()
    seek("Routes", seconds=40, tap=False)


def install_upgrade(target="1.2.9", evidence_prefix="128"):
    visit("Map")
    visit("Settings")
    seek("Check for updates", scroll="down", seconds=45)
    seek(target, substring=True, tap=False)
    evidence(f"{evidence_prefix}-update-offer")
    visit("Update")
    for step in range(8):
        time_limit = 150 if not step else 45
        until = time.monotonic() + time_limit
        while time.monotonic() < until:
            output = shell("dumpsys", "package", PACKAGE)
            if re.search(rf"versionName={re.escape(target)}\s", output):
                return
            try:
                nodes = list(ET.fromstring(tree()).iter("node"))
            except (ET.ParseError, subprocess.TimeoutExpired):
                continue
            for labels in (("Install", "install_button"),
                           ("Settings",), ("Allow from this source",),
                           ("Update",), ("Continue",)):
                if not find(nodes, labels):
                    continue
                texts = " ".join(n.get("text", "") for n in nodes)
                if labels == ("Settings",) and ("unknown" not in texts.lower() and "source" not in texts.lower()):
                    continue
                if labels == ("Update",) and "Update Available" not in texts and not any(
                    "packageinstaller" in n.get("package", "") for n in nodes
                ):
                    continue
                if "Couldn’t download or verify" in texts:
                    raise AssertionError("The app could not download or verify the update")
                evidence(f"install-{step}-{labels[0].replace(' ', '-')}")
                seek(*labels, seconds=10)
                if labels == ("Allow from this source",):
                    shell("input", "keyevent", "4")
                break
            else:
                time.sleep(2)
                continue
            break
    assert re.search(rf"versionName={re.escape(target)}\s", shell("dumpsys", "package", PACKAGE)), (
        f"Installer did not update the app to {target}"
    )


def ui_after():
    visit("Map")
    visit("Settings")
    evidence("129-settings-light")
    visit("Dark")
    evidence("129-settings-dark")

    def glass_checked():
        nodes = list(ET.fromstring(tree()).iter("node"))
        panel = next(n for n in nodes if n.get("checkable") == "true" and
                     any(child.get("text") == "Liquid glass" for child in n))
        return panel.get("checked") == "true"

    assert glass_checked(), "Liquid glass should start enabled"
    visit("Liquid glass")
    assert not glass_checked(), "Tapping the Liquid glass row did not disable it"
    evidence("129-settings-solid")
    visit("Liquid glass")
    assert glass_checked(), "Tapping the Liquid glass row did not restore it"
    visit("Updates")
    seek("Check for updates", scroll="down", seconds=14, tap=False)
    evidence("129-app-updates")
    record("appearance_and_update_shortcut", "Light, dark and glass toggle exercised. Updates opened the App Updates controls.")
    # The Settings back button is in the scrollable header after using Updates.
    shell("input", "keyevent", "4")
    clips = subprocess.Popen(["adb", "shell", "screenrecord", "--bit-rate", "4500000", "--time-limit",
                              "140", "/data/local/tmp/upgrade-motion.mp4"])
    try:
        tab_y = int(dimensions()[1] * .81)
        for tab in ("Routes", "Reminders", "Track", "Stations", "Map", "Reminders"):
            seek(tab, min_y=tab_y)
            evidence("129-tab-" + tab.lower())
        evidence("129-reminders")
        seek("Next month", "Next", seconds=12)
        visit("Today")
        seek("Show all", seconds=12)
        visit("Routes")
        evidence("129-routes-dark")
        # Match a route card's own Track action, not the bottom navigation button.
        nodes = list(ET.fromstring(tree()).iter("node"))
        actions = [n for n in nodes if n.get("text") == "Track"]
        if len(actions) > 1:
            x1, y1, x2, y2 = map(int, re.findall(r"\d+", actions[0].get("bounds")))
            shell("input", "tap", (x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(8)
            evidence("129-route-tracking")
        record("navigation_motion", "Tab navigation and calendar month/day transitions exercised with animations enabled.")
    finally:
        shell("pkill", "-INT", "screenrecord")
        clips.wait(timeout=20)
        adb("pull", "/data/local/tmp/upgrade-motion.mp4", str(ROOT / "upgrade-motion.mp4"), check=False)


def main():
    adb("root")
    adb("wait-for-device")
    for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        shell("settings", "put", "global", setting, "1")
        assert shell("settings", "get", "global", setting).strip() in ("1", "1.0")
    shell("settings", "put", "system", "font_scale", "1.15")
    shell("cmd", "uimode", "night", "no")
    # Base APK is passed through the tester's normal artifact pipeline.
    adb("install", "-g", "app.apk", timeout=90)
    start_version = package_snapshot("start")
    assert start_version in ("1.2.8", "1.2.9")
    open_app()
    seek("Later", seconds=12, optional=True)
    visit("Set up reminders")
    seek("Continue", seconds=25, scroll="down")
    seek("Get Started", seconds=25, scroll="down")
    seek("Later", seconds=9, optional=True)
    visit("Routes")
    try:
        create_route("20602", 15)
        create_route("20607", 18)
        record("fixture_source", "Two routes and journeys saved through the 1.2.8 app UI.")
    except (AssertionError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as failure:
        record("fixture_source", f"UI setup stopped at {failure}. Missing examples seeded on the isolated emulator, then scheduled by the app after reboot.")
        supply_missing_examples()
    visit("Reminders")
    evidence("128-reminders")
    before = rows("128")
    assert len(before["routes"]) == 2 and len(before["trips"]) == 2, before
    if start_version == "1.2.9":
        record("mode", "Focused 1.2.9 UI and animation test on the signed release.")
        ui_after()
        return
    assert package_snapshot("128-seeded") == "1.2.8"
    record("baseline", before)
    install_upgrade()
    open_app()
    seek("Routes", seconds=35, tap=False)
    assert package_snapshot("129-upgraded") == "1.2.9"
    record("upgrade", "Android installed 1.2.9 through the app's own Check for updates and system installer.")
    after = rows("129")
    save("129-rows.json", json.dumps(after, indent=2))
    for table in ("routes", "trips"):
        assert before[table] == after[table], f"{table} changed during upgrade"
    record("retention", "Both routes, both trips and every stored reminder field are identical after the upgrade.")
    visit("Routes")
    for number in ("20602", "20607"):
        seek(number, tap=False, substring=True)
    visit("Reminders")
    seek("All upcoming", substring=True, tap=False, scroll="down")
    evidence("129-reminders-retained")
    ui_after()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        save("failure.txt", traceback.format_exc())
        evidence("end-on-failure")
        raise
    finally:
        save("crash-log.txt", adb("logcat", "-d", "-b", "crash", check=False))
