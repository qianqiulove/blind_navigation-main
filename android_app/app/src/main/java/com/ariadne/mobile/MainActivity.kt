package com.ariadne.mobile

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.ariadne.mobile.camera.FrameUtils
import com.ariadne.mobile.network.AssistantChatRequest
import com.ariadne.mobile.network.MobileApi
import com.ariadne.mobile.network.MobileLoginRequest
import com.ariadne.mobile.network.StopSessionRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : AppCompatActivity(), TextToSpeech.OnInitListener {
    private lateinit var previewView: PreviewView
    private lateinit var turnText: TextView
    private lateinit var statusText: TextView
    private lateinit var serverInput: EditText
    private lateinit var usernameInput: EditText
    private lateinit var passwordInput: EditText
    private lateinit var chatInput: EditText
    private lateinit var loginBtn: Button
    private lateinit var startBtn: Button
    private lateinit var stopBtn: Button
    private lateinit var sendBtn: Button

    private var tts: TextToSpeech? = null
    private var api: MobileApi? = null
    private var bearerToken: String? = null
    private var sessionId: String? = null
    private var cameraReady = false
    private var isRealtimeRunning = false
    private var lastFrameAtMs = 0L
    private var lastSpokenText = ""
    private val isUploadingFrame = AtomicBoolean(false)

    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { grantResults ->
        val cameraGranted = grantResults[Manifest.permission.CAMERA] == true
        val audioGranted = grantResults[Manifest.permission.RECORD_AUDIO] == true
        if (cameraGranted) {
            bindCamera()
        } else {
            setStatus("Status: camera permission denied")
        }
        if (!audioGranted) {
            Toast.makeText(this, "Microphone permission denied", Toast.LENGTH_SHORT).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        bindViews()
        tts = TextToSpeech(this, this)

        serverInput.setText("http://10.0.2.2:5000")
        setStatus("Status: ready")

        loginBtn.setOnClickListener { doLogin() }
        startBtn.setOnClickListener { startRealtime() }
        stopBtn.setOnClickListener { stopRealtime() }
        sendBtn.setOnClickListener { sendAssistantMessage() }

        requestPermissionsIfNeeded()
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            tts?.language = Locale.SIMPLIFIED_CHINESE
        }
    }

    private fun bindViews() {
        previewView = findViewById(R.id.previewView)
        turnText = findViewById(R.id.turnText)
        statusText = findViewById(R.id.statusText)
        serverInput = findViewById(R.id.serverInput)
        usernameInput = findViewById(R.id.usernameInput)
        passwordInput = findViewById(R.id.passwordInput)
        chatInput = findViewById(R.id.chatInput)
        loginBtn = findViewById(R.id.loginBtn)
        startBtn = findViewById(R.id.startBtn)
        stopBtn = findViewById(R.id.stopBtn)
        sendBtn = findViewById(R.id.sendBtn)
    }

    private fun requestPermissionsIfNeeded() {
        val hasCamera = ContextCompat.checkSelfPermission(
            this, Manifest.permission.CAMERA
        ) == PackageManager.PERMISSION_GRANTED
        val hasAudio = ContextCompat.checkSelfPermission(
            this, Manifest.permission.RECORD_AUDIO
        ) == PackageManager.PERMISSION_GRANTED
        if (hasCamera && hasAudio) {
            bindCamera()
            return
        }
        permissionLauncher.launch(
            arrayOf(
                Manifest.permission.CAMERA,
                Manifest.permission.RECORD_AUDIO
            )
        )
    }

    private fun buildApi(baseUrl: String): MobileApi {
        val normalized = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        val logging = HttpLoggingInterceptor().apply {
            level = HttpLoggingInterceptor.Level.BASIC
        }
        val client = okhttp3.OkHttpClient.Builder()
            .addInterceptor(logging)
            .build()
        return Retrofit.Builder()
            .baseUrl(normalized)
            .client(client)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(MobileApi::class.java)
    }

    private fun doLogin() {
        val baseUrl = serverInput.text.toString().trim()
        val username = usernameInput.text.toString().trim()
        val password = passwordInput.text.toString()
        if (baseUrl.isEmpty() || username.isEmpty() || password.isEmpty()) {
            Toast.makeText(this, "Please input server, username, password", Toast.LENGTH_SHORT).show()
            return
        }
        api = buildApi(baseUrl)

        lifecycleScope.launch {
            setStatus("Status: logging in...")
            val response = withContext(Dispatchers.IO) {
                api!!.login(MobileLoginRequest(username, password))
            }
            val body = response.body()
            if (response.isSuccessful && body?.status == "success" && !body.token.isNullOrBlank()) {
                bearerToken = "Bearer ${body.token}"
                setStatus("Status: login success")
                Toast.makeText(this@MainActivity, "Login success", Toast.LENGTH_SHORT).show()
            } else {
                val message = body?.message ?: "login failed"
                setStatus("Status: $message")
                Toast.makeText(this@MainActivity, message, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun startRealtime() {
        if (api == null || bearerToken.isNullOrBlank()) {
            Toast.makeText(this, "Please login first", Toast.LENGTH_SHORT).show()
            return
        }
        if (!cameraReady) {
            Toast.makeText(this, "Camera is not ready", Toast.LENGTH_SHORT).show()
            return
        }
        lifecycleScope.launch {
            setStatus("Status: creating mobile session...")
            val response = withContext(Dispatchers.IO) {
                api!!.startSession(bearerToken!!)
            }
            val body = response.body()
            if (response.isSuccessful && body?.status == "success" && !body.session_id.isNullOrBlank()) {
                sessionId = body.session_id
                isRealtimeRunning = true
                setStatus("Status: realtime running (session=${sessionId})")
            } else {
                val message = body?.message ?: "cannot start session"
                setStatus("Status: $message")
            }
        }
    }

    private fun stopRealtime() {
        val token = bearerToken
        val sid = sessionId
        isRealtimeRunning = false
        sessionId = null
        if (api == null || token.isNullOrBlank() || sid.isNullOrBlank()) {
            setStatus("Status: stopped")
            return
        }
        lifecycleScope.launch {
            withContext(Dispatchers.IO) {
                runCatching {
                    api!!.stopSession(token, StopSessionRequest(sid))
                }
            }
            setStatus("Status: stopped")
        }
    }

    private fun sendAssistantMessage() {
        val message = chatInput.text.toString().trim()
        if (message.isEmpty()) return
        if (api == null || bearerToken.isNullOrBlank()) {
            Toast.makeText(this, "Please login first", Toast.LENGTH_SHORT).show()
            return
        }
        chatInput.setText("")
        lifecycleScope.launch {
            setStatus("Status: asking assistant...")
            val response = withContext(Dispatchers.IO) {
                api!!.assistantChat(
                    bearerToken!!,
                    AssistantChatRequest(message = message)
                )
            }
            val body = response.body()
            if (response.isSuccessful && body != null) {
                val reply = body.reply_text ?: body.message ?: ""
                setStatus("Assistant: $reply")
                speakIfNeeded(body.speak_text ?: reply)
            } else {
                setStatus("Status: assistant request failed")
            }
        }
    }

    private fun bindCamera() {
        val cameraProviderFuture = ProcessCameraProvider.getInstance(this)
        cameraProviderFuture.addListener({
            val cameraProvider = cameraProviderFuture.get()
            val preview = Preview.Builder().build().also {
                it.setSurfaceProvider(previewView.getSurfaceProvider())
            }

            val analysis = ImageAnalysis.Builder()
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .build()

            analysis.setAnalyzer(cameraExecutor) { imageProxy ->
                try {
                    if (!isRealtimeRunning || api == null || bearerToken.isNullOrBlank() || sessionId.isNullOrBlank()) {
                        imageProxy.close()
                        return@setAnalyzer
                    }

                    val now = System.currentTimeMillis()
                    if (now - lastFrameAtMs < 100) {
                        imageProxy.close()
                        return@setAnalyzer
                    }
                    lastFrameAtMs = now

                    if (!isUploadingFrame.compareAndSet(false, true)) {
                        imageProxy.close()
                        return@setAnalyzer
                    }

                    val jpegBytes = FrameUtils.imageProxyToJpeg(imageProxy, 75)
                    imageProxy.close()

                    lifecycleScope.launch {
                        uploadFrame(jpegBytes)
                        isUploadingFrame.set(false)
                    }
                } catch (_: Exception) {
                    imageProxy.close()
                    isUploadingFrame.set(false)
                }
            }

            cameraProvider.unbindAll()
            cameraProvider.bindToLifecycle(
                this,
                CameraSelector.DEFAULT_BACK_CAMERA,
                preview,
                analysis
            )
            cameraReady = true
            setStatus("Status: camera ready")
        }, ContextCompat.getMainExecutor(this))
    }

    private suspend fun uploadFrame(jpegBytes: ByteArray) {
        val token = bearerToken ?: return
        val sid = sessionId ?: return
        val mediaType = "image/jpeg".toMediaType()
        val frameBody = jpegBytes.toRequestBody(mediaType)
        val framePart = MultipartBody.Part.createFormData("frame", "frame.jpg", frameBody)
        val sidBody = sid.toRequestBody("text/plain".toMediaType())

        val response = withContext(Dispatchers.IO) {
            api!!.uploadFrame(token, sidBody, framePart)
        }
        val body = response.body()
        if (response.isSuccessful && body?.status == "success") {
            val turn = body.turn ?: "unknown"
            val confidence = body.confidence ?: 0.0
            runOnUiThread {
                turnText.text = "Turn: $turn (${String.format("%.2f", confidence)})"
                statusText.text = "Status: realtime running"
            }
            speakIfNeeded(body.speak_text ?: "")
        } else if (body?.message != null) {
            setStatus("Status: ${body.message}")
        }
    }

    private fun speakIfNeeded(text: String) {
        if (text.isBlank()) return
        if (text == lastSpokenText) return
        lastSpokenText = text
        tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "realtime-turn")
    }

    private fun setStatus(text: String) {
        runOnUiThread {
            statusText.text = text
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        stopRealtime()
        cameraExecutor.shutdown()
        tts?.stop()
        tts?.shutdown()
    }
}
