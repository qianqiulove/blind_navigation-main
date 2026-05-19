package com.ariadne.mobile.network

import okhttp3.MultipartBody
import okhttp3.RequestBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.Header
import retrofit2.http.Multipart
import retrofit2.http.POST
import retrofit2.http.Part

interface MobileApi {
    @POST("/api/mobile/auth/login")
    suspend fun login(@Body request: MobileLoginRequest): Response<MobileLoginResponse>

    @POST("/api/mobile/session/start")
    suspend fun startSession(@Header("Authorization") bearerToken: String): Response<StartSessionResponse>

    @Multipart
    @POST("/api/mobile/session/frame")
    suspend fun uploadFrame(
        @Header("Authorization") bearerToken: String,
        @Part("session_id") sessionId: RequestBody,
        @Part frame: MultipartBody.Part
    ): Response<FrameResponse>

    @POST("/api/mobile/session/stop")
    suspend fun stopSession(
        @Header("Authorization") bearerToken: String,
        @Body request: StopSessionRequest
    ): Response<StartSessionResponse>

    @POST("/api/mobile/assistant/chat")
    suspend fun assistantChat(
        @Header("Authorization") bearerToken: String,
        @Body request: AssistantChatRequest
    ): Response<AssistantChatResponse>
}
