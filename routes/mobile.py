"""
Mobile API endpoints for real-time camera inference and assistant chat.
"""
import os
import time
import uuid
import threading
from functools import wraps

import cv2
import numpy as np
from flask import Blueprint, jsonify, request, session, g, url_for

from config import UPLOAD_FOLDER, THRESHOLD_SLOPE, CALL_INTERVAL, DEFAULT_USER_SETTINGS
from models.database import verify_user, get_user_settings
from routes.main import set_current_active_user_id
from routes.video import model as yolo_model
from services.ai_provider import get_text_llm_config
from services.router_agent import RouterAgent
from utils.voice_utils import build_static_turn_text
import routes.chat as chat_routes

mobile_bp = Blueprint("mobile", __name__, url_prefix="/api/mobile")


TOKEN_TTL_SECONDS = 24 * 60 * 60
SESSION_TIMEOUT_SECONDS = 60
MAX_SESSION_FPS = 12
MAX_CONCURRENT_SESSIONS = 10
MIN_FRAME_INTERVAL_SECONDS = 1.0 / MAX_SESSION_FPS

_MOBILE_TOKENS = {}
_MOBILE_SESSIONS = {}
_MOBILE_STATE_LOCK = threading.Lock()


def _now() -> float:
    return time.time()


def _token_from_request() -> str:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.headers.get("X-Mobile-Token", "").strip()


def _cleanup_expired_tokens_and_sessions() -> None:
    now = _now()
    expired_tokens = []
    expired_sessions = []

    for token, token_state in _MOBILE_TOKENS.items():
        if token_state["expires_at"] < now:
            expired_tokens.append(token)

    for session_id, session_state in _MOBILE_SESSIONS.items():
        if now - session_state["last_active_at"] > SESSION_TIMEOUT_SECONDS:
            expired_sessions.append(session_id)

    for token in expired_tokens:
        _MOBILE_TOKENS.pop(token, None)

    for session_id in expired_sessions:
        _MOBILE_SESSIONS.pop(session_id, None)


def _mobile_auth_required(handler):
    @wraps(handler)
    def wrapper(*args, **kwargs):
        resolved_user_id = None
        with _MOBILE_STATE_LOCK:
            _cleanup_expired_tokens_and_sessions()

            # Prefer regular web-session auth when available.
            session_user_id = session.get("user_id")
            if session_user_id:
                resolved_user_id = session_user_id
            else:
                token = _token_from_request()
                if not token:
                    return jsonify({
                        "status": "error",
                        "message": "Authentication required"
                    }), 401

                token_state = _MOBILE_TOKENS.get(token)
                if not token_state:
                    return jsonify({
                        "status": "error",
                        "message": "Invalid token"
                    }), 401

                if token_state["expires_at"] < _now():
                    _MOBILE_TOKENS.pop(token, None)
                    return jsonify({
                        "status": "error",
                        "message": "Token expired"
                    }), 401

                token_state["last_seen_at"] = _now()
                resolved_user_id = token_state["user_id"]

        g.mobile_user_id = resolved_user_id
        return handler(*args, **kwargs)

    return wrapper


def _get_user_settings(user_id: int) -> dict:
    user_settings, _ = get_user_settings(user_id)
    if user_settings and isinstance(user_settings, dict):
        return user_settings
    return DEFAULT_USER_SETTINGS.copy()


def _decode_frame(frame_bytes: bytes):
    if not frame_bytes:
        return None
    np_frame = np.frombuffer(frame_bytes, dtype=np.uint8)
    return cv2.imdecode(np_frame, cv2.IMREAD_COLOR)


