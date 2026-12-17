from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

BASE_DIR = Path(__file__).resolve().parent
PROVIDER_BASE = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
KEY_PATH = Path(os.environ.get("ATLAS_AI_JSON", str(BASE_DIR / "atlas-ai.json")))
KEYS_ENV = os.environ.get("ATLAS_AI_KEYS", "").strip()

MODELS = {
    "standart": os.environ.get("GEMINI_MODEL_STANDART", "gemini-3.6-flash"),
    "lite": os.environ.get("GEMINI_MODEL_LITE", "gemini-3.5-flash-lite"),
    "tts": os.environ.get("GEMINI_MODEL_TTS", "gemini-2.5-flash-preview-tts"),
}
DEFAULT_MODEL = "standart"
FALLBACK_MODEL = "lite"

KEYS_MAX = 5
COOLDOWN_MIN = 60
COOLDOWN_MAX = 86400
QUOTA_COOLDOWN = 3600
RATE_COOLDOWN = 60

_lock = threading.Lock()

# Anahtar dosyası yazılamıyorsa (salt okunur bulut diski) soğutma burada tutulur.
_mem_cooldowns: Dict[str, Dict[str, int]] = {}


def _valid_key(key: Any) -> bool:
    return isinstance(key, str) and 20 <= len(key) <= 200


