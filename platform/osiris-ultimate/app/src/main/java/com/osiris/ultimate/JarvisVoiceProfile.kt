package com.osiris.ultimate

import android.speech.tts.TextToSpeech
import java.util.Locale

object JarvisVoiceProfile {
    fun apply(tts: TextToSpeech) {
        val locale = Locale("ru", "RU")
        tts.language = locale
        // Спокойный, чуть более низкий и ровный тембр в духе ассистента из фильма
        tts.setPitch(0.82f)
        tts.setSpeechRate(0.96f)
        tts.voices
            ?.filter { it.locale.language == "ru" && !it.isNetworkConnectionRequired }
            ?.sortedByDescending { it.quality }
            ?.firstOrNull()
            ?.let { tts.voice = it }
    }
}
