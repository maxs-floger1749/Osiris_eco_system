package com.osiris.ultimate

import android.annotation.SuppressLint
import android.os.Bundle
import android.webkit.WebView
import androidx.appcompat.app.AppCompatActivity

class HologramHudActivity : AppCompatActivity() {
    private lateinit var webView: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            setBackgroundColor(0xFF030914.toInt())
            loadUrl("file:///android_asset/hologram_hud.html")
        }
        setContentView(webView)
    }

    fun setHoloState(state: String, speaking: Boolean) {
        webView.post {
            webView.evaluateJavascript("window.setHoloState('$state', $speaking);", null)
        }
    }
}
