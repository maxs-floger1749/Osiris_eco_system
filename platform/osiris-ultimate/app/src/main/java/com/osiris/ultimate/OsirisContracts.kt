package com.osiris.ultimate

enum class HudSection(val titleRu: String) {
    HOME("Главная"),
    MEMORY("Память"),
    TOOLS("Инструменты"),
    TRAINING("Обучение"),
    ROBOTS("Роботы"),
    MODULES("Модули"),
    SECURITY("Безопасность")
}

data class HudTelemetrySnapshot(
    val online: Boolean,
    val modelName: String = "qwen2.5:3b",
    val modelStatus: String = "Готов к работе",
    val ramUsedGb: String = "6.8 / 7.7 ГБ (88%)",
    val ramPercent: Int = 88,
    val freeRamMb: String = "891 МБ",
    val uptimeMin: Int = 734,
    val memoryRecords: Int = 0,
    val trainingPairs: Int = 565,
    val verifiedPairs: Int = 0,
    val readinessPercent: Int = 100,
    val activeTasks: Int = 0,
    val progressPercent: Int = 18
)

object OsirisPolicyGates {
    fun requiresFreshApproval(section: HudSection, command: String): Boolean {
        val q = command.lowercase()
        return section == HudSection.ROBOTS ||
            section == HudSection.SECURITY ||
            q.contains("ордер") ||
            q.contains("сборка") ||
            q.contains("проши")
    }
}
