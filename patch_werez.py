#!/usr/bin/env python3
from pathlib import Path
import sys

root = Path(sys.argv[1])
app = root / "app" / "src" / "main"
java = app / "java/com/example/llama/MainActivity.kt"
layout = app / "res/layout/activity_main.xml"
manifest = app / "AndroidManifest.xml"

main_activity = r'''package com.example.llama

import android.os.Bundle
import android.os.StatFs
import android.util.Log
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.addCallback
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.arm.aichat.AiChat
import com.arm.aichat.InferenceEngine
import com.google.android.material.floatingactionbutton.FloatingActionButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.onCompletion
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

class MainActivity : AppCompatActivity() {
    private lateinit var statusPanel: TextView
    private lateinit var messagesRv: RecyclerView
    private lateinit var userInputEt: EditText
    private lateinit var userActionFab: FloatingActionButton

    private var engine: InferenceEngine? = null
    private var generationJob: Job? = null
    private var isModelReady = false
    private var isLoadingModel = false

    private val messages = mutableListOf<Message>()
    private val lastAssistantMsg = StringBuilder()
    private val messageAdapter = MessageAdapter(messages)

    private val modelFile: File
        get() = File(File(filesDir, "models"), MODEL_FILE_NAME)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)
        onBackPressedDispatcher.addCallback { Log.w(TAG, "Back press ignored") }

        statusPanel = findViewById(R.id.gguf)
        messagesRv = findViewById(R.id.messages)
        messagesRv.layoutManager = LinearLayoutManager(this).apply { stackFromEnd = true }
        messagesRv.adapter = messageAdapter
        userInputEt = findViewById(R.id.user_input)
        userActionFab = findViewById(R.id.fab)

        userActionFab.setOnClickListener {
            if (isModelReady) handleUserInput() else initializeAndLoadModel()
        }

        initializeAndLoadModel()
    }

    private fun initializeAndLoadModel() {
        if (isLoadingModel || isModelReady) return
        isLoadingModel = true
        userActionFab.isEnabled = false
        userInputEt.isEnabled = false
        statusPanel.text = "Werez AI\nПодготовка нейросети…"

        lifecycleScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    val inference = engine ?: AiChat.getInferenceEngine(applicationContext).also {
                        engine = it
                    }
                    if (!modelFile.exists() || modelFile.length() < MIN_MODEL_BYTES) {
                        downloadModel()
                    }
                    withContext(Dispatchers.Main) {
                        statusPanel.text = "Werez AI\nЗагрузка модели в память телефона…"
                    }
                    inference.loadModel(modelFile.absolutePath)
                }

                isModelReady = true
                statusPanel.text = "Werez AI\nQwen 2.5 7B готова • работает локально"
                userInputEt.hint = "Напишите сообщение…"
                userInputEt.isEnabled = true
                userActionFab.setImageResource(R.drawable.outline_send_24)
                Toast.makeText(this@MainActivity, "Нейросеть загружена", Toast.LENGTH_SHORT).show()
            } catch (error: Exception) {
                Log.e(TAG, "Model initialization failed", error)
                statusPanel.text = "Ошибка загрузки модели\n" + (error.localizedMessage ?: error.javaClass.simpleName) + "\nНажмите кнопку, чтобы повторить."
                userInputEt.hint = "Модель пока не загружена"
                Toast.makeText(this@MainActivity, "Не удалось загрузить модель. Проверьте интернет и свободную память.", Toast.LENGTH_LONG).show()
            } finally {
                isLoadingModel = false
                userActionFab.isEnabled = true
            }
        }
    }

    private suspend fun downloadModel() = withContext(Dispatchers.IO) {
        val modelsDir = File(filesDir, "models")
        if (!modelsDir.exists() && !modelsDir.mkdirs()) error("Не удалось создать папку для модели")

        val available = StatFs(filesDir.absolutePath).availableBytes
        if (available < REQUIRED_FREE_SPACE) {
            error("Нужно не менее 5,2 ГБ свободного места. Сейчас доступно " + (available / 1_000_000_000) + " ГБ.")
        }

        val partial = File(modelsDir, MODEL_FILE_NAME + ".part")
        partial.delete()
        val connection = (URL(MODEL_URL).openConnection() as HttpURLConnection).apply {
            connectTimeout = 30_000
            readTimeout = 90_000
            instanceFollowRedirects = true
            setRequestProperty("User-Agent", "WerezAI-Android")
        }

        try {
            connection.connect()
            val response = connection.responseCode
            if (response != HttpURLConnection.HTTP_OK) error("Сервер модели ответил HTTP " + response)
            val total = connection.contentLengthLong
            if (total > 0 && total < MIN_MODEL_BYTES) error("Сервер вернул неполный файл модели")

            connection.inputStream.use { input ->
                FileOutputStream(partial).use { output ->
                    val buffer = ByteArray(1024 * 1024)
                    var downloaded = 0L
                    var lastUpdate = 0L
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        output.write(buffer, 0, count)
                        downloaded += count
                        if (downloaded - lastUpdate >= 32L * 1024L * 1024L) {
                            lastUpdate = downloaded
                            val progress = if (total > 0) " " + (downloaded * 100 / total) + "%" else ""
                            withContext(Dispatchers.Main) {
                                statusPanel.text = "Werez AI\nСкачивание нейросети…" + progress + "\n" + (downloaded / 1_000_000_000) + " ГБ получено"
                            }
                        }
                    }
                    output.fd.sync()
                    if (total > 0 && downloaded != total) error("Загрузка прервалась: получено " + downloaded + " из " + total + " байт")
                    if (downloaded < MIN_MODEL_BYTES) error("Файл модели слишком маленький или повреждён")
                }
            }

            val header = ByteArray(4)
            partial.inputStream().use { if (it.read(header) != 4) error("Пустой файл модели") }
            if (String(header, Charsets.US_ASCII) != "GGUF") error("Скачанный файл не является моделью GGUF")
            if (modelFile.exists()) modelFile.delete()
            if (!partial.renameTo(modelFile)) {
                partial.copyTo(modelFile, overwrite = true)
                partial.delete()
            }
        } catch (error: Exception) {
            partial.delete()
            throw error
        } finally {
            connection.disconnect()
        }
    }

    private fun handleUserInput() {
        val userMsg = userInputEt.text.toString().trim()
        if (userMsg.isEmpty()) {
            Toast.makeText(this, "Введите сообщение", Toast.LENGTH_SHORT).show()
            return
        }
        val inference = engine ?: return
        userInputEt.text = null
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false

        messages.add(Message(UUID.randomUUID().toString(), userMsg, true))
        lastAssistantMsg.clear()
        messages.add(Message(UUID.randomUUID().toString(), "", false))
        messageAdapter.notifyItemRangeInserted(messages.size - 2, 2)
        messagesRv.scrollToPosition(messages.size - 1)

        generationJob = lifecycleScope.launch(Dispatchers.Default) {
            try {
                inference.sendUserPrompt(userMsg)
                    .onCompletion {
                        withContext(Dispatchers.Main) {
                            userInputEt.isEnabled = true
                            userActionFab.isEnabled = true
                        }
                    }.collect { token ->
                        withContext(Dispatchers.Main) {
                            val last = messages.lastOrNull()
                            if (last != null && !last.isUser) {
                                messages[messages.lastIndex] = last.copy(content = lastAssistantMsg.append(token).toString())
                                messageAdapter.notifyItemChanged(messages.lastIndex)
                                messagesRv.scrollToPosition(messages.lastIndex)
                            }
                        }
                    }
            } catch (error: Exception) {
                Log.e(TAG, "Generation failed", error)
                withContext(Dispatchers.Main) {
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                    Toast.makeText(this@MainActivity, "Ошибка ответа: " + error.localizedMessage, Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onStop() {
        generationJob?.cancel()
        super.onStop()
    }

    override fun onDestroy() {
        engine?.destroy()
        engine = null
        super.onDestroy()
    }

    companion object {
        private const val TAG = "WerezAI"
        private const val MODEL_FILE_NAME = "Qwen2.5-7B-Instruct-abliterated-v2-Q4_K_M.gguf"
        private const val MODEL_URL = "https://huggingface.co/NuevaTechLLC/Qwen2.5-7B-Instruct-abliterated-v2-GGUF/resolve/main/big-Qwen2.5-7B-Instruct-Q4_K_M.gguf?download=true"
        private const val MIN_MODEL_BYTES = 4_000_000_000L
        private const val REQUIRED_FREE_SPACE = 5_200_000_000L
    }
}
'''
java.write_text(main_activity, encoding="utf-8")

