package com.zipnow.jarvis

import android.Manifest
import android.app.AppOpsManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.IBinder
import android.os.Looper
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

/** What the phone knows about its owner today: steps, minutes the screen was on, and where it is. Only sent to people the owner connected with and chose to share with. */
object Sense {
    fun has(c: Context, p: String) = c.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    fun day(): String = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())

    fun usageAllowed(c: Context): Boolean {
        val ops = c.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
        val mode = if (Build.VERSION.SDK_INT >= 29) ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, android.os.Process.myUid(), c.packageName)
        else @Suppress("DEPRECATION") ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, android.os.Process.myUid(), c.packageName)
        return mode == AppOpsManager.MODE_ALLOWED
    }

    /** Minutes the screen was on since midnight (needs "usage access", which the person allows once in Android settings). -1 when not allowed. */
    fun screenMinutes(c: Context): Int {
        if (!usageAllowed(c)) return -1
        val start = Calendar.getInstance().apply { set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0) }.timeInMillis
        val now = System.currentTimeMillis()
        val ev = (c.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager).queryEvents(start, now)
        val e = UsageEvents.Event()
        var on = -1L
        var total = 0L
        while (ev.hasNextEvent()) {
            ev.getNextEvent(e)
            if (e.eventType == 15 /* SCREEN_INTERACTIVE */) on = e.timeStamp
            if (e.eventType == 16 /* SCREEN_NON_INTERACTIVE */ && on >= 0) { total += e.timeStamp - on; on = -1 }
        }
        if (on >= 0) total += now - on
        return (total / 60000).toInt()
    }

    /** The step sensor counts since the phone started; today's steps = that minus the count at midnight (kept on the phone). */
    fun stepsFrom(c: Context, total: Long): Int {
        val sp = c.getSharedPreferences("steps", Context.MODE_PRIVATE)
        var base = sp.getLong("base", -1)
        if (sp.getString("day", "") != day() || base < 0 || total < base) {
            base = total
            sp.edit().putString("day", day()).putLong("base", base).apply()
        }
        val n = (total - base).toInt()
        sp.edit().putInt("today", n).apply()
        return n
    }

    fun savedSteps(c: Context): Int {
        val sp = c.getSharedPreferences("steps", Context.MODE_PRIVATE)
        return if (sp.getString("day", "") == day()) sp.getInt("today", 0) else 0
    }

    fun perms(c: Context): JSONObject = JSONObject()
        .put("location", has(c, Manifest.permission.ACCESS_FINE_LOCATION))
        .put("steps", Build.VERSION.SDK_INT < 29 || has(c, Manifest.permission.ACTIVITY_RECOGNITION))
        .put("screen", usageAllowed(c))
}

