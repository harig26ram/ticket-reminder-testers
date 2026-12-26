"""Install 1.2.10 through the signed 1.2.9 app and verify data retention."""
import re
import traceback

from upgrade_129 import (
    ROOT, adb, create_route, evidence, install_upgrade, open_app, package_snapshot,
    record, rows, save, seek, shell, visit,
)

EXAMPLES = (("20602", 15, "Confirmed"), ("20607", 18, "Booked"))
ALERT_FIELDS = ("arpState", "bookingState", "tatkalState", "chartState")


def set_booking_status(number, status):
    seek("Edit booking status", "Booking status", scroll="down")
    seek(status, scroll="down")
    visit("Save status")
    seek(status, tap=False, scroll="down")
    evidence(f"129-booking-{number}")


def exact_alarms(snapshot):
    dump = (ROOT / f"{snapshot}-alarm.txt").read_text()
    return sorted(
        int(match[1]) for match in re.finditer(
            r"(?m)^[ \t]*RTC_WAKEUP #\d+: Alarm\{\w+ type 0 when (\d+) com\.ticketreminder\}\r?\n"
            r"[ \t]+tag=\*walarm\*:com\.ticketreminder/\.scheduling\.AlarmReceiver\r?\n"
            r"[^\n]*\n[ \t]+window=0\b",
            dump,
        )
    )


def package_details(snapshot):
    dump = (ROOT / f"{snapshot}-package.txt").read_text()
    return {
        "version_code": int(re.search(r"versionCode=(\d+)", dump)[1]),
        "user_id": re.search(r"(?m)^\s*userId=(\d+)", dump)[1],
        "first_install": re.search(r"(?m)^\s*firstInstallTime=([^\r\n]+)", dump)[1],
        "last_update": re.search(r"(?m)^\s*lastUpdateTime=([^\r\n]+)", dump)[1],
    }


def check_baseline(data):
    routes = {route["id"]: route["trainNumber"] for route in data["routes"]}
    assert len(routes) == len(data["trips"]) == len(EXAMPLES), data
    statuses = {}
    for trip in data["trips"]:
        statuses[routes[trip["routeId"]]] = trip["bookingStatus"]
        assert all(trip[field] == "SCHEDULED" for field in ALERT_FIELDS), trip
    expected = {number: status.upper() for number, _, status in EXAMPLES}
    assert statuses == expected, statuses
    return statuses


def verify_booking_from_calendar(number, status):
    seek("Reminders", tap=False)
    seek(number + " · ", substring=True, scroll="down", seconds=36)
    seek("Check PNR", tap=False)
    seek("Edit booking status", "Booking status", tap=False, scroll="down")
    seek(status, tap=False, scroll="down")
    evidence(f"1210-booking-{number}")
    visit("Back")


def advance_onboarding(button, next_step):
    for _ in range(3):
        seek("Later", seconds=4, optional=True)
        if seek(next_step, tap=False, seconds=6, optional=True):
            return
        seek(button, seconds=10, scroll="down", optional=True)
    seek(next_step, tap=False, seconds=10)


def main():
    adb("root")
    adb("wait-for-device")
    shell("cmd", "uimode", "night", "no")
    shell("settings", "put", "system", "font_scale", "1.15")
    for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        shell("settings", "put", "global", setting, "1")
    # Only the baseline is available as a runner APK. The app downloads the target release.
    adb("install", "-g", "app.apk", timeout=90)
    assert package_snapshot("129-clean") == "1.2.9"
    open_app()
    # Defer the launch offer so the test fixtures exist before updating.
    seek("Later", seconds=18, optional=True)
    advance_onboarding("Set up reminders", "Step 2 of 3")
    advance_onboarding("Continue", "Step 3 of 3")
    seek("Get Started", scroll="down")
    seek("Later", seconds=9, optional=True)
    visit("Routes")
    for number, day, status in EXAMPLES:
        create_route(number, day, after_save=lambda: set_booking_status(number, status),
                     evidence_prefix="129")

    visit("Reminders")
    seek("All upcoming · 8", tap=False, scroll="down")
    evidence("129-reminders")
    before = rows("129")
    statuses = check_baseline(before)
    assert package_snapshot("129-before") == "1.2.9"
    old_package = package_details("129-before")
    old_alarms = exact_alarms("129-before")
    assert len(old_alarms) == 8, old_alarms
    record("baseline", {"routes": 2, "journeys": 2, "statuses": statuses,
                        "exact_alarm_times_ms": old_alarms, "package": old_package})

    install_upgrade("1.2.10", "129")
    assert package_snapshot("1210-before-reopen") == "1.2.10"
    new_package = package_details("1210-before-reopen")
    assert old_package["version_code"] == 12 and new_package["version_code"] == 13
    assert new_package["first_install"] == old_package["first_install"]
    assert new_package["user_id"] == old_package["user_id"]
    assert new_package["last_update"] != old_package["last_update"]
    record("in_app_install", new_package)
    new_alarms = exact_alarms("1210-before-reopen")
    assert new_alarms == old_alarms, {"before": old_alarms, "after": new_alarms}
    record("alarm_manager", {"retained": len(new_alarms), "exact_alarm_times_ms": new_alarms})

    open_app()
    seek("Routes", tap=False, seconds=36)
    after = rows("1210")
    assert after["routes"] == before["routes"], {"before": before["routes"], "after": after["routes"]}
    assert after["trips"] == before["trips"], {"before": before["trips"], "after": after["trips"]}
    record("database_retention", {"routes": 2, "journeys": 2, "statuses": check_baseline(after)})

    visit("Routes")
    evidence("1210-routes")
    for number, _, _ in reversed(EXAMPLES):
        seek(number, tap=False, scroll="down")
    visit("Reminders")
    seek("All upcoming · 8", tap=False, scroll="down")
    evidence("1210-reminders")
    for number, _, status in EXAMPLES:
        verify_booking_from_calendar(number, status)
    record("ui_retention", {"routes": 2, "booking_statuses": statuses, "upcoming_reminders": 8})


try:
    main()
except Exception:
    save("failure.txt", traceback.format_exc())
    evidence("end-on-failure")
    raise
finally:
    save("crash-log.txt", adb("logcat", "-d", "-b", "crash", check=False))
