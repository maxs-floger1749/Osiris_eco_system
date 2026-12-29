package com.osiris.ultimate

import android.speech.tts.TextToSpeech
import java.util.Locale

enum class PersonaMode {
    OSIRIS_DEFAULT,
    MORIARTY_ARES
}

data class PersonaRouteResult(
    val mode: PersonaMode,
    val openStage: Boolean,
    val lockToMoriartyOnly: Boolean,
    val drawableName: String
)

object PersonaRouter {
    @Volatile
    var currentMode: PersonaMode = PersonaMode.OSIRIS_DEFAULT
        private set

    fun resolve(command: String, protocolAres: Boolean = false): PersonaRouteResult {
        val normalized = command.lowercase().trim()
        val summonMrMo = normalized.contains("мистер мо") && normalized.contains("сцен")
        val targetMode = if (protocolAres || summonMrMo || normalized.contains("мориарти")) {
            PersonaMode.MORIARTY_ARES
        } else {
            PersonaMode.OSIRIS_DEFAULT
        }
        currentMode = targetMode

        return when (targetMode) {
            PersonaMode.MORIARTY_ARES -> PersonaRouteResult(
                mode = PersonaMode.MORIARTY_ARES,
                openStage = summonMrMo || protocolAres,
                lockToMoriartyOnly = true,
                drawableName = "moriarty_stage_1"
            )
            PersonaMode.OSIRIS_DEFAULT -> PersonaRouteResult(
                mode = PersonaMode.OSIRIS_DEFAULT,
                openStage = false,
                lockToMoriartyOnly = false,
                drawableName = "osiris_avatar"
            )
        }
    }

    fun applyVoice(tts: TextToSpeech, mode: PersonaMode = currentMode) {
        tts.language = Locale("ru", "RU")
        when (mode) {
            PersonaMode.MORIARTY_ARES -> {
                // Низкий, размеренный профиль для режима Арес / Мориарти (без клонирования чужого голоса)
                tts.setPitch(0.68f)
                tts.setSpeechRate(0.88f)
            }
            PersonaMode.OSIRIS_DEFAULT -> {
                JarvisVoiceProfile.apply(tts)
            }
        }
        tts.voices
            ?.filter { it.locale.language == "ru" && !it.isNetworkConnectionRequired }
            ?.sortedByDescending { it.quality }
            ?.firstOrNull()
            ?.let { tts.voice = it }
    }
}
