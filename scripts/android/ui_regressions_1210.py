"""Verify the 1.2.10 UI regressions on the signed release APK."""
import io
import re
import time
import traceback
import xml.etree.ElementTree as ET

from PIL import Image

from upgrade_129 import (
    adb, create_route, evidence, open_app, package_snapshot,
    record, rows, save, screenshot, seek, shell, tree, visit,
)


def clock_ink(name, light_icons):
    """Measure foreground pixels around the clock, away from notification icons."""
    image = Image.open(io.BytesIO(screenshot(name))).convert("RGB")
    width, height = image.size
    crop = image.crop((int(width * .02), int(height * .008),
                       int(width * .115), int(height * .029)))
    samples = list(crop.getdata())
    if light_icons:
        count = sum(min(pixel) >= 175 for pixel in samples)
    else:
        count = sum(max(pixel) <= 125 for pixel in samples)
    assert count >= len(samples) * .04, (name, count, len(samples))
    return count


def bounds(node):
    return list(map(int, re.findall(r"\d+", node.get("bounds", ""))))


def verify_chart():
    label = "Railway Board Dec-2025 (Current)"
    seek(label, tap=False, scroll="down")
    xml = tree()
    save("chart-rule.xml", xml)
    screenshot("chart-rule")
    nodes = list(ET.fromstring(xml).iter("node"))
    label_node = next(node for node in nodes if node.get("text") == label)
    label_bounds = bounds(label_node)
    radios = [node for node in nodes if node.get("class") == "android.widget.RadioButton"]
    radio = next(node for node in radios
                 if bounds(node)[1] <= label_bounds[3] and bounds(node)[3] >= label_bounds[1])
    assert label_bounds[2] < bounds(radio)[0], (label_bounds, bounds(radio))
    record("chart_rule", {"font_scale": shell("settings", "get", "system", "font_scale").strip(),
                          "label_bounds": label_bounds, "radio_bounds": bounds(radio)})


def verify_title(label, button, name):
    visit(button)
    seek(name, tap=False, seconds=25)
    evidence(label)


def main():
    adb("root")
    adb("wait-for-device")
    shell("settings", "put", "system", "font_scale", "1.15")
    shell("cmd", "uimode", "night", "no")
    for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        shell("settings", "put", "global", setting, "1")
    adb("install", "-g", "app.apk", timeout=90)
    version = package_snapshot("installed")
    assert version == "1.2.10", version
    open_app()
    visit("Set up reminders")
    seek("Continue", seconds=25, scroll="down")
    seek("Get Started", seconds=25, scroll="down")
    visit("Settings")
    visit("Light")
    light = clock_ink("light-status-bar", light_icons=False)
    visit("Dark")
    dark = clock_ink("dark-status-bar", light_icons=True)
    verify_chart()
    seek("Light", scroll="up")
    restored = clock_ink("restored-light-status-bar", light_icons=False)
    visit("System")
    system_light = clock_ink("system-light-status-bar", light_icons=False)
    shell("cmd", "uimode", "night", "yes")
    time.sleep(2)
    system_dark = clock_ink("system-dark-status-bar", light_icons=True)
    record("status_bar", {"light": light, "forced_dark": dark, "restored_light": restored,
                          "system_light": system_light, "system_dark": system_dark})
    shell("input", "keyevent", "4")

    visit("Routes")
    create_route("20607", 18)
    stored = rows("route")
    expected_title = next(row["name"] for row in stored["routes"] if row["trainNumber"] == "20607")
    assert " " in expected_title, expected_title
    verify_title("tracking-from-routes", "Track", expected_title)
    visit("Back")
    visit("Map")
    verify_title("tracking-from-map", "Track live", expected_title)
    record("tracking_titles", {"routes": expected_title, "map": expected_title})


try:
    main()
except Exception:
    save("failure.txt", traceback.format_exc())
    evidence("end-on-failure")
    raise
finally:
    save("crash-log.txt", adb("logcat", "-d", "-b", "crash", check=False))
