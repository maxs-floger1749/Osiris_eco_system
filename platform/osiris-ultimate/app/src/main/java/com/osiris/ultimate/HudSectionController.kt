package com.osiris.ultimate

import com.osiris.ultimate.databinding.ActivityMainBinding

object HudSectionController {
    fun applySection(binding: ActivityMainBinding, section: HudSection, snap: HudTelemetrySnapshot) {
        val navItems = listOf(
            HudSection.HOME to binding.navHome,
            HudSection.MEMORY to binding.navMemory,
            HudSection.TOOLS to binding.navTools,
            HudSection.TRAINING to binding.navTraining,
            HudSection.ROBOTS to binding.navRobots,
            HudSection.MODULES to binding.navModules,
            HudSection.SECURITY to binding.navSecurity
        )
        navItems.forEach { (sec, view) ->
            view.setBackgroundResource(
                if (sec == section) R.drawable.bg_hud_nav_active else 0
            )
        }

        binding.tvOnlineStatus.text = if (snap.online) "ONLINE" else "LOCAL"
        binding.tvRamValue.text = "ОЗУ: ${snap.ramUsedGb}"
        binding.pbRamUsage.progress = snap.ramPercent.coerceIn(0, 100)
        binding.tvFreeRamValue.text = "Свободно: ${snap.freeRamMb}"
        binding.tvUptimeValue.text = "Аптайм: ${snap.uptimeMin} мин."
        binding.tvModelName.text = "Модель: ${snap.modelName}"
        binding.tvModelStatus.text = "Статус: ${snap.modelStatus}"
        binding.tvRecordsValue.text = "Записей: ${snap.memoryRecords}"
        binding.tvPairsValue.text = "Обучающих пар: ${snap.trainingPairs} (${snap.verifiedPairs} проверено)"
        binding.tvReadinessValue.text = "${snap.readinessPercent}%"
        binding.tvTasksValue.text = "${snap.activeTasks} активных"
        binding.tvProgressValue.text = "${snap.progressPercent}%"

        binding.tvAssistantHeader.text = "OSIRIS • ${section.titleRu.uppercase()}"
        binding.tvAssistantReply.text = when (section) {
            HudSection.HOME -> "Ядро готово. Выберите раздел или команду."
            HudSection.MEMORY -> "Память: ${snap.memoryRecords} записей, пар: ${snap.trainingPairs}. .osiris_data изолирован."
            HudSection.TOOLS -> "Мост 127.0.0.1:8787, GPS-сервис и FileProvider готовы к проверке."
            HudSection.TRAINING -> "Конвейер обучения: сбор кандидатов активен, релиз только после проверки."
            HudSection.ROBOTS -> "Build/Workshop: режим симуляции и этапных аппрувов (без прямого привода)."
            HudSection.MODULES -> "Финансы (сценарии без автоордеров), Forge, элементы и аналитика."
            HudSection.SECURITY -> "Least Privilege активен: критичные действия требуют ручного подтверждения."
        }
    }
}