/** Keeps the phone's position and steps fresh and sends them to every person the owner shares with, every few seconds, while sharing is on. */
class PlaceService : Service(), LocationListener, SensorEventListener {
    private var last: Location? = null
    private var steps = 0
    @Volatile private var running = false

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Sharing your location", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.ic_menu_mylocation).setContentTitle("Talkwise is sharing your location")
            .setContentText("Only with people you connected with. Open Talkwise to pause.").setContentIntent(open).setOngoing(true).build()
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(1701, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION) else startForeground(1701, n)
        } catch (e: Exception) {
            stopSelf(); return START_NOT_STICKY
        }
        if (!running) {
            running = true
            listen()
            Thread { loop() }.start()
        }
        return START_STICKY
    }

    @Suppress("MissingPermission")
    private fun listen() {
        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        if (Sense.has(this, Manifest.permission.ACCESS_FINE_LOCATION)) {
            for (p in listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)) {
                try {
                    if (lm.isProviderEnabled(p)) {
                        lm.requestLocationUpdates(p, 30_000L, 15f, this, Looper.getMainLooper())
                        lm.getLastKnownLocation(p)?.let { if (last == null || it.time > last!!.time) last = it }
                    }
                } catch (e: Exception) { /* provider not available */ }
            }
        }
        if (Build.VERSION.SDK_INT < 29 || Sense.has(this, Manifest.permission.ACTIVITY_RECOGNITION)) {
            val sm = getSystemService(Context.SENSOR_SERVICE) as SensorManager
            sm.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)?.let { sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL) }
        }
    }

    override fun onLocationChanged(l: Location) { last = l }
    @Deprecated("Deprecated in Java") override fun onStatusChanged(p: String?, s: Int, e: android.os.Bundle?) {}
    override fun onAccuracyChanged(s: Sensor?, a: Int) {}

    /** The step sensor counts since the phone started; today's steps = that minus the count at midnight (kept on the phone). */
    override fun onSensorChanged(e: SensorEvent) {
        steps = Sense.stepsFrom(this, e.values[0].toLong())
    }

    private fun loop() {
        while (running && Prefs.sharing(this)) {
            try { checkIncoming(this) } catch (e: Exception) { }
            try { shareOnce(this, last, maxOf(steps, Sense.savedSteps(this))) } catch (e: Exception) { /* try again next minute */ }
            Thread.sleep(8_000)
        }
        stopSelf()
    }

    override fun onDestroy() {
        running = false
        try { (getSystemService(Context.LOCATION_SERVICE) as LocationManager).removeUpdates(this) } catch (e: Exception) { }
        try { (getSystemService(Context.SENSOR_SERVICE) as SensorManager).unregisterListener(this) } catch (e: Exception) { }
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "sharing"

        /** Someone is calling: a loud notification that opens Talkwise (the ringing screen with their name is inside the app). */
        fun checkIncoming(c: Context) {
            val r = Api.request(c, "GET", "/api/app/circle/incoming-call")
            val nm = c.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (r.status != 200 || !JSONObject(r.body).optBoolean("ringing")) { nm.cancel(1702); return }
            val j = JSONObject(r.body)
            nm.createNotificationChannel(NotificationChannel("calls", "Incoming calls", NotificationManager.IMPORTANCE_HIGH))
            val open = PendingIntent.getActivity(c, 1, Intent(c, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val n = Notification.Builder(c, "calls").setSmallIcon(android.R.drawable.ic_menu_call).setContentTitle(j.optString("name") + " is calling")
                .setContentText("Tap to answer a " + (if (j.optString("mode") == "voice") "voice" else "video") + " call").setCategory(Notification.CATEGORY_CALL)
                .setContentIntent(open).setFullScreenIntent(open, true).setAutoCancel(true).setTimeoutAfter(45_000).build()
            nm.notify(1702, n)
        }

        fun sync(c: Context) {
            if (Prefs.sharing(c) && Sense.has(c, Manifest.permission.ACCESS_FINE_LOCATION)) {
                try { c.startForegroundService(Intent(c, PlaceService::class.java)) } catch (e: Exception) { /* only allowed while the app is open */ }
            } else c.stopService(Intent(c, PlaceService::class.java))
        }

        private var linksCache: JSONArray? = null
        private var linksAt = 0L
        private var lastLat = 0.0
        private var lastLon = 0.0
        private var lastSteps = -1
        private var lastSent = 0L

        /** Sends where the owner is to everyone who is connected and has not been paused. Returns how many people got it.
         *  Nothing is sent when nothing changed (moved less than 15 m, same steps, under 45 s ago), and the list of people is asked for only every 30 s: less battery, less data, a calmer server. */
        fun shareOnce(c: Context, loc: Location?, steps: Int): Int {
            if (loc == null) return 0
            val now = System.currentTimeMillis()
            val moved = FloatArray(1)
            Location.distanceBetween(lastLat, lastLon, loc.latitude, loc.longitude, moved)
            if (steps == lastSteps && moved[0] < 15f && now - lastSent < 45_000) return 0
            if (linksCache == null || now - linksAt > 30_000) {
                val list = Api.request(c, "GET", "/api/app/circle")
                if (list.status != 200) return 0
                linksCache = JSONArray(list.body)
                linksAt = now
            }
            val links = linksCache ?: return 0
            var n = 0
            val body = JSONObject().put("lat", loc.latitude).put("lon", loc.longitude).put("accuracy", loc.accuracy.toDouble()).put("steps", steps)
                .put("screen_min", maxOf(Sense.screenMinutes(c), 0)).put("day", Sense.day()).toString()
            for (i in 0 until links.length()) {
                val l = links.getJSONObject(i)
                if (l.optString("status") == "active" && l.optBoolean("iShare")) {
                    if (Api.request(c, "POST", "/api/app/circle/${l.getString("id")}/location", body).status == 200) n++
                }
            }
            lastLat = loc.latitude; lastLon = loc.longitude; lastSteps = steps; lastSent = now
            return n
        }
    }
}
