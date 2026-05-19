package com.ariadne.mobile.network

data class MobileLoginRequest(
    val username: String,
    val password: String
)

data class MobileLoginResponse(
    val status: String,
    val token: String? = null,
    val expires_in: Int? = null,
    val message: String? = null
)

data class StartSessionResponse(
    val status: String,
    val session_id: String? = null,
    val message: String? = null
)

data class FrameResponse(
    val status: String,
    val session_id: String? = null,
    val timestamp: Long? = null,
    val has_detection: Boolean? = null,
    val turn: String? = null,
    val confidence: Double? = null,
    val speak_text: String? = null,
    val debug_image_url: String? = null,
    val message: String? = null
)

data class StopSessionRequest(
    val session_id: String
)

data class AssistantChatRequest(
    val message: String,
    val chat_history: List<Map<String, String>> = emptyList()
)

data class AssistantChatResponse(
    val status: String,
    val reply_text: String? = null,
    val intent: String? = null,
    val speak_text: String? = null,
    val message: String? = null
)
