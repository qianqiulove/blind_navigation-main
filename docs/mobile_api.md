# Mobile API (Server-side Inference)

## Auth

### `POST /api/mobile/auth/login`

Request JSON:

```json
{
  "username": "demo",
  "password": "demo_password"
}
```

Response JSON:

```json
{
  "status": "success",
  "token": "xxxxxxxx",
  "expires_in": 86400,
  "user": {
    "id": 1,
    "username": "demo"
  }
}
```

Use token in headers:

```text
Authorization: Bearer <token>
```

## Realtime Session

### `POST /api/mobile/session/start`

Response:

```json
{
  "status": "success",
  "session_id": "xxxxxxxx",
  "max_fps": 12,
  "timeout_seconds": 60
}
```

### `POST /api/mobile/session/frame`

Multipart form-data:

- `session_id` (text)
- `frame` (JPEG file)
- `debug` (optional: `1|true|yes`)

Response:

```json
{
  "status": "success",
  "session_id": "xxxxxxxx",
  "timestamp": 1710000000000,
  "has_detection": true,
  "turn": "left",
  "confidence": 0.81,
  "speak_text": "请向左转...",
  "debug_image_url": "/api/mobile/session/debug/xxxxxxxx",
  "inference_ms": 66
}
```

`turn` values:

- `left`
- `right`
- `straight`
- `unknown`

### `POST /api/mobile/session/stop`

Request JSON:

```json
{
  "session_id": "xxxxxxxx"
}
```

## Assistant

### `POST /api/mobile/assistant/chat`

Request JSON:

```json
{
  "message": "帮我规划从A到B的步行路线",
  "chat_history": []
}
```

Response JSON:

```json
{
  "status": "success",
  "reply_text": "...",
  "intent": "map",
  "speak_text": "..."
}
```
