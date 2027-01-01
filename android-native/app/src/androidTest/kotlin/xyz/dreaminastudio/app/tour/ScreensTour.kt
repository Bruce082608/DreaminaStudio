package xyz.dreaminastudio.app.tour

import android.app.Instrumentation
import android.content.Intent
import android.graphics.Point
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import android.view.accessibility.AccessibilityEvent
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import java.io.ByteArrayOutputStream
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import xyz.dreaminastudio.app.DreaminaApplication
import xyz.dreaminastudio.app.MainActivity
import xyz.dreaminastudio.core.model.AppearanceSettings
import xyz.dreaminastudio.core.model.ThemeMode

/**
 * Opens the real app against [SampleServer], walks through a script of taps and
 * saves a picture at every stop. Arguments: `tour` (script name), `theme`
 * (light or dark) and `guest` (true to start signed out).
 */
@RunWith(AndroidJUnit4::class)
class ScreensTour {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val device = UiDevice.getInstance(instrumentation)
    private val args = InstrumentationRegistry.getArguments()
    private val problems = mutableListOf<String>()
    private lateinit var server: SampleServer

    @Test
    fun walk() {
        val tour = args.getString("tour") ?: "create"
        val theme = args.getString("theme") ?: "light"
        val samples = instrumentation.context.assets
        server = SampleServer { name -> samples.open("sample/$name").use { it.readBytes() } }
        server.start()
        val folder = "$PICTURES/$theme"
        shell("mkdir -p $folder")
        shell("pm grant ${instrumentation.targetContext.packageName} android.permission.POST_NOTIFICATIONS")
        try {
            val container = (instrumentation.targetContext.applicationContext as DreaminaApplication).container
            instrumentation.runOnMainSync {
                container.serverConfigStore.saveConfig(server.url, "")
                container.themePreferenceStore.updateAppearance(
                    AppearanceSettings(themeMode = if (theme == "dark") ThemeMode.DARK else ThemeMode.LIGHT),
                )
            }
            if (args.getString("guest") == "true") container.tokenStore.clearToken() else container.tokenStore.saveToken("sample-token")
            instrumentation.targetContext.startActivity(
                Intent(instrumentation.targetContext, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK),
            )
            SystemClock.sleep(6000)
            val steps = samples.open("tour/$tour.txt").bufferedReader().readLines()
                .map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }
            steps.forEach { step(it, folder) }
        } finally {
            if (film != null) stopFilm()
            server.stop()
        }
        shell("sh -c 'true'")
        assertTrue(problems.joinToString("\n"), problems.isEmpty())
    }

    private fun step(line: String, folder: String) {
        val argument = line.substringAfter(' ', "")
        when (line.substringBefore(' ')) {
            "shot" -> {
                device.waitForIdle(1500)
                SystemClock.sleep(500)
                shell("screencap -p $folder/$argument.png")
            }
            "text" -> tap(By.text(argument), line)
            "has" -> tap(By.textContains(argument), line)
            "desc" -> tap(By.desc(argument), line)
            "last" -> tapLast(argument, line)
            "long" -> find(By.text(argument), line)?.longClick()
            "xy" -> at(argument).let { (x, y) -> device.click(x, y) }
            "swipe" -> at(argument).let { (x, y, toX, toY) ->
                device.drag(x, y, toX, toY, 24)
            }
            // Taps, drags and holds that don't wait for the screen to settle, for clips.
            "quick" -> tapNow(argument, line)
            "drag" -> argument.split(' ').let { (points, ms) -> at(points).let { (x, y, toX, toY) -> shell("input swipe $x $y $toX $toY $ms") } }
            "speed" -> {
                listOf("animator_duration_scale", "window_animation_scale", "transition_animation_scale")
                    .forEach { shell("settings put global $it $argument") }
                server.replyPace = 90L * argument.toLong()
            }
            "film" -> startFilm(argument)
            "cut" -> stopFilm()
            "type" -> find(By.clazz("android.widget.EditText"), line)?.text = argument
            "back" -> device.pressBack()
            "wait" -> SystemClock.sleep(argument.toLong())
            "listen" -> listen()
            "heard" -> say("$argument: ${heard()}")
            else -> Unit
        }
        if (line.substringBefore(' ') !in Unsettled) SystemClock.sleep(900)
    }

    private fun at(argument: String): List<Int> {
        val density = instrumentation.targetContext.resources.displayMetrics.density
        return argument.split(',').map { (it.trim().toFloat() * density).toInt() }
    }

    private fun find(selector: BySelector, line: String): UiObject2? {
        device.wait(Until.findObject(selector), 5000)?.let { return it }
        // The test framework reads from its own copy of the screen, which the app's events keep fresh.
        if (Build.VERSION.SDK_INT >= 34) instrumentation.uiAutomation.clearCache()
        device.findObject(selector)?.let {
            say("found only after reading the screen anew: $line; events since the last step: ${heard()}")
            return it
        }
        problems += "not found: $line\non offer: ${onOffer()}"
        return null
    }

    private val events = mutableMapOf<String, Int>()

    /** What the app told screen readers since this was last asked. */
    private fun heard(): String = synchronized(events) { events.toString().also { events.clear() } }

    private fun listen() = instrumentation.uiAutomation.setOnAccessibilityEventListener { event ->
        if (event.packageName != instrumentation.targetContext.packageName) return@setOnAccessibilityEventListener
        val kind = AccessibilityEvent.eventTypeToString(event.eventType) + "/" + event.contentChangeTypes
        synchronized(events) { events[kind] = (events[kind] ?: 0) + 1 }
    }

    private fun say(text: String) = instrumentation.sendStatus(
        0, Bundle().apply { putString(Instrumentation.REPORT_KEY_STREAMRESULT, "\n$text\n") },
    )

    /** What the screen offers to a screen reader at this moment, in short. */
    private fun onOffer(): String {
        val dump = ByteArrayOutputStream().also { runCatching { device.dumpWindowHierarchy(it) } }.toString()
        return Regex("<node [^>]*>").findAll(dump).mapNotNull { node ->
            fun of(name: String) = Regex(" $name=\"([^\"]*)\"").find(node.value)?.groupValues?.get(1).orEmpty()
            val words = listOf(of("text"), of("content-desc")).filter { it.isNotEmpty() }.joinToString("/")
            val tap = if (of("clickable") == "true") "*" else ""
            if (words.isEmpty() && tap.isEmpty()) null else "$tap$words${of("bounds")}"
        }.joinToString(" | ")
    }

    private fun tap(selector: BySelector, line: String) {
        find(selector, line)?.visibleCenter?.let { point: Point -> device.click(point.x, point.y) }
    }

    private fun tapLast(argument: String, line: String) {
        val found = device.findObjects(By.text(argument)) + device.findObjects(By.desc(argument))
        val target = found.lastOrNull()
        if (target == null) problems += "not found: $line" else target.click()
    }

    private fun tapNow(argument: String, line: String) {
        // Mid-animation a node can be gone by the time it is asked where it is.
        repeat(10) {
            val point = runCatching {
                (device.findObject(By.desc(argument)) ?: device.findObject(By.text(argument)))?.visibleCenter
            }.getOrNull()
            if (point != null) {
                device.click(point.x, point.y)
                return
            }
            SystemClock.sleep(60)
        }
        problems += "not found: $line"
    }

    private var film: ParcelFileDescriptor? = null

    /** Records until [stopFilm]. Runs next to the tour, so the descriptor is only closed at the end. */
    private fun startFilm(name: String) {
        shell("mkdir -p $PICTURES/motion")
        film = instrumentation.uiAutomation.executeShellCommand(
            "screenrecord --size 640x1386 --bit-rate 10000000 --time-limit 90 $PICTURES/motion/$name.mp4",
        )
        SystemClock.sleep(1500)
    }

    private fun stopFilm() {
        shell("pkill -INT screenrecord")
        SystemClock.sleep(2500)
        film?.close()
        film = null
    }

    private fun shell(command: String): String = device.executeShellCommand(command)

    private companion object {
        const val PICTURES = "/sdcard/Pictures/tour"
        val Unsettled = setOf("shot", "quick", "drag", "speed", "film", "cut")
    }
}