def key_id(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _load_raw() -> Dict[str, Any]:
    if KEYS_ENV:
        try:
            data = json.loads(KEYS_ENV)
        except json.JSONDecodeError:
            return {"keys": []}
        return data if isinstance(data, dict) else {"keys": []}
    try:
        data = json.loads(KEY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"keys": []}
    return data if isinstance(data, dict) else {"keys": []}


def _read_store() -> Dict[str, Any]:
    data = _load_raw()
    entries = []
    for item in data.get("keys") if isinstance(data.get("keys"), list) else []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        if not _valid_key(key):
            continue
        cooldowns = {}
        raw_cd = item.get("cooldowns")
        if isinstance(raw_cd, dict):
            for model_key in MODELS:
                ts = _int(raw_cd.get(model_key))
                if ts:
                    cooldowns[model_key] = ts
        entries.append({
            "key": key,
            "label": str(item.get("label") or "").strip()[:60],
            "addedAt": _int(item.get("addedAt")),
            "lastUsedAt": _int(item.get("lastUsedAt")),
            "lastError": str(item.get("lastError") or "")[:200],
            "cooldowns": cooldowns,
        })
    if not entries:
        legacy = str(data.get("key") or "").strip()
        if _valid_key(legacy):
            entries.append({
                "key": legacy,
                "label": "Anahtar 1",
                "addedAt": _int(data.get("updated_at")),
                "lastUsedAt": 0,
                "lastError": "",
                "cooldowns": {},
            })
    for entry in entries:
        extra = _mem_cooldowns.get(key_id(entry["key"]))
        if not extra:
            continue
        cooldowns = entry.setdefault("cooldowns", {})
        for model_key, until in extra.items():
            if _int(cooldowns.get(model_key)) < until:
                cooldowns[model_key] = until
    return {"keys": entries[:KEYS_MAX]}


def _write_store(entries: List[Dict[str, Any]]) -> None:
    for entry in entries:
        cooldowns = entry.get("cooldowns") or {}
        if cooldowns:
            _mem_cooldowns[key_id(entry["key"])] = {
                model_key: _int(until) for model_key, until in cooldowns.items() if _int(until)
            }
    if KEYS_ENV:
        return
    try:
        if not entries:
            KEY_PATH.unlink(missing_ok=True)
            return
        data = {"keys": entries[:KEYS_MAX], "updated_at": int(time.time())}
        tmp = KEY_PATH.with_suffix(KEY_PATH.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, KEY_PATH)
    except OSError:
        pass


def has_keys() -> bool:
    return bool(_read_store()["keys"])


def key_count() -> int:
    return len(_read_store()["keys"])


def _cooling(entry: Dict[str, Any], model_key: str, now: int) -> bool:
    return _int((entry.get("cooldowns") or {}).get(model_key)) > now


def _pick(model_key: str) -> str:
    with _lock:
        store = _read_store()
        now = int(time.time())
        usable = [e for e in store["keys"] if not _cooling(e, model_key, now)]
        if not usable:
            return ""
        usable.sort(key=lambda e: (_int(e.get("lastUsedAt")), _int(e.get("addedAt"))))
        chosen = usable[0]
        chosen["lastUsedAt"] = now
        _write_store(store["keys"])
        return chosen["key"]


def _mark_cooldown(key: str, model_key: str, seconds: int, error: str = "") -> None:
    seconds = max(COOLDOWN_MIN, min(COOLDOWN_MAX, _int(seconds) or 0))
    with _lock:
        store = _read_store()
        now = int(time.time())
        changed = False
        for entry in store["keys"]:
            if entry["key"] != key:
                continue
            entry.setdefault("cooldowns", {})[model_key] = now + seconds
            entry["lastUsedAt"] = now
            if error:
                entry["lastError"] = str(error)[:200]
            changed = True
        if changed:
            _write_store(store["keys"])


def _mark_ok(key: str) -> None:
    with _lock:
        store = _read_store()
        now = int(time.time())
        changed = False
        for entry in store["keys"]:
            if entry["key"] != key:
                continue
            entry["lastUsedAt"] = now
            entry["lastError"] = ""
            changed = True
        if changed:
            _write_store(store["keys"])


def quota_is_daily(payload: Dict[str, Any]) -> bool:
    error = (payload or {}).get("error") or {}
    if not isinstance(error, dict):
        return False
    parts: List[str] = [str(error.get("status") or ""), str(error.get("message") or "")]
    for detail in error.get("details") if isinstance(error.get("details"), list) else []:
        if not isinstance(detail, dict):
            continue
        parts.append(str(detail.get("quotaId") or ""))
        parts.append(str(detail.get("quotaMetric") or ""))
        for violation in detail.get("violations") if isinstance(detail.get("violations"), list) else []:
            if isinstance(violation, dict):
                parts.append(str(violation.get("quotaId") or ""))
                parts.append(str(violation.get("quotaMetric") or ""))
    blob = re.sub(r"[\s_-]+", "", " ".join(p for p in parts if p).lower())
    return "perday" in blob or "daily" in blob


def retry_seconds(payload: Dict[str, Any]) -> int:
    error = (payload or {}).get("error") or {}
    if isinstance(error, dict):
        for detail in error.get("details") if isinstance(error.get("details"), list) else []:
            if not isinstance(detail, dict):
                continue
            delay = detail.get("retryDelay")
            if isinstance(delay, str) and delay.endswith("s"):
                try:
                    return max(RATE_COOLDOWN, int(float(delay[:-1])))
                except ValueError:
                    pass
    return QUOTA_COOLDOWN if quota_is_daily(payload) else RATE_COOLDOWN


def _post_model(
    model_key: str, payload: Dict[str, Any], timeout: float, cool_on_quota: bool = True
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], int]:
    endpoint = "{}/models/{}:generateContent".format(PROVIDER_BASE, MODELS[model_key])
    tried = set()
    last_payload: Optional[Dict[str, Any]] = None
    last_status = 0
    for _ in range(KEYS_MAX):
        key = _pick(model_key)
        if not key or key in tried:
            break
        tried.add(key)
        try:
            with httpx.Client(timeout=timeout) as client:
                res = client.post(
                    endpoint,
                    headers={"Content-Type": "application/json", "x-goog-api-key": key},
                    json=payload,
                )
        except httpx.HTTPError:
            last_payload = {"error": {"message": "Atlas/Gemini servisine ulaşılamadı."}}
            last_status = 502
            continue
        if res.status_code == 200:
            _mark_ok(key)
            try:
                return res.json(), None, 200
            except ValueError:
                return None, {"error": {"message": "Model yanıtı çözümlenemedi."}}, 502
        try:
            parsed = res.json()
        except ValueError:
            parsed = {"error": {"message": res.text[:300] or "İstek reddedildi."}}
        message = ((parsed or {}).get("error") or {}).get("message") or ""
        last_payload, last_status = parsed, res.status_code
        if res.status_code == 429:
            if cool_on_quota:
                _mark_cooldown(key, model_key, retry_seconds(parsed), message)
            continue
        if res.status_code in (401, 403):
            _mark_cooldown(key, model_key, 3600, message)
            continue
        if res.status_code >= 500:
            continue
        return None, parsed, res.status_code
    if last_payload is None:
        last_payload = {"error": {"message": "Model kotası geçici olarak dolu."}}
        last_status = 429
    return None, last_payload, last_status or 502


