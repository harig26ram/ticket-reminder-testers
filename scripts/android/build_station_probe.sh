#!/usr/bin/env bash
set -euo pipefail
sdkmanager 'platforms;android-36' 'build-tools;36.0.0'
cd "$GITHUB_WORKSPACE/src"
cp "$GITHUB_WORKSPACE/scripts/android/StationMapProbe.kt" app/src/androidTest/java/com/ticketreminder/StationMapProbe.kt
./gradlew assembleDebug assembleDebugAndroidTest --console=plain
