package com.osiris.ultimate

import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

data class AthleteProfile(
    val heightCm: Double,
    val weightKg: Double,
    val age: Int = 23,
    val restingHr: Double = 62.0,
    val sleepHours: Double = 7.0,
    val goal: String = "выносливость и ровный темп",
    val paceMinPerKm: Double = 5.5,
    val daysPerWeek: Int = 3
)

data class ProfileAnalysis(
    val bmi: Double,
    val strain: String,
    val recommendedDistanceKm: Double,
    val analysis: String
)

object OsirisCoreClient {
    private const val BASE_URL = "http://127.0.0.1:8787"

    fun chat(message: String, profile: AthleteProfile? = null): String {
        val obj = JSONObject().put("message", message)
        profile?.let {
            obj.put("profile", JSONObject()
                .put("heightCm", it.heightCm)
                .put("weightKg", it.weightKg)
                .put("age", it.age)
                .put("restingHr", it.restingHr)
                .put("sleepHours", it.sleepHours)
                .put("goal", it.goal))
        }
        val res = postJson("$BASE_URL/v1/chat", obj.toString(), timeoutMs = 180_000)
        return JSONObject(res).optString("reply", res)
    }

    fun analyzeProfile(profile: AthleteProfile): ProfileAnalysis {
        val body = JSONObject()
            .put("heightCm", profile.heightCm)
            .put("weightKg", profile.weightKg)
            .put("age", profile.age)
            .put("restingHr", profile.restingHr)
            .put("sleepHours", profile.sleepHours)
            .toString()
        val res = postJson("$BASE_URL/v1/profile/analyze", body, timeoutMs = 15_000)
        val obj = JSONObject(res)
        return ProfileAnalysis(
            bmi = obj.optDouble("bmi", 0.0),
            strain = obj.optString("strain", "базовая"),
            recommendedDistanceKm = obj.optDouble("recommendedDistanceKm", 5.0),
            analysis = obj.optString("analysis", res)
        )
    }

    fun generateTrainingPlan(profile: AthleteProfile): Pair<String, String> {
        val analysis = try { analyzeProfile(profile) } catch (_: Throwable) { null }
        val targetKm = analysis?.recommendedDistanceKm ?: 5.0
        val goalWithStats = "${profile.goal}; рост ${profile.heightCm} см, вес ${profile.weightKg} кг, " +
            "возраст ${profile.age}, пульс покоя ${profile.restingHr}, сон ${profile.sleepHours} ч, нагрузка ${analysis?.strain ?: "базовая"}"
        val body = JSONObject()
            .put("goal", goalWithStats)
            .put("distanceKm", targetKm)
            .put("paceMinPerKm", profile.paceMinPerKm)
            .put("daysPerWeek", profile.daysPerWeek)
            .toString()
        val res = postJson("$BASE_URL/v1/training/plan", body, timeoutMs = 180_000)
        val obj = JSONObject(res)
        val folder = obj.optJSONObject("order")?.optString("folder", "") ?: ""
        val md = (analysis?.analysis?.let { "### Анализ параметров\n$it\n\n" } ?: "") +
            obj.optString("planMarkdown", res)
        return folder to md
    }

    private fun postJson(urlStr: String, json: String, timeoutMs: Int): String {
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 5_000
            readTimeout = timeoutMs
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            outputStream.use { it.write(json.toByteArray(Charsets.UTF_8)) }
        }
        val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
        val text = BufferedReader(InputStreamReader(stream)).use { it.readText() }
        conn.disconnect()
        return text
    }
}
