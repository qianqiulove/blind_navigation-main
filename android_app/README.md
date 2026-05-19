# Android Mobile Client (MVP)

This folder contains a native Android MVP client for:

- real-time camera frame upload and tactile paving detection
- turn prompt playback via Android TTS
- assistant chat via `/api/mobile/assistant/chat`

## Quick Start

1. Open `android_app/` with Android Studio (Hedgehog or newer).
2. Let Gradle sync.
3. Run on a real Android device (recommended) or emulator.
4. Input your backend URL (for emulator use `http://10.0.2.2:5000`, for real device use your LAN IP).
5. Login using your existing project account.
6. Click `Start` to begin real-time recognition.

## Current Scope

- Uses CameraX + JPEG frame upload (`8-12 FPS` target).
- Uses `/api/mobile/auth/login` and bearer token auth.
- Uses `/api/mobile/session/start`, `/api/mobile/session/frame`, `/api/mobile/session/stop`.
- Uses `/api/mobile/assistant/chat` for assistant replies.

## Notes

- This MVP keeps STT outside the app-side pipeline. The current assistant input is text + TTS output.
- If you need app-side microphone capture + `/speech_to_text` integration, it can be added as the next step.
