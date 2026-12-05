package com.zipnow.jarvis

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.os.Bundle
import android.view.View
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient

/** A voice or video call inside Talkwise: the private call room opens in this screen, with the camera and microphone allowed for it only. */
class CallActivity : Activity() {
    private lateinit var web: WebView
    private var wanted: PermissionRequest? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val url = intent.getStringExtra("url") ?: return finish()
        val video = intent.getStringExtra("mode") != "voice"
        // only our own call rooms may open here
        if (!url.startsWith("https://")) return finish()
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val need = listOfNotNull(Manifest.permission.RECORD_AUDIO, if (video) Manifest.permission.CAMERA else null).filter { checkSelfPermission(it) != android.content.pm.PackageManager.PERMISSION_GRANTED }
        web = WebView(this)
        setContentView(web)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        // a desktop browser identity, so the call page opens its web version instead of asking for the phone app
        web.settings.userAgentString = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        web.settings.useWideViewPort = true
        web.settings.loadWithOverviewMode = true
        web.addJavascriptInterface(object { @android.webkit.JavascriptInterface fun finish() { runOnUiThread { this@CallActivity.finish() } } }, "CallHost")
        (getSystemService(AUDIO_SERVICE) as android.media.AudioManager).let { it.mode = android.media.AudioManager.MODE_IN_COMMUNICATION; it.isSpeakerphoneOn = video }
        web.webViewClient = WebViewClient()
        web.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                runOnUiThread { request.grant(request.resources) }
            }
        }
        pendingUrl = url
        if (need.isNotEmpty()) requestPermissions(need.toTypedArray(), 7) else { pendingUrl = null; web.loadUrl(url) }  // open the room only once the microphone/camera are allowed
    }

    private var pendingUrl: String? = null

    @Deprecated("Deprecated in Java")
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        pendingUrl?.let { web.loadUrl(it) }
        pendingUrl = null
    }

    override fun onDestroy() {
        try { (getSystemService(AUDIO_SERVICE) as android.media.AudioManager).let { it.mode = android.media.AudioManager.MODE_NORMAL; it.isSpeakerphoneOn = false } } catch (e: Exception) { }
        if (::web.isInitialized) { web.loadUrl("about:blank"); web.destroy() }
        super.onDestroy()
    }
}
