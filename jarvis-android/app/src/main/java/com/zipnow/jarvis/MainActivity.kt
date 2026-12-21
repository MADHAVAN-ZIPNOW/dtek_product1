package com.zipnow.jarvis

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.telecom.TelecomManager
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import android.provider.Settings
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONArray
import org.json.JSONObject

/** The whole app is a screen of web pages (the Jarvis look, with the 3D orb) that talks to the phone through [Bridge]. */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private val waiting = HashMap<Int, (Intent?, Int) -> Unit>()
    private var permCallback: (() -> Unit)? = null
    private var launchCallId: String? = null
    private var ringer: android.media.Ringtone? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        setContentView(web)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.allowFileAccess = true
        web.settings.mediaPlaybackRequiresUserGesture = true
        web.setBackgroundColor(0xFFF4F5FA.toInt())
        // Android 15 and newer draw apps edge to edge: nothing resizes for the keyboard and the screen runs under the status bar. Keep the page clear of the
        // status bar, the navigation bar and the keyboard, so the text being typed is always visible.
        if (Build.VERSION.SDK_INT >= 35) {
            web.setOnApplyWindowInsetsListener { v, insets ->
                val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars() or android.view.WindowInsets.Type.displayCutout())
                val ime = insets.getInsets(android.view.WindowInsets.Type.ime())
                v.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, ime.bottom))
                android.view.WindowInsets.CONSUMED
            }
        }
        web.webViewClient = WebViewClient()
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        web.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(m: android.webkit.ConsoleMessage): Boolean {
                if (BuildConfig.DEBUG) android.util.Log.d("JarvisWeb", "${m.message()} (${m.sourceId()}:${m.lineNumber()})")
                return true
            }
        }
        web.addJavascriptInterface(Bridge(), "Native")
        launchCallId = intent?.getStringExtra("callId")
        web.loadUrl("file:///android_asset/www/index.html")
        Jobs.schedule(this)
        RecorderService.sync(this)
        askBackgroundAccess()
        ListenService.sync(this)  // a shift that was on goes on listening when the app is opened
        AssistService.sync(this)  // hands-free Iyampal too
        PlaceService.sync(this)  // location sharing resumes when the app is opened (Android does not allow starting it at boot)
    }

    /** Once, when automatic notes are on: (1) phone-state permission, so Android tells the app when a call ends even if the app is closed; (2) no battery saving for the app, so the watcher is not stopped. */
    private fun askBackgroundAccess() {
        if (!Prefs.watching(this) || Prefs.token(this).isEmpty()) return
        val sp = getSharedPreferences("bgAccess", MODE_PRIVATE)
        try {
            if (!Uploader.has(this, Manifest.permission.READ_PHONE_STATE) && !sp.getBoolean("askedPhone", false)) {
                sp.edit().putBoolean("askedPhone", true).apply()
                requestPermissions(arrayOf(Manifest.permission.READ_PHONE_STATE), 96)
                return
            }
            val pm = getSystemService(POWER_SERVICE) as android.os.PowerManager
            if (!pm.isIgnoringBatteryOptimizations(packageName) && !sp.getBoolean("askedBattery", false)) {
                sp.edit().putBoolean("askedBattery", true).apply()
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
            }
        } catch (e: Exception) { /* the person can allow it in Settings */ }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra("update", false)) web.evaluateJavascript("window.__showUpdate && window.__showUpdate()", null)  // tapped the "new version" notification
        intent.getStringExtra("callId")?.let { id -> web.evaluateJavascript("window.__openCall && window.__openCall(${JSONObject.quote(id)})", null) }
        intent.getStringExtra("open")?.let { what -> web.evaluateJavascript("window.__openPro && window.__openPro(${JSONObject.quote(what)})", null) }
    }

    override fun onResume() {
        super.onResume()
        watchSteps(true)
        Thread { try { Uploader.scanAndSend(this); FolderWatcher.pollOnce(this) } catch (e: Exception) { /* next time */ } }.start()
        web.evaluateJavascript("window.__resume && window.__resume()", null)
    }

    override fun onPause() {
        watchSteps(false)
        super.onPause()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        web.evaluateJavascript("window.__back ? window.__back() : false") { r -> if (r != "true") finish() }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        waiting.remove(requestCode)?.invoke(data, resultCode)
    }

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        watchSteps(true)
        permCallback?.invoke()
        permCallback = null
    }

    private fun reply(id: String, ok: Boolean, json: String) {
        runOnUiThread { web.evaluateJavascript("window.__cb(${JSONObject.quote(id)}, $ok, ${JSONObject.quote(json)})", null) }
    }

    private fun shiftState(): JSONObject = JSONObject().put("on", Prefs.shift(this)).put("last", Prefs.shiftLast(this)).put("lastAt", Prefs.shiftLastAt(this))
        .put("mic", Uploader.has(this, Manifest.permission.RECORD_AUDIO)).put("bluetooth", Printer.allowed(this))
        .put("printer", Prefs.printerName(this)).put("printerSet", Prefs.printerAddress(this).isNotEmpty())

    private fun recapState(): JSONObject = JSONObject().put("on", Prefs.recapOnCall(this)).put("phone", Uploader.has(this, Manifest.permission.READ_PHONE_STATE))
        .put("callLog", Uploader.has(this, Manifest.permission.READ_CALL_LOG)).put("overlay", Settings.canDrawOverlays(this))

    private fun currentSteps(): Int = Sense.savedSteps(this)

    // live step count while the app is open (the sharing service does the same in the background)
    private val stepListener = object : android.hardware.SensorEventListener {
        override fun onSensorChanged(e: android.hardware.SensorEvent) { Sense.stepsFrom(this@MainActivity, e.values[0].toLong()) }
        override fun onAccuracyChanged(s: android.hardware.Sensor?, a: Int) {}
    }

    private fun watchSteps(on: Boolean) {
        val sm = getSystemService(Context.SENSOR_SERVICE) as android.hardware.SensorManager
        sm.unregisterListener(stepListener)
        if (on && (Build.VERSION.SDK_INT < 29 || Uploader.has(this, Manifest.permission.ACTIVITY_RECOGNITION)))
            sm.getDefaultSensor(android.hardware.Sensor.TYPE_STEP_COUNTER)?.let { sm.registerListener(stepListener, it, android.hardware.SensorManager.SENSOR_DELAY_UI, 0) }
    }

    private fun permState(): JSONObject {
        val o = JSONObject()
        o.put("audio", Uploader.has(this, Uploader.audioPermission()))
        o.put("callLog", Uploader.has(this, Manifest.permission.READ_CALL_LOG))
        o.put("contacts", Uploader.has(this, Manifest.permission.READ_CONTACTS))
        o.put("notifications", Build.VERSION.SDK_INT < 33 || Uploader.has(this, Manifest.permission.POST_NOTIFICATIONS))
        return o
    }

    /** What the web pages can ask the phone to do. Every call answers through [reply]. */
    inner class Bridge {
        @JavascriptInterface
        fun call(id: String, method: String, args: String) {
            Thread {
                try {
                    val a = if (args.isEmpty()) JSONObject() else JSONObject(args)
                    reply(id, true, handle(id, method, a))
                } catch (e: Exception) {
                    reply(id, false, e.message ?: e.javaClass.simpleName)
                }
            }.start()
        }
    }

    private fun handle(id: String, method: String, a: JSONObject): String {
        when (method) {
            "config" -> return JSONObject()
                .put("server", Prefs.server(this)).put("token", Prefs.token(this)).put("user", Prefs.user(this))
                .put("brand", Build.MANUFACTURER).put("model", Build.MODEL).put("sdk", Build.VERSION.SDK_INT)
                .put("folder", Files.folderName(this)).put("recFolder", FolderWatcher.folderName(this)).put("waFolder", FolderWatcher.waName(this)).put("recWatch", Prefs.recWatch(this)).put("watching", Prefs.watching(this)).put("autoSave", Prefs.autoSave(this))
                .put("perms", permState()).put("launchCallId", launchCallId ?: JSONObject.NULL).also { launchCallId = null }.toString()
            "setServer" -> { Prefs.setServer(this, a.getString("url")); return "{}" }
            "setSession" -> { Prefs.setSession(this, a.getString("token"), a.getString("user")); return "{}" }
            "signOut" -> { Prefs.signOut(this); Prefs.setWatching(this, false); Jobs.schedule(this); return "{}" }
            "http" -> {
                val r = Api.request(this, a.getString("method"), a.getString("path"), if (a.has("body")) a.getString("body") else null)
                return JSONObject().put("status", r.status).put("body", r.body).toString()
            }
            "perms" -> return permState().toString()
            "peopleState" -> return JSONObject().put("perms", Sense.perms(this)).put("sharing", Prefs.sharing(this)).put("steps", currentSteps())
                .put("screen", maxOf(Sense.screenMinutes(this), 0)).toString()
            "peoplePerms" -> {
                val list = ArrayList<String>()
                list.add(Manifest.permission.ACCESS_FINE_LOCATION); list.add(Manifest.permission.ACCESS_COARSE_LOCATION)
                if (Build.VERSION.SDK_INT >= 29) list.add(Manifest.permission.ACTIVITY_RECOGNITION)
                val todo = list.filter { !Uploader.has(this, it) }
                if (todo.isNotEmpty()) {
                    val latch = java.util.concurrent.CountDownLatch(1)
                    permCallback = { latch.countDown() }
                    runOnUiThread { requestPermissions(todo.toTypedArray(), 92) }
                    latch.await(120, java.util.concurrent.TimeUnit.SECONDS)
                }
                return JSONObject().put("perms", Sense.perms(this)).toString()
            }
            "openUsageAccess" -> { runOnUiThread { startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }; return "{}" }
            "setSharing" -> {
                Prefs.setSharing(this, a.getBoolean("on"))
                runOnUiThread { PlaceService.sync(this) }
                return JSONObject().put("sharing", Prefs.sharing(this)).put("perms", Sense.perms(this)).toString()
            }
            "pickMedia" -> {
                val result = startForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*").putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("image/*", "video/*")))
                val uri = result?.data ?: return JSONObject().put("sent", false).toString()
                var name = "file"
                contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) name = it.getString(0) ?: name }
                val mime = contentResolver.getType(uri) ?: "application/octet-stream"
                val reply = contentResolver.openInputStream(uri)?.use { Api.upload(this, "/api/app/circle/${a.getString("linkId")}/media", mapOf("caption" to a.optString("caption")), it, name, mime, "file") }
                    ?: throw IllegalStateException("Could not read that file.")
                if (reply.status != 201) throw IllegalStateException(try { JSONObject(reply.body).optString("detail") } catch (e: Exception) { "" }.ifEmpty { "Could not send it." })
                return JSONObject().put("sent", true).toString()
            }
            "mediaFile" -> {
                val bytes = Api.download(this, a.getString("path")) ?: throw IllegalStateException("Could not load it.")
                val f = java.io.File(cacheDir, "people-" + a.getString("path").substringAfterLast('/') + (if (a.optString("kind") == "video") ".mp4" else ".jpg"))
                f.writeBytes(bytes)
                return JSONObject().put("uri", Uri.fromFile(f).toString()).toString()
            }
            "ring" -> {
                runOnUiThread {
                    ringer?.stop(); ringer = null
                    val vib = getSystemService(Context.VIBRATOR_SERVICE) as android.os.Vibrator
                    vib.cancel()
                    if (a.getBoolean("on")) {
                        try { ringer = android.media.RingtoneManager.getRingtone(this, android.media.RingtoneManager.getDefaultUri(android.media.RingtoneManager.TYPE_RINGTONE)).also { it.play() } } catch (e: Exception) { }
                        vib.vibrate(longArrayOf(0, 700, 500), 0)
                    }
                }
                return "{}"
            }
            "shiftState" -> return shiftState().toString()
            "restPerms" -> {
                val list = ArrayList<String>()
                list.add(Manifest.permission.RECORD_AUDIO)
                if (Build.VERSION.SDK_INT >= 33) list.add(Manifest.permission.POST_NOTIFICATIONS)
                if (Build.VERSION.SDK_INT >= 31) list.add(Manifest.permission.BLUETOOTH_CONNECT)
                val todo = list.filter { !Uploader.has(this, it) }
                if (todo.isNotEmpty()) {
                    val latch = java.util.concurrent.CountDownLatch(1)
                    permCallback = { latch.countDown() }
                    runOnUiThread { requestPermissions(todo.toTypedArray(), 94) }
                    latch.await(120, java.util.concurrent.TimeUnit.SECONDS)
                }
                return shiftState().toString()
            }
            "shiftStart" -> {
                if (!Uploader.has(this, Manifest.permission.RECORD_AUDIO)) throw IllegalStateException("Allow the microphone for Iyampal first.")
                Prefs.setAssist(this, false)  // the microphone is used by one thing at a time
                runOnUiThread { AssistService.sync(this) }
                Prefs.setShift(this, true)
                Prefs.setShiftLast(this, "Listening. Say a table number, then the order.")
                runOnUiThread { ListenService.sync(this) }
                return shiftState().toString()
            }
            "assistState" -> return JSONObject().put("on", Prefs.assist(this)).put("last", Prefs.assistLast(this)).put("mic", Uploader.has(this, Manifest.permission.RECORD_AUDIO)).put("shift", Prefs.shift(this)).put("tamil", Prefs.assistTamil(this)).put("wake", WakeDetector.status).toString()
            "ttsSetup" -> {
                runOnUiThread {
                    try { startActivity(Intent("android.speech.tts.engine.INSTALL_TTS_DATA").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
                    catch (e: Exception) { try { startActivity(Intent("com.android.settings.TTS_SETTINGS").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (e2: Exception) { startActivity(Intent(Settings.ACTION_SETTINGS)) } }
                }
                return "{}"
            }
            "assistStart" -> {
                if (!Uploader.has(this, Manifest.permission.RECORD_AUDIO)) throw IllegalStateException("Allow the microphone for Iyampal first.")
                if (Prefs.shift(this)) throw IllegalStateException("Waiter mode is using the microphone. End the shift first.")
                Prefs.setAssist(this, true)
                Prefs.setAssistLast(this, "Listening. Say “Hi Iyampal”.")
                runOnUiThread { AssistService.sync(this) }
                return JSONObject().put("on", true).toString()
            }
            "assistStop" -> {
                Prefs.setAssist(this, false)
                runOnUiThread { AssistService.sync(this) }
                return JSONObject().put("on", false).toString()
            }
            "shiftStop" -> {
                Prefs.setShift(this, false)
                runOnUiThread { ListenService.sync(this) }
                return shiftState().toString()
            }
            "printers" -> return JSONObject().put("allowed", Printer.allowed(this)).put("devices", Printer.paired(this)).put("chosen", Prefs.printerName(this)).toString()
            "setPrinter" -> { Prefs.setPrinter(this, a.optString("name"), a.optString("address")); return shiftState().toString() }
            "printBill" -> { Printer.print(this, a.getJSONArray("lines")); return "{}" }
            "openBluetooth" -> { runOnUiThread { startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }; return "{}" }
            "pickMenu" -> {
                val result = startForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/vnd.ms-excel", "application/octet-stream")))
                val uri = result?.data ?: return JSONObject().put("count", -1).toString()
                val reply = contentResolver.openInputStream(uri)?.use { Api.upload(this, "/api/app/restaurant/menu", emptyMap(), it, "menu.xlsx", "application/octet-stream", "file") }
                    ?: throw IllegalStateException("Could not read that file.")
                if (reply.status != 201) throw IllegalStateException(try { JSONObject(reply.body).optString("detail") } catch (e: Exception) { "" }.ifEmpty { "The menu could not be read." })
                return reply.body
            }
            "recapState" -> return recapState().toString()
            "recapPerms" -> {
                val todo = listOf(Manifest.permission.READ_PHONE_STATE, Manifest.permission.READ_CALL_LOG).filter { !Uploader.has(this, it) }
                if (todo.isNotEmpty()) {
                    val latch = java.util.concurrent.CountDownLatch(1)
                    permCallback = { latch.countDown() }
                    runOnUiThread { requestPermissions(todo.toTypedArray(), 95) }
                    latch.await(120, java.util.concurrent.TimeUnit.SECONDS)
                }
                return recapState().toString()
            }
            "recapOverlay" -> { runOnUiThread { startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))) }; return "{}" }
            "setRecap" -> { Prefs.setRecapOnCall(this, a.getBoolean("on")); return recapState().toString() }
            "remind" -> {
                Reminders.schedule(this, a.getString("id"), a.optString("title"), a.optString("text"), a.getLong("at"), a.optString("callId"), a.optString("open"))
                return "{}"
            }
            "unremind" -> { Reminders.cancel(this, a.getString("id")); return "{}" }
            "addToCalendar" -> {
                val i = Intent(Intent.ACTION_INSERT).setData(android.provider.CalendarContract.Events.CONTENT_URI)
                    .putExtra(android.provider.CalendarContract.Events.TITLE, a.optString("title", "Meeting")).putExtra(android.provider.CalendarContract.Events.DESCRIPTION, a.optString("desc"))
                    .putExtra(android.provider.CalendarContract.Events.EVENT_LOCATION, a.optString("place"))
                    .putExtra(android.provider.CalendarContract.EXTRA_EVENT_BEGIN_TIME, a.getLong("start")).putExtra(android.provider.CalendarContract.EXTRA_EVENT_END_TIME, a.getLong("end"))
                runOnUiThread { try { startActivity(i) } catch (e: ActivityNotFoundException) { } }
                return "{}"
            }
            "pickLogo" -> {
                val result = startForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*"))
                val uri = result?.data ?: return JSONObject().put("done", false).toString()
                val reply = contentResolver.openInputStream(uri)?.use { Api.upload(this, "/api/app/pro/workspace/logo", emptyMap(), it, "logo.png", contentResolver.getType(uri) ?: "image/png", "file") }
                    ?: throw IllegalStateException("Could not read that picture.")
                if (reply.status != 201) throw IllegalStateException(try { JSONObject(reply.body).optString("detail") } catch (e: Exception) { "" }.ifEmpty { "The logo could not be saved." })
                return JSONObject().put("done", true).toString()
            }
            "saveUrl" -> {  // any file from the server for the signed-in person (the CRM exports): saved in the Iyampal folder and opened
                val bytes = Api.download(this, a.getString("path")) ?: throw IllegalStateException("The file is not ready yet.")
                val mime = a.optString("mime", "application/octet-stream")
                val saved = Files.save(this, Files.readable(a.getString("name")), mime, bytes, replace = true) ?: throw IllegalStateException("Could not save the file.")
                return JSONObject().put("uri", saved.uri.toString()).put("where", saved.where).put("mime", mime).toString()
            }
            "startCall" -> {
                runOnUiThread { startActivity(Intent(this, CallActivity::class.java).putExtra("url", a.getString("url")).putExtra("mode", a.optString("mode"))) }
                return "{}"
            }
            "requestPerms" -> {
                val list = ArrayList<String>()
                list.add(Uploader.audioPermission()); list.add(Manifest.permission.READ_CALL_LOG)
                if (Build.VERSION.SDK_INT >= 33) list.add(Manifest.permission.POST_NOTIFICATIONS)
                val todo = list.filter { !Uploader.has(this, it) }
                if (todo.isNotEmpty()) {
                    val latch = java.util.concurrent.CountDownLatch(1)
                    permCallback = { latch.countDown() }
                    runOnUiThread { requestPermissions(todo.toTypedArray(), 91) }
                    latch.await(120, java.util.concurrent.TimeUnit.SECONDS)
                }
                return permState().toString()
            }
            "openAutoStart" -> {
                val tries = listOf(
                    "com.coloros.safecenter" to "com.coloros.safecenter.startupapp.StartupAppListActivity",
                    "com.oppo.safe" to "com.oppo.safe.permission.startup.StartupAppListActivity",
                    "com.coloros.safecenter" to "com.coloros.safecenter.permission.startup.StartupAppListActivity",
                    "com.miui.securitycenter" to "com.miui.permcenter.autostart.AutoStartManagementActivity",
                    "com.vivo.permissionmanager" to "com.vivo.permissionmanager.activity.BgStartUpManagerActivity",
                    "com.iqoo.secure" to "com.iqoo.secure.ui.phoneoptimize.AddWhiteListActivity",
                    "com.huawei.systemmanager" to "com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity",
                    "com.samsung.android.lool" to "com.samsung.android.sm.ui.battery.BatteryActivity",
                    "com.oneplus.security" to "com.oneplus.security.chainlaunch.view.ChainLaunchAppListActivity",
                )
                runOnUiThread {
                    var opened = false
                    for ((pkg, cls) in tries) {
                        try { startActivity(Intent().setClassName(pkg, cls)); opened = true; break } catch (e: Exception) { /* not this phone */ }
                    }
                    if (!opened) startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
                }
                return "{}"
            }
            "openRecorderSettings" -> return openRecorderSettings().toString()
            "setWatching" -> {
                val on = a.getBoolean("on")
                if (on && Prefs.lastSeen(this) == 0L) Prefs.setLastSeen(this, System.currentTimeMillis() / 1000)  // only recordings from now on
                Prefs.setWatching(this, on); Jobs.schedule(this); return "{}"
            }
            "setAutoSave" -> { Prefs.setAutoSave(this, a.getBoolean("on")); return "{}" }
            "syncNow" -> {
// answer at once and do the work in the background (it can wait for the server); new calls and voice messages show up in the Calls tab
                Thread { try { Uploader.run(this, true); FolderWatcher.pollOnce(this) } catch (e: Exception) { /* the next look tries again */ } }.start()
                return JSONObject().put("message", "Checking now. New calls and WhatsApp voice messages appear in the Calls tab in a few seconds.").toString()
            }
            "pickFolder" -> {
                val result = startForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).addFlags(
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION or
                        Intent.FLAG_GRANT_PREFIX_URI_PERMISSION))
                val uri = result?.data ?: return JSONObject().put("folder", Files.folderName(this)).toString()
                contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                Prefs.setFolder(this, uri.toString())
                return JSONObject().put("folder", Files.folderName(this)).toString()
            }
            "clearFolder" -> { Prefs.setFolder(this, ""); return "{}" }
            "pickRecordings" -> {  // several recordings at once: the page shows "Uploading 1 of 3" and then sends them one by one
                val uris = startForUris(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("audio/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true))
                val files = JSONArray()
                for (u in uris) {
                    var nm = "recording.m4a"
                    contentResolver.query(u, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) nm = it.getString(0) ?: nm }
                    try { contentResolver.takePersistableUriPermission(u, Intent.FLAG_GRANT_READ_URI_PERMISSION) } catch (e: Exception) { /* a temporary permission is enough for now */ }
                    files.put(JSONObject().put("uri", u.toString()).put("name", nm))
                }
                return JSONObject().put("files", files).toString()
            }
            "uploadPicked" -> {
                val callId = Uploader.uploadPicked(this, Uri.parse(a.getString("uri")), a.getString("name"), a.optString("phone"), a.optString("contact"))
                return JSONObject().put("id", callId ?: JSONObject.NULL).toString()
            }
            "pickRecording" -> {
                val result = startForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("audio/*"))
                val uri = result?.data ?: return JSONObject().put("id", JSONObject.NULL).toString()
                var name = "recording.m4a"
                contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) name = it.getString(0) ?: name }
                val callId = Uploader.uploadPicked(this, uri, name, a.optString("phone"), a.optString("contact"))
                return JSONObject().put("id", callId ?: JSONObject.NULL).toString()
            }
            "saveFile" -> {
                val kind = a.getString("kind")
                val ext = mapOf("quote" to "docx", "invoice" to "docx", "proposal" to "pptx")[kind] ?: kind
                val bytes = Api.download(this, "/api/app/calls/${a.getString("callId")}/file/$kind") ?: throw IllegalStateException("The file is not ready yet.")
                val mime = mapOf(
                    "xlsx" to "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "docx" to "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "pptx" to "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )[ext] ?: "application/octet-stream"
                val saved = (if (kind == "xlsx") Files.save(this, Files.readable(Files.LOG_NAME + " - " + a.optString("who").ifEmpty { "Unknown contact" }) + ".xlsx", mime, bytes, replace = true)
                    else Files.save(this, Files.readable(a.getString("name")) + (if (ext != kind) " - $kind" else "") + "." + ext, mime, bytes)) ?: throw IllegalStateException("Could not save the file.")
                return JSONObject().put("uri", saved.uri.toString()).put("where", saved.where).put("mime", mime).toString()
            }
            "openFile" -> { viewOrShare(a.getString("uri"), a.getString("mime"), false); return "{}" }
            "shareFile" -> { viewOrShare(a.getString("uri"), a.getString("mime"), true); return "{}" }
            "whatsapp" -> { openWhatsApp(a.getString("link")); return "{}" }
            "pickRecFolder" -> {
                val i = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION or Intent.FLAG_GRANT_PREFIX_URI_PERMISSION)
                val hint = Uploader.guessRecFolder(this) ?: when {
                    Build.MANUFACTURER.lowercase().contains("samsung") -> "primary:Call"
                    Regex("xiaomi|redmi|poco").containsMatchIn(Build.MANUFACTURER.lowercase()) -> "primary:MIUI/sound_recorder/call_rec"
                    Regex("oppo|realme|oneplus").containsMatchIn(Build.MANUFACTURER.lowercase()) -> "primary:Music/Recordings/Call Recordings"
                    Regex("vivo|iqoo").containsMatchIn(Build.MANUFACTURER.lowercase()) -> "primary:Record/Call"
                    else -> "primary:Recordings"
                }
                try { i.putExtra(android.provider.DocumentsContract.EXTRA_INITIAL_URI, android.provider.DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", hint)) } catch (e: Exception) { }
                val result = startForResult(i)
                val uri = result?.data ?: return JSONObject().put("folder", FolderWatcher.folderName(this)).toString()
                contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                Prefs.setRecFolder(this, uri.toString())
                RecorderService.sync(this)
                return JSONObject().put("folder", FolderWatcher.folderName(this)).toString()
            }
            "pickWaFolder" -> {
                val i = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                try { i.putExtra(android.provider.DocumentsContract.EXTRA_INITIAL_URI, android.provider.DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", "primary:Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Voice Notes")) } catch (e: Exception) { }
                val result = startForResult(i)
                val uri = result?.data ?: return JSONObject().put("folder", FolderWatcher.waName(this)).toString()
                contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                Prefs.setWaFolder(this, uri.toString())
                RecorderService.sync(this)
                return JSONObject().put("folder", FolderWatcher.waName(this)).toString()
            }
            "openAllFiles" -> {
                runOnUiThread {
                    try {
                        if (Build.VERSION.SDK_INT >= 30) startActivity(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName")))
                        else requestPermissions(arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE), 93)
                    } catch (e: Exception) { startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION)) }
                }
                return "{}"
            }
            "waAuto" -> return JSONObject().put("on", FolderWatcher.waAutoAllowed(this)).toString()
            "waNames" -> return JSONObject().put("on", WaNames.allowed(this)).put("chat", WaNames.chatAllowed(this)).toString()
            "openAccessibility" -> {
                runOnUiThread { try { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) } catch (e: Exception) { } }
                return "{}"
            }
            "openNotifAccess" -> {
                runOnUiThread { try { startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) } catch (e: Exception) { } }
                return "{}"
            }
            "clearWaFolder" -> { Prefs.setWaFolder(this, ""); return "{}" }
            "clearRecFolder" -> { Prefs.setRecFolder(this, ""); RecorderService.sync(this); return "{}" }
            "setRecWatch" -> { Prefs.setRecWatch(this, a.getBoolean("on")); RecorderService.sync(this); return "{}" }
            "openFolder" -> {
                val tree = Prefs.folder(this)
                runOnUiThread {
                    try {
                        if (tree.isEmpty()) throw IllegalStateException()
                        val t = Uri.parse(tree)
                        startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(android.provider.DocumentsContract.buildDocumentUriUsingTree(t, android.provider.DocumentsContract.getTreeDocumentId(t)), "vnd.android.document/directory").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    } catch (e: Exception) {
                        try { startActivity(Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (e2: Exception) { }
                    }
                }
                return "{}"
            }
            "diagnose" -> return Uploader.diagnose(this).put("wa", FolderWatcher.waDiagnose(this)).toString()
            "setAllAudio" -> { Prefs.setAllAudio(this, a.getBoolean("on")); return "{}" }
            "checkUpdate" -> return Updater.check(this).toString()
            "updateCached" -> return Updater.cached(this).toString()
            "installUpdate" -> {
                val r = Updater.downloadAndInstall(this, a.getString("url")) { p -> runOnUiThread { web.evaluateJavascript("window.__updateProgress && window.__updateProgress($p)", null) } }
                return JSONObject().put("result", r).toString()
            }
            "openUrl" -> {
                val u = a.getString("url")
                if (u.startsWith("http://") || u.startsWith("https://")) runOnUiThread { try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(u))) } catch (e: ActivityNotFoundException) { } }
                return "{}"
            }
            "copy" -> {
                runOnUiThread { (getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("Iyampal", a.getString("text"))) }
                return "{}"
            }
        }
        throw IllegalArgumentException("Unknown request: $method")
    }

    private class Result(val data: Uri?)

    /** Starts a system screen (folder picker, file picker) and waits for what the person chose. */
    private fun startForResult(intent: Intent): Result? {
        val latch = java.util.concurrent.CountDownLatch(1)
        var out: Result? = null
        val code = 1000 + waiting.size
        waiting[code] = { data, resultCode -> out = if (resultCode == RESULT_OK) Result(data?.data) else null; latch.countDown() }
        runOnUiThread { startActivityForResult(intent, code) }
        latch.await(300, java.util.concurrent.TimeUnit.SECONDS)
        return out
    }

    private fun startForUris(intent: Intent): List<Uri> {
        val latch = java.util.concurrent.CountDownLatch(1)
        var out: List<Uri> = emptyList()
        val code = 1000 + waiting.size
        waiting[code] = { data, resultCode ->
            if (resultCode == RESULT_OK && data != null) {
                val clip = data.clipData
                out = if (clip != null) (0 until clip.itemCount).map { clip.getItemAt(it).uri } else listOfNotNull(data.data)
            }
            latch.countDown()
        }
        runOnUiThread { startActivityForResult(intent, code) }
        latch.await(300, java.util.concurrent.TimeUnit.SECONDS)
        return out
    }

    private fun viewOrShare(uri: String, mime: String, share: Boolean) {
        runOnUiThread {
            val u = Uri.parse(uri)
            val i = if (share) Intent.createChooser(Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, u).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "Share")
            else Intent(Intent.ACTION_VIEW).setDataAndType(u, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            try { startActivity(i) } catch (e: ActivityNotFoundException) { /* no app can open it: the file is still saved */ }
        }
    }

    /** Opens WhatsApp with the person's chat and the message ready. WhatsApp cannot be sent for you: you tap Send. */
    private fun openWhatsApp(link: String) {
        runOnUiThread {
            val uri = Uri.parse(link)
            for (pkg in listOf("com.whatsapp", "com.whatsapp.w4b", null)) {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, uri).apply { if (pkg != null) setPackage(pkg) })
                    return@runOnUiThread
                } catch (e: ActivityNotFoundException) { /* try the next one */ }
            }
        }
    }

    /** Opens the phone app's call settings (where "record calls automatically" lives) or at least the phone app itself. */
    private fun openRecorderSettings(): JSONObject {
        val result = JSONObject().put("opened", false)
        runOnUiThread {
            try {
                startActivity(Intent(TelecomManager.ACTION_SHOW_CALL_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                result.put("opened", true)
            } catch (e: Exception) {
                try {
                    val tm = getSystemService(Context.TELECOM_SERVICE) as TelecomManager
                    val pkg = tm.defaultDialerPackage
                    val launch = pkg?.let { packageManager.getLaunchIntentForPackage(it) }
                    if (launch != null) { startActivity(launch); result.put("opened", true) }
                } catch (e2: Exception) { /* the person follows the steps on screen */ }
            }
        }
        Thread.sleep(300)
        return result
    }
}
