package com.ticketreminder

import android.graphics.Bitmap
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import androidx.core.view.allViews
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.ticketreminder.data.StationSummary
import com.ticketreminder.ui.stations.StationDetailScreen
import com.ticketreminder.ui.theme.AppTheme
import com.ticketreminder.ui.theme.ThemeMode
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapView
import java.io.File
import java.util.concurrent.atomic.AtomicReference
import kotlin.math.abs

@RunWith(AndroidJUnit4::class)
class StationMapUiProbe {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val output by lazy {
        File(instrumentation.targetContext.getExternalFilesDir(null), "station-map-qa").apply { mkdirs() }
    }

    @Test fun switchesStylesWithoutMovingTheStationCamera() {
        val mdu = StationSummary("MDU", "Madurai Jn", "", "Tamil Nadu", 9.91991, 78.11031)
        val mas = StationSummary("MAS", "Mgr Chennai Ctr", "", "Tamil Nadu", 13.08476, 80.27486)
        val station = mutableStateOf(mdu)
        val theme = mutableStateOf(ThemeMode.LIGHT)
        compose.setContent {
            AppTheme(themeMode = theme.value) {
                StationDetailScreen(station.value, {})
            }
        }
        val instance = AtomicReference<MapLibreMap>()
        compose.runOnIdle {
            compose.activity.window.decorView.allViews.filterIsInstance<MapView>().first()
                .getMapAsync(instance::set)
        }
        compose.waitUntil(30_000) { instance.get() != null }
        val map = requireNotNull(instance.get())
        for (current in listOf(mdu, mas)) {
            compose.runOnIdle {
                station.value = current
                theme.value = ThemeMode.LIGHT
            }
            waitOnMap { nearStation(map, current) && ready(map, "road_major_rail") }
            capture(map, current.code + "-light")
            val before = onMap { map.cameraPosition }
            assertEquals(0.0, before.tilt, .001)
            compose.onNodeWithContentDescription("Zoom in").performClick()
            waitOnMap { map.cameraPosition.zoom > before.zoom + .999 }
            val zoomed = onMap { map.cameraPosition }
            compose.runOnIdle { theme.value = ThemeMode.DARK }
            waitOnMap { ready(map, "railway") }
            val after = onMap { map.cameraPosition }
            assertEquals(zoomed.target?.latitude ?: 0.0, after.target?.latitude ?: 0.0, .00001)
            assertEquals(zoomed.target?.longitude ?: 0.0, after.target?.longitude ?: 0.0, .00001)
            assertEquals(zoomed.zoom, after.zoom, .01)
            capture(map, current.code + "-dark")
            compose.onNodeWithContentDescription("Recenter on station").performClick()
            waitOnMap { abs(map.cameraPosition.zoom - 14.5) < .02 && nearStation(map, current) }
            compose.onNodeWithContentDescription("Full-screen map").performClick()
            compose.onNodeWithContentDescription("Exit full-screen map").assertIsDisplayed()
            capture(map, current.code + "-full-screen")
            compose.onNodeWithContentDescription("Exit full-screen map").performClick()
            compose.onNodeWithContentDescription("Directions to " + current.name).assertIsDisplayed()
        }
        compose.onNodeWithContentDescription("Find approximate location").performClick()
        val waitUntil = SystemClock.elapsedRealtime() + 8_000
        var denied = false
        while (SystemClock.elapsedRealtime() < waitUntil && !denied) {
            val root = instrumentation.uiAutomation.rootInActiveWindow
            val button = root?.findAccessibilityNodeInfosByViewId(
                root.packageName.toString() + ":id/permission_deny_button",
            )?.firstOrNull()
            if (button != null) denied = button.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK)
            else SystemClock.sleep(250)
        }
        check(denied) { "The location control did not show the Android permission prompt" }
        compose.onNodeWithContentDescription("Recenter on station").assertIsDisplayed()
        capture(map, "MAS-location-denied")
    }

    private fun nearStation(map: MapLibreMap, station: StationSummary): Boolean {
        val target = map.cameraPosition.target ?: return false
        return abs(target.latitude - station.lat) < .0001 && abs(target.longitude - station.lng) < .0001
    }

    private fun ready(map: MapLibreMap, railLayer: String): Boolean =
        map.style?.getLayer(railLayer) != null && map.style?.getLayer("station-preview-dot") != null

    private fun <T : Any> onMap(block: () -> T): T {
        val result = AtomicReference<T>()
        instrumentation.runOnMainSync { result.set(block()) }
        return checkNotNull(result.get())
    }

    private fun waitOnMap(condition: () -> Boolean) =
        compose.waitUntil(60_000) { onMap(condition) }

    private fun capture(map: MapLibreMap, name: String) {
        SystemClock.sleep(2500)
        File(output, "camera-and-layers.txt").appendText(name + " " + onMap { map.cameraPosition } + "\n")
        val bitmap = checkNotNull(instrumentation.uiAutomation.takeScreenshot())
        File(output, "$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}