def generate(
    payload: Dict[str, Any],
    model_key: str = DEFAULT_MODEL,
    timeout: float = 60.0,
    cool_on_quota: bool = True,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], int, str]:
    """Atlas akışı: seçilen model önce, 429/503 veya boş havuzda diğer model yedek."""
    order = [FALLBACK_MODEL, DEFAULT_MODEL] if model_key == FALLBACK_MODEL else [model_key, FALLBACK_MODEL]
    last_payload: Optional[Dict[str, Any]] = None
    last_status = 0
    used = model_key
    for candidate in order:
        used = candidate
        data, failure, status = _post_model(candidate, payload, timeout, cool_on_quota)
        if data is not None:
            return data, None, status, candidate
        last_payload, last_status = failure, status
        if status not in (429, 503):
            break
    return None, last_payload, last_status, used


def generate_tts(payload: Dict[str, Any], timeout: float = 90.0) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], int]:
    """Ses modeli için anahtar havuzunu sırayla dener; 429'da anahtarı soğutur."""
    return _post_model("tts", payload, timeout)


def extract_text(data: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    candidates = data.get("candidates") if isinstance(data, dict) else None
    first = candidates[0] if isinstance(candidates, list) and candidates else {}
    if not isinstance(first, dict):
        return "", None
    content = first.get("content") or {}
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return "", first.get("finishReason")
    out = []
    for part in parts:
        if not isinstance(part, dict) or part.get("thought"):
            continue
        text = part.get("text")
        if isinstance(text, str):
            out.append(text)
    return "".join(out), first.get("finishReason")


def generate_payload(
    system_text: str,
    parts: List[Dict[str, Any]],
    json_mode: bool = True,
    max_tokens: int = 2048,
    history: Optional[List[Dict[str, str]]] = None,
    search: bool = False,
) -> Dict[str, Any]:
    config: Dict[str, Any] = {
        "temperature": 0.35,
        "topP": 0.95,
        "topK": 40,
        "maxOutputTokens": max_tokens,
    }
    if json_mode:
        config["responseMimeType"] = "application/json"
    contents: List[Dict[str, Any]] = []
    for turn in history or []:
        role = str(turn.get("role") or "").strip().lower()
        text = str(turn.get("text") or "").strip()
        if role not in ("user", "model") or not text:
            continue
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].append({"text": text})
        else:
            contents.append({"role": role, "parts": [{"text": text}]})
    while contents and contents[0]["role"] != "user":
        contents.pop(0)
    if contents and contents[-1]["role"] == "user":
        contents[-1]["parts"].extend(parts)
    else:
        contents.append({"role": "user", "parts": parts})
    payload: Dict[str, Any] = {
        "system_instruction": {"parts": [{"text": system_text}]},
        "contents": contents,
        "generationConfig": config,
        "safetySettings": [
            {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_ONLY_HIGH"},
            {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_ONLY_HIGH"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_ONLY_HIGH"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"},
        ],
    }
    if search:
        payload["tools"] = [{"google_search": {}}]
    return payload
