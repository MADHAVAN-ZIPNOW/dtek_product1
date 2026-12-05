package com.zipnow.jarvis

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.Locale
import java.util.concurrent.LinkedBlockingQueue

/**
 * Hands-free Talkwise. The phone listens, even when it is locked in a pocket. A piece of speech is sent to the server; the server answers only after "Hi Talkwise"
 * (or inside a running conversation) and the answer is spoken aloud. While Talkwise speaks, the microphone is ignored so it never hears itself.
 * Nothing is saved on the phone; speech that is not for Talkwise is dropped on the server.
 */
class AssistService : Service(), TextToSpeech.OnInitListener {
    @Volatile private var running = false
    @Volatile private var speaking = false
    @Volatile private var mutedUntil = 0L
    @Volatile private var awakeUntil = 0L
    private var lock: PowerManager.WakeLock? = null
    private var tts: TextToSpeech? = null
    @Volatile private var ttsReady = false
    @Volatile private var tamilOk = false
    private val timers = java.util.concurrent.Executors.newSingleThreadScheduledExecutor()
    private val startedAt = System.currentTimeMillis()
    private var lastBatteryCheck = 0L
    private var tone: android.media.ToneGenerator? = null
    private class Piece(val data: ByteArray, val forced: Boolean)
    private val queue = LinkedBlockingQueue<Piece>(4)

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Hands-free Talkwise", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 3, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.ic_btn_speak_now).setContentTitle("Talkwise is listening")
            .setContentText("Say “Hi Talkwise”. Open Talkwise to turn hands-free off.").setContentIntent(open).setOngoing(true).build()
        try {
            if (Build.VERSION.SDK_INT >= 30) startForeground(1802, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) else startForeground(1802, n)
        } catch (e: Exception) {
            Prefs.setAssist(this, false)
            Prefs.setAssistLast(this, "Could not start: " + (e.message ?: "not allowed"))
            stopSelf(); return START_NOT_STICKY
        }
        if (!running) {
            running = true
            tts = TextToSpeech(applicationContext, this)
            lock = (getSystemService(Context.POWER_SERVICE) as PowerManager).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "dtek:assist").also { it.acquire(12 * 3600 * 1000L) }
            Thread { WakeDetector.prepare(applicationContext) }.start()  // the on-device "Hi Talkwise" model (downloaded once); until it is ready the server checks the words
            Thread { sender() }.start()
            Thread { listen() }.start()
        }
        return START_STICKY
    }

    override fun onInit(status: Int) {
        ttsReady = status == TextToSpeech.SUCCESS
        if (ttsReady) tamilOk = (tts?.isLanguageAvailable(Locale("ta", "IN")) ?: TextToSpeech.LANG_NOT_SUPPORTED) >= TextToSpeech.LANG_AVAILABLE
        Prefs.setAssistTamil(this, tamilOk)
    }

    private fun hasTamil(s: String) = s.any { it in '஀'..'௿' }

    /** Says the answer aloud in the language it is written in (Tamil needs the Tamil voice installed on the phone). */
    private fun speak(text: String) {
        val t = tts
        if (t == null || !ttsReady) return
        val tamil = hasTamil(text)
        val want = if (tamil) Locale("ta", "IN") else Locale("en", "IN")
        var res = t.setLanguage(want)
        if (res < TextToSpeech.LANG_AVAILABLE) {
            if (tamil) { Prefs.setAssistLast(this, "Install the Tamil voice: Settings > Text-to-speech output."); return }
            res = t.setLanguage(Locale.US)
        }
        t.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) { speaking = true }
            override fun onDone(id: String?) { speaking = false; mutedUntil = System.currentTimeMillis() + 900 }
            override fun onError(id: String?) { speaking = false; mutedUntil = System.currentTimeMillis() + 900 }
        })
        speaking = true
        t.speak(text, TextToSpeech.QUEUE_FLUSH, null, "dtek-reply")
    }

    private fun listen() {
        val rate = 16000
        val frame = rate / 50
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED || min <= 0) { fail("The microphone is not allowed."); return }
        val rec = try { AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, frame * 2 * 8)) } catch (e: Exception) { fail("The microphone could not start."); return }
        if (rec.state != AudioRecord.STATE_INITIALIZED) { rec.release(); fail("The microphone is busy (is a call or a shift going on?)."); return }
        try { if (android.media.audiofx.AutomaticGainControl.isAvailable()) android.media.audiofx.AutomaticGainControl.create(rec.audioSessionId)?.enabled = true } catch (e: Exception) { }
        try { if (android.media.audiofx.NoiseSuppressor.isAvailable()) android.media.audiofx.NoiseSuppressor.create(rec.audioSessionId)?.enabled = true } catch (e: Exception) { }
        rec.startRecording()
        val buf = ShortArray(frame)
        val pre = ArrayDeque<ShortArray>()
        var piece = ByteArrayOutputStream()
        var inSpeech = false
        var loud = 0; var quiet = 0; var voiced = 0
        var floor = 300.0
        try {
            while (running && Prefs.assist(this)) {
                val read = rec.read(buf, 0, frame)
                if (read <= 0) { Thread.sleep(20); continue }
                if (System.currentTimeMillis() - lastBatteryCheck > 30_000) { lastBatteryCheck = System.currentTimeMillis(); if (!keepGoing()) break }
                if (speaking || System.currentTimeMillis() < mutedUntil) { inSpeech = false; loud = 0; pre.clear(); continue }  // DTEK is talking: do not listen to itself
                var sum = 0.0
                for (i in 0 until read) sum += buf[i].toDouble() * buf[i]
                val rms = Math.sqrt(sum / read)
                if (!inSpeech) floor = floor * 0.98 + rms * 0.02
                val threshold = maxOf(260.0, floor * 2.6)
                val isLoud = rms > (if (inSpeech) threshold * 0.7 else threshold)
                val copy = buf.copyOf(read)
                if (!inSpeech) {
                    pre.addLast(copy); if (pre.size > 15) pre.removeFirst()
                    loud = if (isLoud) loud + 1 else 0
                    if (loud >= 3) { inSpeech = true; quiet = 0; voiced = 0; piece = ByteArrayOutputStream(); pre.forEach { write(piece, it) }; pre.clear() }
                } else {
                    write(piece, copy)
                    if (isLoud) { quiet = 0; voiced++ } else quiet++
                    val seconds = piece.size() / 32000.0
                    if (quiet >= 45 || seconds >= 25) {
                        val awake = System.currentTimeMillis() < awakeUntil
                        // "Hi Talkwise" is short: when no conversation is running, long talk is not even sent (saves the free speech quota and the battery)
                        if (voiced >= 10 && (awake || seconds <= 9.0)) {
                            val pcm = lift(piece.toByteArray())
                            if (awake) offer(Piece(wav(pcm, rate), true))
                            else if (WakeDetector.heard(pcm)) {  // sounds like "Hi Talkwise": only now does anything leave the phone
                                try { (tone ?: android.media.ToneGenerator(android.media.AudioManager.STREAM_MUSIC, 55).also { tone = it }).startTone(android.media.ToneGenerator.TONE_PROP_ACK, 120) } catch (e: Exception) { }
                                offer(Piece(wav(pcm, rate), WakeDetector.ready()))
                            }
                        }
                        inSpeech = false; loud = 0
                    }
                }
            }
        } catch (e: Exception) { }
        try { rec.stop() } catch (e: Exception) { }
        rec.release()
        running = false
        stopSelf()
    }

    private fun sender() {
        while (running) {
            val piece = try { queue.poll(1, java.util.concurrent.TimeUnit.SECONDS) } catch (e: InterruptedException) { break } ?: continue
            // an answer can take a while (it may search the web): after a few seconds of silence Talkwise says so, instead of leaving the person waiting
            val filler = if (piece.forced) timers.schedule({ if (!speaking) speak(if (tamilOk && Prefs.assistLast(applicationContext).any { it in '஀'..'௿' }) "ஒரு நிமிடம்." else "One moment.") }, 6, java.util.concurrent.TimeUnit.SECONDS) else null
            try {
                val r = Api.upload(applicationContext, "/api/app/assistant/listen?forced=" + (if (piece.forced) "1" else "0") + "&tamil=" + (if (tamilOk) "1" else "0"), emptyMap(), ByteArrayInputStream(piece.data), "voice.wav", "audio/wav")
                filler?.cancel(false)
                when {
                    r.status == 200 -> {
                        val o = JSONObject(r.body)
                        awakeUntil = if (o.optBoolean("awake")) System.currentTimeMillis() + 30_000 else 0L
                        val reply = o.optString("reply")
                        if (reply.isNotEmpty()) { Prefs.setAssistLast(applicationContext, "You: " + o.optString("heard") + "\nTalkwise: " + reply); speak(reply) }
                    }
                    r.status == 401 -> fail("Please sign in again.")
                    r.status == 0 || r.status in 502..504 -> Prefs.setAssistLast(applicationContext, "No connection to the server.")
                }
            } catch (e: Exception) { filler?.cancel(false) }
        }
    }

    /** Hands-free stops by itself when the battery is low (and not charging) or after 10 hours, so it can never drain the phone overnight. */
    private fun keepGoing(): Boolean {
        val b = registerReceiver(null, android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = b?.let { it.getIntExtra("level", 100) * 100 / maxOf(1, it.getIntExtra("scale", 100)) } ?: 100
        val charging = (b?.getIntExtra("status", 0) ?: 0).let { it == 2 || it == 5 }
        if (level < 15 && !charging) { Prefs.setAssist(this, false); Prefs.setAssistLast(this, "Hands-free stopped: the battery is low."); return false }
        if (System.currentTimeMillis() - startedAt > 10 * 3600_000L) { Prefs.setAssist(this, false); Prefs.setAssistLast(this, "Hands-free stopped after 10 hours. Turn it on again when you need it."); return false }
        return true
    }

    private fun lift(pcm: ByteArray): ByteArray {
        var peak = 1
        for (i in 0 until pcm.size - 1 step 2) { val v = Math.abs(((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xFF)).toShort().toInt()); if (v > peak) peak = v }
        val gain = Math.min(10.0, 24000.0 / peak)
        if (gain < 1.2) return pcm
        val out = ByteArray(pcm.size)
        for (i in 0 until pcm.size - 1 step 2) {
            val v = (((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xFF)).toShort() * gain).toInt().coerceIn(-32768, 32767)
            out[i] = (v and 0xFF).toByte(); out[i + 1] = ((v shr 8) and 0xFF).toByte()
        }
        return out
    }

    private fun write(out: ByteArrayOutputStream, s: ShortArray) { for (v in s) { out.write(v.toInt() and 0xFF); out.write((v.toInt() shr 8) and 0xFF) } }

    private fun wav(pcm: ByteArray, rate: Int): ByteArray {
        val h = ByteArrayOutputStream()
        fun i32(v: Int) { h.write(v and 0xFF); h.write((v shr 8) and 0xFF); h.write((v shr 16) and 0xFF); h.write((v shr 24) and 0xFF) }
        fun i16(v: Int) { h.write(v and 0xFF); h.write((v shr 8) and 0xFF) }
        h.write("RIFF".toByteArray()); i32(36 + pcm.size); h.write("WAVEfmt ".toByteArray()); i32(16); i16(1); i16(1); i32(rate); i32(rate * 2); i16(2); i16(16)
        h.write("data".toByteArray()); i32(pcm.size); h.write(pcm)
        return h.toByteArray()
    }

    private fun offer(p: Piece) { if (!queue.offer(p)) { queue.poll(); queue.offer(p) } }

    private fun fail(message: String) { Prefs.setAssist(this, false); Prefs.setAssistLast(this, message); running = false; stopSelf() }

    override fun onDestroy() {
        running = false
        try { tts?.stop(); tts?.shutdown() } catch (e: Exception) { }
        try { timers.shutdownNow(); tone?.release() } catch (e: Exception) { }
        try { lock?.takeIf { it.isHeld }?.release() } catch (e: Exception) { }
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "assist"
        /** Starts or stops the service to match the switch. Only call it while Talkwise is on screen (Android does not allow starting the microphone from the background). */
        fun sync(c: Context) {
            val want = Prefs.assist(c) && !Prefs.shift(c) && c.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
            try {
                if (want) c.startForegroundService(Intent(c, AssistService::class.java)) else c.stopService(Intent(c, AssistService::class.java))
            } catch (e: Exception) { Prefs.setAssistLast(c, "Could not start: " + (e.message ?: "")) }
        }
    }
}