layout.write_text(r'''<?xml version="1.0" encoding="utf-8"?>
<androidx.constraintlayout.widget.ConstraintLayout xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:app="http://schemas.android.com/apk/res-auto"
    xmlns:tools="http://schemas.android.com/tools"
    android:id="@+id/main"
    android:layout_width="match_parent"
    android:layout_height="match_parent">

    <LinearLayout
        android:layout_width="match_parent"
        android:layout_height="match_parent"
        android:orientation="vertical"
        android:paddingTop="12dp"
        android:paddingStart="8dp"
        android:paddingEnd="8dp"
        tools:context=".MainActivity">

        <TextView
            android:id="@+id/gguf"
            android:layout_width="match_parent"
            android:layout_height="96dp"
            android:layout_marginBottom="8dp"
            android:background="?attr/colorSurfaceVariant"
            android:gravity="center_vertical"
            android:maxLines="3"
            android:ellipsize="end"
            android:paddingHorizontal="20dp"
            android:paddingVertical="14dp"
            android:text="Werez AI&#10;Подготовка нейросети…"
            android:textColor="?attr/colorOnSurface"
            android:textSize="19sp"
            android:textStyle="bold" />

        <com.google.android.material.divider.MaterialDivider
            android:layout_width="match_parent"
            android:layout_height="2dp"
            android:layout_marginHorizontal="8dp" />

        <androidx.recyclerview.widget.RecyclerView
            android:id="@+id/messages"
            android:layout_width="match_parent"
            android:layout_height="0dp"
            android:layout_weight="1"
            android:fadeScrollbars="false"
            android:scrollbars="vertical"
            app:reverseLayout="true"
            tools:listitem="@layout/item_message_assistant" />

        <LinearLayout
            android:layout_width="match_parent"
            android:layout_height="wrap_content"
            android:gravity="center_vertical"
            android:orientation="horizontal"
            android:paddingStart="12dp"
            android:paddingEnd="4dp">

            <EditText
                android:id="@+id/user_input"
                android:enabled="false"
                android:layout_width="0dp"
                android:layout_weight="1"
                android:layout_height="wrap_content"
                android:minHeight="52dp"
                android:padding="10dp"
                android:singleLine="false"
                android:hint="Нейросеть загружается…"
                style="@style/TextAppearance.MaterialComponents.Body2" />

            <com.google.android.material.floatingactionbutton.FloatingActionButton
                android:id="@+id/fab"
                android:enabled="true"
                style="@style/Widget.Material3.FloatingActionButton.Primary"
                android:layout_width="wrap_content"
                android:layout_height="wrap_content"
                android:layout_margin="8dp"
                android:src="@drawable/outline_folder_open_24" />
        </LinearLayout>
    </LinearLayout>
</androidx.constraintlayout.widget.ConstraintLayout>
''', encoding="utf-8")

text = manifest.read_text(encoding="utf-8")
if "android.permission.INTERNET" not in text:
    text = text.replace(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android">',
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android">' + chr(10) + '    <uses-permission android:name="android.permission.INTERNET" />'
    )
manifest.write_text(text, encoding="utf-8")
print("Patched app sources in", root)
