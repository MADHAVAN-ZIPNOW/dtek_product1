package com.zipnow.jarvis

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.provider.MediaStore

/**
 * Android wakes this up when the phone saves a new audio file (the call recorder just finished). No always-on notification is needed.
 * A second, repeating job (every ~15 minutes, when online) retries uploads and tells you when notes are ready.
 */
class RecordingJobService : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            try {
                Uploader.run(applicationContext)
                FolderWatcher.pollOnce(applicationContext)
                Updater.notifyIfNew(applicationContext)  // a new version of the app: a notification, even when the app is closed
            } catch (e: Exception) {
                // never crash the phone's job runner; the next run will try again
            } finally {
                Jobs.schedule(applicationContext)  // content-trigger jobs run once, so ask for the next change
                jobFinished(params, false)
            }
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters) = true
}

object Jobs {
    private const val ON_NEW_AUDIO = 71
    private const val PERIODIC = 72

    fun schedule(c: Context) {
        val js = c.getSystemService(Context.JOB_SCHEDULER_SERVICE) as JobScheduler
        if (!Prefs.watching(c) || Prefs.token(c).isEmpty()) {
            js.cancel(ON_NEW_AUDIO); js.cancel(PERIODIC)
            return
        }
        val comp = ComponentName(c, RecordingJobService::class.java)
        try {
            js.schedule(
                JobInfo.Builder(ON_NEW_AUDIO, comp)
                    .addTriggerContentUri(JobInfo.TriggerContentUri(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, JobInfo.TriggerContentUri.FLAG_NOTIFY_FOR_DESCENDANTS))
                    .setTriggerContentUpdateDelay(10_000).setTriggerContentMaxDelay(60_000).build(),  // not persisted: Android forbids it for file triggers; BootReceiver and app start set it up again
            )
        } catch (e: Exception) { android.util.Log.w("DTEK", "Could not watch for new recordings: ${e.message}") }
        try {
            js.schedule(
                JobInfo.Builder(PERIODIC, comp).setPeriodic(15 * 60 * 1000L)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build(),
            )
        } catch (e: Exception) { android.util.Log.w("DTEK", "Could not schedule the retry job: ${e.message}") }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Jobs.schedule(context)
        RecorderService.sync(context)
        Reminders.restoreAll(context)  // the phone restarted: the reminders are set again
    }
}
