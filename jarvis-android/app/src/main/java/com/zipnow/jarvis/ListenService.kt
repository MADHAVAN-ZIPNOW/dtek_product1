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
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.concurrent.LinkedBlockingQueue

/**
 * Waiter mode. While a shift is on, the phone listens even when it is locked in a pocket: it cuts the sound into pieces of speech (silence between
 * them), sends each piece to the server, which turns it into orders per table. The audio is never saved on the phone or on the server.
 */
class ListenService : Service() {
    @Volatile private var running = false
    private var lock: PowerManager.WakeLock? = null
    private val queue = LinkedBlockingQueue<ByteArray>(8)

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Listening for orders", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 2, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.ic_btn_speak_now).setContentTitle("Talkwise is listening for orders")
            .setContentText("Waiter mode is on. Open Talkwise and tap Stop shift when you finish.").setContentIntent(open).setOngoing(true).build()
        try {
            if (Build.VERSION.SDK_INT >= 30) startForeground(1801, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) else startForeground(1801, n)
        } catch (e: Exception) {
            Prefs.setShift(this, false)
            Prefs.setShiftLast(this, "Could not start listening: " + (e.message ?: "not allowed"))
            stopSelf(); return START_NOT_STICKY
        }
        if (!running) {
            running = true
            lock = (getSystemService(Context.POWER_SERVICE) as PowerManager).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "dtek:listen").also { it.acquire(14 * 3600 * 1000L) }
            Thread { sender() }.start()
            Thread { listen() }.start()
        }
        return START_STICKY
    }

    /** Reads the microphone and cuts it into pieces of speech: a piece starts when it gets louder than the room and ends after under a second of quiet. */
    private fun listen() {
        val rate = 16000
        val frame = rate / 50  // 20 ms
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED || min <= 0) { fail("The microphone is not allowed."); return }
        val rec = try { AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, frame * 2 * 8)) } catch (e: Exception) { fail("The microphone could not start."); return }
        if (rec.state != AudioRecord.STATE_INITIALIZED) { rec.release(); fail("The microphone is busy (is a call going on?)."); return }
        // the phone's own help for far and noisy voices (each one is switched on only when this phone has it)
        try { if (android.media.audiofx.AutomaticGainControl.isAvailable()) android.media.audiofx.AutomaticGainControl.create(rec.audioSessionId)?.enabled = true } catch (e: Exception) { }
        try { if (android.media.audiofx.NoiseSuppressor.isAvailable()) android.media.audiofx.NoiseSuppressor.create(rec.audioSessionId)?.enabled = true } catch (e: Exception) { }
        rec.startRecording()
        val buf = ShortArray(frame)
        val pre = ArrayDeque<ShortArray>()  // the last 0.3 s, so the first word is not cut
        var piece = ByteArrayOutputStream()
        var inSpeech = false
        var loud = 0
        var quiet = 0
        var voiced = 0
        var floor = 300.0
        try {
            while (running && Prefs.shift(this)) {
                val read = rec.read(buf, 0, frame)
                if (read <= 0) { Thread.sleep(20); continue }
                var sum = 0.0
                for (i in 0 until read) sum += buf[i].toDouble() * buf[i]
                val rms = Math.sqrt(sum / read)
                if (!inSpeech) floor = floor * 0.98 + rms * 0.02  // learns how noisy the room is
                val threshold = maxOf(220.0, floor * 2.5)  // low enough for a voice from the next table
                val isLoud = rms > (if (inSpeech) threshold * 0.7 else threshold)  // once talking, a soft word at the end still counts
                val copy = buf.copyOf(read)
                if (!inSpeech) {
                    pre.addLast(copy); if (pre.size > 15) pre.removeFirst()
                    loud = if (isLoud) loud + 1 else 0
                    if (loud >= 3) {
                        inSpeech = true; quiet = 0; voiced = 0; piece = ByteArrayOutputStream()
                        pre.forEach { write(piece, it) }; pre.clear()
                    }
                } else {
                    write(piece, copy)
                    if (isLoud) { quiet = 0; voiced++ } else quiet++
                    val seconds = piece.size() / 32000.0
                    if (quiet >= 40 || seconds >= 20) {  // about 0.8 s of quiet, or a very long piece: send it
                        if (voiced >= 12) offer(wav(lift(piece.toByteArray()), rate))  // at least ~0.25 s of real sound
                        inSpeech = false; loud = 0
                    }
                }
            }
        } catch (e: Exception) { /* the service stops below */ }
        try { rec.stop() } catch (e: Exception) { }
        rec.release()
        running = false
        stopSelf()
    }

    /** A far or quiet voice is made louder before it is sent (up to 12 times), so the words are clear enough to read. Loud speech is left as it is. */
    private fun lift(pcm: ByteArray): ByteArray {
        var peak = 1
        for (i in 0 until pcm.size - 1 step 2) { val v = Math.abs(((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xFF)).toShort().toInt()); if (v > peak) peak = v }
        val gain = Math.min(12.0, 24000.0 / peak)
        if (gain < 1.2) return pcm
        val out = ByteArray(pcm.size)
        for (i in 0 until pcm.size - 1 step 2) {
            val v = (((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xFF)).toShort() * gain).toInt().coerceIn(-32768, 32767)
            out[i] = (v and 0xFF).toByte(); out[i + 1] = ((v shr 8) and 0xFF).toByte()
        }
        return out
    }

    private fun write(out: ByteArrayOutputStream, s: ShortArray) {
        for (v in s) { out.write(v.toInt() and 0xFF); out.write((v.toInt() shr 8) and 0xFF) }
    }

    private fun wav(pcm: ByteArray, rate: Int): ByteArray {
        val h = ByteArrayOutputStream()
        fun i32(v: Int) { h.write(v and 0xFF); h.write((v shr 8) and 0xFF); h.write((v shr 16) and 0xFF); h.write((v shr 24) and 0xFF) }
        fun i16(v: Int) { h.write(v and 0xFF); h.write((v shr 8) and 0xFF) }
        h.write("RIFF".toByteArray()); i32(36 + pcm.size); h.write("WAVEfmt ".toByteArray()); i32(16); i16(1); i16(1); i32(rate); i32(rate * 2); i16(2); i16(16)
        h.write("data".toByteArray()); i32(pcm.size); h.write(pcm)
        return h.toByteArray()
    }

    private fun offer(data: ByteArray) {
        if (!queue.offer(data)) { queue.poll(); queue.offer(data) }  // a long backlog drops the oldest piece rather than falling behind
    }

    /** Sends the pieces one at a time, in order. */
    private fun sender() {
        while (running) {
            val data = try { queue.poll(1, java.util.concurrent.TimeUnit.SECONDS) } catch (e: InterruptedException) { break } ?: continue
            // A piece is never thrown away because the server was asleep or the signal dropped: it is sent again (a free server can take about a minute to wake up)
            var attempt = 0
            while (running) {
                var again = false
                try {
                    val r = Api.upload(applicationContext, "/api/app/restaurant/listen", emptyMap(), ByteArrayInputStream(data), "order.wav", "audio/wav")
                    when {
                        r.status == 200 -> {
                            val changes = JSONObject(r.body).optJSONArray("changes")
                            if (changes != null && changes.length() > 0) {
                                val parts = (0 until changes.length()).map { changes.getString(it) }
                                Prefs.setShiftLast(applicationContext, parts.joinToString(", "))
                            }
                        }
                        r.status == 401 -> fail("Please sign in again.")
                        r.status == 0 || r.status == 429 || r.status in 502..504 -> again = true
                    }
                } catch (e: Exception) { again = true }
                if (!again || ++attempt > 40) {  // about 10 minutes of trying: a long outage still loses nothing
                    if (again) Prefs.setShiftLast(applicationContext, "No connection to the server. An order may have been missed: check the table.")
                    break
                }
                Prefs.setShiftLast(applicationContext, "Waiting for the server… your orders are kept and will be added.")
                try { Thread.sleep(minOf(4000L * attempt, 15000L)) } catch (e: InterruptedException) { break }
            }
        }
    }

    private fun fail(message: String) {
        Prefs.setShift(this, false)
        Prefs.setShiftLast(this, message)
        running = false
        stopSelf()
    }

    override fun onDestroy() {
        running = false
        try { lock?.takeIf { it.isHeld }?.release() } catch (e: Exception) { }
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "listen"

        /** Starts or stops the service to match the shift switch. Only call it while Talkwise is on screen (Android does not allow starting the microphone from the background). */
        fun sync(c: Context) {
            val want = Prefs.shift(c) && c.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
            try {
                if (want) c.startForegroundService(Intent(c, ListenService::class.java)) else c.stopService(Intent(c, ListenService::class.java))
            } catch (e: Exception) { Prefs.setShiftLast(c, "Could not start listening: " + (e.message ?: "")) }
        }
    }
}
