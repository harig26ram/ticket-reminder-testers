#!/usr/bin/env bash
set -euo pipefail
sdkmanager 'platforms;android-36' 'build-tools;36.0.0'
cp scripts/android/StationMapProbe.kt src/app/src/androidTest/java/com/ticketreminder/StationMapProbe.kt
cd src
./gradlew assembleDebug assembleDebugAndroidTest --console=plain
