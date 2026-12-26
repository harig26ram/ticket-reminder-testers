package com.ticketreminder

import android.graphics.Bitmap
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.core.view.allViews
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.ticketreminder.data.StationSummary
import com.ticketreminder.ui.stations.Station3DView
import com.ticketreminder.ui.theme.AppTheme
import com.ticketreminder.ui.theme.ThemeMode
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.maplibre.android.camera.CameraPosition
import org.maplibre.android.camera.CameraUpdateFactory
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapView
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory
import java.io.File
import java.util.concurrent.atomic.AtomicReference
import kotlin.math.abs

@RunWith(AndroidJUnit4::class)
class StationMapProbe {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val overlays = listOf("station-preview-halo", "station-preview-dot", "station-preview-label")
    private val output by lazy {
        File(instrumentation.targetContext.getExternalFilesDir(null), "station-map-qa").apply { mkdirs() }
    }

    @Test fun compareStationCameraAndOverlays() {
        val mdu = StationSummary("MDU", "Madurai Jn", "", "Tamil Nadu", 9.91991, 78.11031)
        val mas = StationSummary("MAS", "Mgr Chennai Ctr", "", "Tamil Nadu", 13.08476, 80.27486)
        val station = mutableStateOf(mdu)
        compose.setContent {
            AppTheme(themeMode = ThemeMode.LIGHT) {
                Station3DView(station.value, {})
            }
        }
        val instance = AtomicReference<MapLibreMap>()
        compose.runOnIdle {
            compose.activity.window.decorView.allViews.filterIsInstance<MapView>().first()
                .getMapAsync { instance.set(it) }
        }
        compose.waitUntil(30_000) { instance.get() != null }
        val map = checkNotNull(instance.get())
        for (current in listOf(mdu, mas)) {
            compose.runOnIdle { station.value = current }
            compose.waitUntil(60_000) {
                var ready = false
                main {
                    val target = map.cameraPosition.target
                    ready = overlays.all { map.style?.getLayer(it) != null } && target != null &&
                        abs(target.latitude - current.lat) < .0001
                }
                ready
            }
            val prefix = current.code
            capture(map, "$prefix-tilted-all", 5000)
            val original = AtomicReference<CameraPosition>()
            main { original.set(map.cameraPosition) }
            for (layerId in overlays) {
                visible(map, overlays.toSet() - layerId)
                capture(map, "$prefix-tilted-without-" + layerId.substringAfterLast('-'))
            }
            visible(map, emptySet())
            capture(map, "$prefix-tilted-base")
            move(map, CameraPosition.Builder(original.get()).tilt(0.0).build())
            capture(map, "$prefix-level-base")
            visible(map, overlays.toSet())
            capture(map, "$prefix-level-all")
            move(map, CameraPosition.Builder(original.get())
                .zoom(original.get().zoom + 1)
                .target(LatLng(current.lat + .004, current.lng - .003)).build())
            capture(map, "$prefix-panned-zoomed")
            move(map, original.get())
        }
    }

    private fun main(block: () -> Unit) = instrumentation.runOnMainSync { block() }

    private fun visible(map: MapLibreMap, layerIds: Set<String>) = main {
        overlays.forEach { id ->
            checkNotNull(map.style?.getLayer(id)).setProperties(
                PropertyFactory.visibility(if (id in layerIds) Property.VISIBLE else Property.NONE),
            )
        }
    }

    private fun move(map: MapLibreMap, camera: CameraPosition) = main {
        map.moveCamera(CameraUpdateFactory.newCameraPosition(camera))
    }

    private fun capture(map: MapLibreMap, name: String, waitMillis: Long = 2100) {
        SystemClock.sleep(waitMillis)
        main {
            val properties = overlays.joinToString { id -> id + ":" + map.style?.getLayer(id)?.visibility?.value }
            File(output, "camera-and-layers.txt").appendText("$name " + map.cameraPosition + "; $properties\n")
        }
        val bitmap = checkNotNull(instrumentation.uiAutomation.takeScreenshot())
        File(output, "$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}
