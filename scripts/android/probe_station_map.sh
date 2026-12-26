#!/usr/bin/env bash
set -euo pipefail
out="results/${PERSONA:-anna}"
mkdir -p "$out"
adb install -r -g app.apk
adb install -r -t probe.apk
set +e
adb shell am instrument -w -e class com.ticketreminder.StationMapProbe com.ticketreminder.test/androidx.test.runner.AndroidJUnitRunner | tee "$out/probe.txt"
set -e
adb pull /sdcard/Android/data/com.ticketreminder/files/station-map-qa "$out" || true
adb logcat -d -s MapLibre AndroidRuntime TestRunner > "$out/logcat.txt"
grep -Eq 'OK \(1 test\)' "$out/probe.txt"
