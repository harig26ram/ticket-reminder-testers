#!/usr/bin/env bash
set -euo pipefail
if [[ ! -d "$ANDROID_HOME/platforms/android-36" || ! -d "$ANDROID_HOME/build-tools/36.0.0" ]]; then
    "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" 'platforms;android-36' 'build-tools;36.0.0'
fi
cd "$GITHUB_WORKSPACE/src"
cp "$GITHUB_WORKSPACE/scripts/android/StationMapUiProbe.kt" app/src/androidTest/java/com/ticketreminder/StationMapUiProbe.kt
bash ./gradlew assembleDebug assembleDebugAndroidTest --console=plain