def _analyze_frame(frame):
    results = yolo_model(frame)
    centers = []
    boxes = []
    max_conf = 0.0

    for result in results:
        for box in result.boxes:
            x1, y1, x2, y2 = box.xyxy[0]
            conf = float(box.conf[0])
            cls = int(box.cls[0])
            center_x = float((x1 + x2) / 2)
            center_y = float((y1 + y2) / 2)
            centers.append((center_x, center_y))
            boxes.append({
                "x1": int(x1),
                "y1": int(y1),
                "x2": int(x2),
                "y2": int(y2),
                "class_id": cls,
                "confidence": conf
            })
            if conf > max_conf:
                max_conf = conf

    has_detection = len(boxes) > 0
    turn = "unknown"
    confidence = 0.0
    slope = None

    if len(centers) >= 2:
        ys = np.array([center[1] for center in centers])
        xs = np.array([center[0] for center in centers])
        slope, _ = np.polyfit(ys, xs, 1)

        if slope < -THRESHOLD_SLOPE:
            turn = "left"
            confidence = min(1.0, abs(float(slope)) / (THRESHOLD_SLOPE * 2.0))
        elif slope > THRESHOLD_SLOPE:
            turn = "right"
            confidence = min(1.0, abs(float(slope)) / (THRESHOLD_SLOPE * 2.0))
        else:
            turn = "straight"
            confidence = max(0.3, 1.0 - min(1.0, abs(float(slope)) / THRESHOLD_SLOPE))
    elif has_detection:
        turn = "straight"
        confidence = max(0.2, max_conf)

    return {
        "has_detection": has_detection,
        "turn": turn,
        "confidence": round(float(confidence), 4),
        "slope": slope,
        "boxes": boxes
    }


def _next_speech_text(turn: str, user_settings: dict, session_state: dict) -> str:
    now = _now()
    previous_turn = session_state.get("last_turn", "unknown")
    last_speak_at = session_state.get("last_speak_at", 0.0)

    if turn == "left":
        text = build_static_turn_text("left", user_settings)
    elif turn == "right":
        text = build_static_turn_text("right", user_settings)
    elif turn == "straight":
        text = "请沿盲道直行。"
    else:
        text = "暂未识别到连续盲道，请放慢速度并保持安全。"

    should_speak = (
        turn != previous_turn
        or (now - last_speak_at) >= CALL_INTERVAL
    )
    if not should_speak:
        return ""

    session_state["last_speak_at"] = now
    return text


