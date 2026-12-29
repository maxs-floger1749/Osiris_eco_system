package com.osiris.ultimate

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.osiris.ultimate.databinding.ActivityMainBinding
import java.io.File
import java.io.FileOutputStream
import java.util.Locale
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity(), TextToSpeech.OnInitListener {

    private var _binding: ActivityMainBinding? = null
    private val binding get() = checkNotNull(_binding)

    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())

    private var tts: TextToSpeech? = null
    private var ttsReady = false

    @Volatile private var nativeLoaded = false
    @Volatile private var modelReady = false
    @Volatile private var loading = false
    @Volatile private var closing = false
    @Volatile private var generating = false
    @Volatile private var pendingPhotoFile: File? = null

    external fun loadModel(modelPath: String): Boolean
    external fun generate(input: String): String
    external fun unloadModel()

    private val prefs by lazy { getSharedPreferences("osiris_athlete", Context.MODE_PRIVATE) }

    private fun currentProfile(): AthleteProfile = AthleteProfile(
        heightCm = prefs.getFloat("height_cm", 178f).toDouble(),
        weightKg = prefs.getFloat("weight_kg", 75f).toDouble(),
        age = prefs.getInt("age", 23),
        restingHr = prefs.getFloat("resting_hr", 62f).toDouble(),
        sleepHours = prefs.getFloat("sleep_h", 7.0f).toDouble(),
        goal = prefs.getString("goal", "выносливость и ровный темп") ?: "выносливость и ровный темп",
        paceMinPerKm = prefs.getFloat("pace", 5.5f).toDouble(),
        daysPerWeek = prefs.getInt("days", 3)
    )

    private fun saveProfileFromCommand(raw: String): Boolean {
        val hMatch = Regex("""рост\s*(\d{2,3})""", RegexOption.IGNORE_CASE).find(raw)
        val wMatch = Regex("""вес\s*(\d{2,3}(?:[.,]\d+)?)""", RegexOption.IGNORE_CASE).find(raw)
        val hrMatch = Regex("""пульс\s*(\d{2,3})""", RegexOption.IGNORE_CASE).find(raw)
        val sMatch = Regex("""сон\s*(\d+(?:[.,]\d+)?)""", RegexOption.IGNORE_CASE).find(raw)
        if (hMatch == null && wMatch == null && hrMatch == null && sMatch == null) return false
        prefs.edit().apply {
            hMatch?.let { putFloat("height_cm", it.groupValues[1].toFloat()) }
            wMatch?.let { putFloat("weight_kg", it.groupValues[1].replace(',', '.').toFloat()) }
            hrMatch?.let { putFloat("resting_hr", it.groupValues[1].toFloat()) }
            sMatch?.let { putFloat("sleep_h", it.groupValues[1].replace(',', '.').toFloat()) }
            apply()
        }
        return true
    }

    private val modelPicker = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri != null) copyAndLoadModel(uri)
    }

    private val takePhotoLauncher = registerForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val file = pendingPhotoFile
        pendingPhotoFile = null
        if (ok && file != null && file.exists()) {
            routeCommand("Проанализируй фото по пути: ${file.absolutePath}")
        } else {
            addMessage("Съёмка отменена.", false)
        }
    }

    private val speechRecognizer = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == RESULT_OK) {
            val spoken = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim().orEmpty()
            if (spoken.isNotEmpty()) {
                val cleaned = stripWakeWord(spoken)
                binding.messageInput.setText(cleaned)
                binding.messageInput.setSelection(cleaned.length)
                submitMessage(cleaned)
            } else {
                addMessage("Не удалось распознать речь.", false)
            }
        } else {
            binding.statusText.text = "OSIRIS • Готов"
        }
    }

    private fun stripWakeWord(text: String): String =
        text.replace(Regex("""^(осирис|osiris)[,:\s-]*""", RegexOption.IGNORE_CASE), "").trim().ifEmpty { text }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        _binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        tts = TextToSpeech(this, this)

        ViewCompat.setOnApplyWindowInsetsListener(binding.root) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            binding.appbar.setPadding(0, bars.top, 0, 0)
            view.setPadding(bars.left, 0, bars.right, bars.bottom)
            insets
        }

        requestRuntimePermissions()

        nativeLoaded = try {
            System.loadLibrary("osiris_jni")
            true
        } catch (_: UnsatisfiedLinkError) {
            false
        }

        binding.statusText.text = if (nativeLoaded) "OSIRIS • JNI + Bridge" else "OSIRIS • Bridge"
        binding.statusText.setOnClickListener { openModelPicker() }
        binding.sendButton.setOnClickListener { submitMessage(binding.messageInput.text.toString().trim()) }
        binding.voiceButton.setOnClickListener {
            if (tts?.isSpeaking == true) tts?.stop() else startSpeechRecognition()
        }

        handleIncomingIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIncomingIntent(intent)
    }

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent?.action == Intent.ACTION_SEND) {
            val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT)
            val streamUri = intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
            when {
                !sharedText.isNullOrBlank() -> routeCommand("Входящий текст из другого приложения: $sharedText")
                streamUri != null -> routeCommand("Входящий файл/медиа из другого приложения: $streamUri")
            }
        }
    }

    private fun requestRuntimePermissions() {
        val needed = mutableListOf(
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.RECORD_AUDIO,
            Manifest.permission.CAMERA
        ).filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (needed.isNotEmpty()) {
            ActivityCompat.requestPermissions(this, needed.toTypedArray(), 101)
        }
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            val res = tts?.setLanguage(Locale("ru", "RU"))
            if (res != null && res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED) {
                tts?.setSpeechRate(0.95f)
                tts?.voices?.firstOrNull { it.locale.language == "ru" && !it.isNetworkConnectionRequired }?.let { tts?.voice = it }
                ttsReady = true
            }
        }
    }

    private fun startSpeechRecognition() {
        if (closing || loading || generating) return
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU")
            putExtra(RecognizerIntent.EXTRA_PROMPT, "Скажите «Осирис...»")
        }
        try {
            binding.statusText.text = "OSIRIS • Слушаю..."
            speechRecognizer.launch(intent)
        } catch (_: ActivityNotFoundException) {
            addMessage("Распознавание речи недоступно.", false)
        }
    }

    private fun submitMessage(message: String) {
        if (message.isBlank() || closing) return
        binding.messageInput.text.clear()
        addMessage(message, true)
        routeCommand(stripWakeWord(message))
    }

    private fun routeCommand(cmd: String) {
        if (generating) {
            addMessage("Подождите, задача уже выполняется.", false)
            return
        }
        val lower = cmd.lowercase(Locale.getDefault())

        if (saveProfileFromCommand(cmd)) {
            val p = currentProfile()
            executor.execute {
                val res = try {
                    OsirisCoreClient.analyzeProfile(p).analysis
                } catch (_: Throwable) {
                    "Профиль сохранён: ${p.heightCm} см, ${p.weightKg} кг, сон ${p.sleepHours} ч."
                }
                mainHandler.post { addMessage(res, false); speak(res) }
            }
            return
        }

        if (lower.contains("старт бег") || lower.contains("начать бег")) {
            ContextCompat.startForegroundService(this, Intent(this, OsirisForegroundService::class.java))
            addMessage("Фоновый GPS-трекер запущен.", false)
            return
        }
        if (lower.contains("стоп бег") || lower.contains("завершить бег")) {
            ContextCompat.startForegroundService(
                this,
                Intent(this, OsirisForegroundService::class.java).setAction(OsirisForegroundService.ACTION_STOP)
            )
            addMessage("Пробежка сохранена и отправлена в мост.", false)
            return
        }
        if (lower.contains("фото") || lower.contains("камера")) {
            val photo = File(cacheDir, "osiris_${System.currentTimeMillis()}.jpg")
            pendingPhotoFile = photo
            val uri = FileProvider.getUriForFile(this, "$packageName.fileprovider", photo)
            takePhotoLauncher.launch(uri)
            return
        }

        generating = true
        binding.statusText.text = "OSIRIS • Выполняю..."
        binding.sendButton.isEnabled = false

        executor.execute {
            val p = currentProfile()
            val reply = try {
                if (lower.contains("план") || lower.contains("трениров")) {
                    val (folder, md) = OsirisCoreClient.generateTrainingPlan(p)
                    if (folder.isNotBlank()) "$md\n\nПапка: $folder" else md
                } else if (lower.contains("анализ") || lower.contains("параметр")) {
                    OsirisCoreClient.analyzeProfile(p).analysis
                } else {
                    OsirisCoreClient.chat(cmd, p)
                }
            } catch (_: Throwable) {
                if (modelReady) {
                    try { generate(cmd) } catch (e: Throwable) { "Ошибка JNI: ${e.message}" }
                } else {
                    "Мост 127.0.0.1:8787 недоступен и локальная GGUF не загружена."
                }
            }

            mainHandler.post {
                generating = false
                if (_binding != null && !closing) {
                    addMessage(reply, false)
                    speak(reply.take(280))
                    binding.statusText.text = "OSIRIS • Готов"
                    binding.sendButton.isEnabled = true
                }
            }
        }
    }

    private fun speak(text: String) {
        if (!ttsReady || closing || text.isBlank()) return
        tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "OSIRIS_SPEECH")
    }

    private fun openModelPicker() {
        if (!nativeLoaded || loading || closing || generating) return
        modelPicker.launch(arrayOf("*/*"))
    }

    private fun copyAndLoadModel(uri: Uri) {
        loading = true
        executor.execute {
            val out = File(filesDir, "qwen2.5-1.5b-instruct-q4_k_m.gguf")
            try {
                contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(out).use { input.copyTo(it) }
                }
                modelReady = loadModel(out.absolutePath)
            } catch (_: Throwable) {
                modelReady = false
            }
            loading = false
            mainHandler.post {
                addMessage(if (modelReady) "Модель загружена." else "Ошибка загрузки модели.", false)
            }
        }
    }

    private fun addMessage(message: String, fromUser: Boolean) {
        val currentBinding = _binding ?: return
        val tv = TextView(this).apply {
            text = message
            textSize = 15f
            setTextColor(Color.WHITE)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            background = GradientDrawable().apply {
                setColor(if (fromUser) Color.rgb(35, 75, 110) else Color.rgb(45, 45, 50))
                cornerRadius = dp(16).toFloat()
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                gravity = if (fromUser) Gravity.END else Gravity.START
                bottomMargin = dp(8)
            }
        }
        currentBinding.chatContainer.addView(tv)
        currentBinding.chatScroll.post { currentBinding.chatScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    override fun onDestroy() {
        closing = true
        tts?.stop()
        tts?.shutdown()
        if (nativeLoaded) {
            try { unloadModel() } catch (_: Throwable) {}
        }
        executor.shutdown()
        _binding = null
        super.onDestroy()
    }
}