def _save_debug_image(session_id: str, frame, boxes) -> str:
    debug_dir = os.path.join(UPLOAD_FOLDER, "mobile_debug")
    os.makedirs(debug_dir, exist_ok=True)
    debug_path = os.path.join(debug_dir, f"{session_id}.jpg")

    debug_frame = frame.copy()
    class_names = yolo_model.names
    for box in boxes:
        x1 = box["x1"]
        y1 = box["y1"]
        x2 = box["x2"]
        y2 = box["y2"]
        cls = box["class_id"]
        conf = box["confidence"]
        if isinstance(class_names, dict):
            class_name = class_names.get(cls, str(cls))
        elif isinstance(class_names, (list, tuple)) and 0 <= cls < len(class_names):
            class_name = str(class_names[cls])
        else:
            class_name = str(cls)
        label = f"{class_name}:{conf:.2f}"
        cv2.rectangle(debug_frame, (x1, y1), (x2, y2), (40, 200, 40), 2)
        cv2.putText(
            debug_frame,
            label,
            (x1, max(0, y1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (40, 200, 40),
            1
        )

    cv2.imwrite(debug_path, debug_frame)
    return url_for("mobile.get_debug_image", session_id=session_id, _external=False)


def _normalize_chat_response(raw_response):
    response_obj = raw_response
    status_code = 200
    if isinstance(raw_response, tuple):
        response_obj = raw_response[0]
        status_code = raw_response[1]
    payload = response_obj.get_json(silent=True) if hasattr(response_obj, "get_json") else {}
    payload = payload or {}
    return payload, status_code


@mobile_bp.route("/auth/login", methods=["POST"])
def mobile_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", "")).strip()

    if not username or not password:
        return jsonify({
            "status": "error",
            "message": "username and password are required"
        }), 400

    success, message, user_data = verify_user(username, password)
    if not success:
        return jsonify({
            "status": "error",
            "message": message or "login failed"
        }), 401

    # Also establish session, so web/session auth and mobile token auth both work.
    session["user_id"] = user_data["id"]
    session["username"] = user_data["username"]
    session["user_settings"] = {
        "gender": user_data["gender"],
        "name": user_data["name"],
        "age": user_data["age"],
        "voice_speed": user_data["voice_speed"],
        "voice_volume": user_data["voice_volume"],
        "user_mode": user_data["user_mode"],
        "encourage": user_data["encourage"]
    }
    set_current_active_user_id(user_data["id"])

    token = uuid.uuid4().hex
    now = _now()
    with _MOBILE_STATE_LOCK:
        _cleanup_expired_tokens_and_sessions()
        _MOBILE_TOKENS[token] = {
            "user_id": user_data["id"],
            "issued_at": now,
            "last_seen_at": now,
            "expires_at": now + TOKEN_TTL_SECONDS
        }

    return jsonify({
        "status": "success",
        "token": token,
        "expires_in": TOKEN_TTL_SECONDS,
        "user": {
            "id": user_data["id"],
            "username": user_data["username"]
        }
    })


@mobile_bp.route("/session/start", methods=["POST"])
@_mobile_auth_required
def start_mobile_session():
    user_id = g.mobile_user_id
    now = _now()
    with _MOBILE_STATE_LOCK:
        _cleanup_expired_tokens_and_sessions()
        if len(_MOBILE_SESSIONS) >= MAX_CONCURRENT_SESSIONS:
            return jsonify({
                "status": "error",
                "message": "Server is busy, too many active sessions"
            }), 429

        session_id = uuid.uuid4().hex
        _MOBILE_SESSIONS[session_id] = {
            "session_id": session_id,
            "user_id": user_id,
            "created_at": now,
            "last_active_at": now,
            "last_frame_at": 0.0,
            "last_speak_at": 0.0,
            "last_turn": "unknown",
            "frames_received": 0,
            "dropped_frames": 0
        }

    return jsonify({
        "status": "success",
        "session_id": session_id,
        "max_fps": MAX_SESSION_FPS,
        "timeout_seconds": SESSION_TIMEOUT_SECONDS
    })


@mobile_bp.route("/session/frame", methods=["POST"])
@_mobile_auth_required
def push_frame():
    user_id = g.mobile_user_id
    now = _now()

    session_id = request.form.get("session_id") or (request.get_json(silent=True) or {}).get("session_id")
    if not session_id:
        return jsonify({
            "status": "error",
            "message": "session_id is required"
        }), 400

    with _MOBILE_STATE_LOCK:
        _cleanup_expired_tokens_and_sessions()
        session_state = _MOBILE_SESSIONS.get(session_id)
        if not session_state:
            return jsonify({
                "status": "error",
                "message": "session not found or expired"
            }), 404
        if session_state["user_id"] != user_id:
            return jsonify({
                "status": "error",
                "message": "session does not belong to current user"
            }), 403

        elapsed = now - session_state["last_frame_at"]
        if elapsed < MIN_FRAME_INTERVAL_SECONDS:
            session_state["dropped_frames"] += 1
            return jsonify({
                "status": "error",
                "message": "frame rate is too high",
                "retry_after_ms": int((MIN_FRAME_INTERVAL_SECONDS - elapsed) * 1000)
            }), 429

        session_state["last_frame_at"] = now
        session_state["last_active_at"] = now
        session_state["frames_received"] += 1

    if "frame" not in request.files:
        return jsonify({
            "status": "error",
            "message": "frame file is required"
        }), 400

    frame_file = request.files["frame"]
    frame = _decode_frame(frame_file.read())
    if frame is None:
        return jsonify({
            "status": "error",
            "message": "invalid jpeg frame"
        }), 400

    t0 = _now()
    analysis = _analyze_frame(frame)
    inference_ms = int((_now() - t0) * 1000)

    user_settings = _get_user_settings(user_id)
    with _MOBILE_STATE_LOCK:
        session_state = _MOBILE_SESSIONS.get(session_id)
        if not session_state:
            return jsonify({
                "status": "error",
                "message": "session not found or expired"
            }), 404
        speak_text = _next_speech_text(analysis["turn"], user_settings, session_state)
        session_state["last_turn"] = analysis["turn"]
        session_state["last_active_at"] = _now()

    debug_image_url = None
    need_debug = str(request.form.get("debug", "0")).strip().lower() in {"1", "true", "yes"}
    if need_debug:
        debug_image_url = _save_debug_image(session_id, frame, analysis["boxes"])

    response_payload = {
        "status": "success",
        "session_id": session_id,
        "timestamp": int(_now() * 1000),
        "has_detection": analysis["has_detection"],
        "turn": analysis["turn"],
        "confidence": analysis["confidence"],
        "speak_text": speak_text,
        "inference_ms": inference_ms
    }
    if debug_image_url:
        response_payload["debug_image_url"] = debug_image_url

    return jsonify(response_payload)


@mobile_bp.route("/session/debug/<session_id>", methods=["GET"])
@_mobile_auth_required
def get_debug_image(session_id):
    user_id = g.mobile_user_id
    with _MOBILE_STATE_LOCK:
        session_state = _MOBILE_SESSIONS.get(session_id)
        if not session_state:
            return jsonify({
                "status": "error",
                "message": "session not found or expired"
            }), 404
        if session_state["user_id"] != user_id:
            return jsonify({
                "status": "error",
                "message": "session does not belong to current user"
            }), 403

    debug_path = os.path.join(UPLOAD_FOLDER, "mobile_debug", f"{session_id}.jpg")
    if not os.path.exists(debug_path):
        return jsonify({
            "status": "error",
            "message": "debug image not found"
        }), 404
    with open(debug_path, "rb") as image_file:
        image_bytes = image_file.read()
    return image_bytes, 200, {"Content-Type": "image/jpeg"}


@mobile_bp.route("/session/stop", methods=["POST"])
@_mobile_auth_required
def stop_mobile_session():
    user_id = g.mobile_user_id
    data = request.get_json(silent=True) or {}
    session_id = str(data.get("session_id", "")).strip()
    if not session_id:
        return jsonify({
            "status": "error",
            "message": "session_id is required"
        }), 400

    with _MOBILE_STATE_LOCK:
        session_state = _MOBILE_SESSIONS.get(session_id)
        if not session_state:
            return jsonify({
                "status": "error",
                "message": "session not found or expired"
            }), 404
        if session_state["user_id"] != user_id:
            return jsonify({
                "status": "error",
                "message": "session does not belong to current user"
            }), 403
        _MOBILE_SESSIONS.pop(session_id, None)

    return jsonify({
        "status": "success",
        "session_id": session_id
    })


@mobile_bp.route("/assistant/chat", methods=["POST"])
@_mobile_auth_required
def mobile_assistant_chat():
    user_id = g.mobile_user_id
    set_current_active_user_id(user_id)
    session["user_id"] = user_id
    session["user_settings"] = _get_user_settings(user_id)

    data = request.get_json(silent=True) or {}
    user_message = str(data.get("message", "")).strip()
    chat_history = data.get("chat_history", []) or []
    user_location = data.get("user_location")

    if not user_message:
        return jsonify({
            "status": "error",
            "message": "message is required"
        }), 400

    text_cfg = get_text_llm_config(user_id)
    router = RouterAgent(text_cfg["api_key"], text_cfg["base_url"], text_cfg["model"])
    route_result = router.classify_intent(user_message, chat_history)

    if not route_result.get("success"):
        raw_response = chat_routes._handle_chat(user_message, chat_history, user_id)
    else:
        intent = route_result.get("intent")
        extracted_info = route_result.get("extracted_info", {}) or {}
        if intent == "settings":
            raw_response = chat_routes._handle_settings(
                user_message, user_id, chat_history, text_cfg
            )
        elif intent == "map":
            raw_response = chat_routes._handle_map(
                user_message, user_location, chat_history, user_id, text_cfg
            )
        elif intent == "message":
            raw_response = chat_routes._handle_message(
                user_message, extracted_info, user_id
            )
        else:
            raw_response = chat_routes._handle_chat(user_message, chat_history, user_id)

    payload, status_code = _normalize_chat_response(raw_response)
    reply_text = str(payload.get("content") or payload.get("message") or "").strip()
    response_body = {
        "status": payload.get("status", "success"),
        "reply_text": reply_text,
        "speak_text": reply_text
    }
    intent_value = payload.get("intent")
    if intent_value:
        response_body["intent"] = intent_value

    return jsonify(response_body), status_code
