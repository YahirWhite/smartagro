"""AgroAlerta: evaluation deterministic; optional LLM writes farmer-facing summaries."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

LIMITS = {
    "temperature_c": (-10, 50),
    "humidity_rh": (0, 100),
    "soil_moisture_pct": (0, 100),
    "soil_temperature_c": (-10, 60),
}

ALLOWED_OLLAMA_URLS = {
    "http://127.0.0.1:11434/api/chat",
    "http://localhost:11434/api/chat",
}

_PROFILES_PATH = Path(__file__).resolve().parent / "crop_profiles.json"


def _configure_logger() -> logging.Logger:
    lg = logging.getLogger("agroalerta")
    if not lg.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        lg.addHandler(handler)
    level_name = os.getenv("AGRO_LOG_LEVEL", "INFO").upper()
    lg.setLevel(getattr(logging, level_name, logging.INFO))
    return lg


logger = _configure_logger()

_MAX_CONCURRENCY = max(1, min(int(os.getenv("OLLAMA_MAX_CONCURRENCY", "2")), 16))
_OLLAMA_SEMAPHORE = threading.BoundedSemaphore(_MAX_CONCURRENCY)


@lru_cache(maxsize=1)
def load_crop_profiles() -> dict:
    if _PROFILES_PATH.is_file():
        data = json.loads(_PROFILES_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "demo" in data:
            return data
    return {
        "demo": {
            "label": "demo",
            "description": "Umbrales generales de demostración (requieren calibración en campo)",
            "soil_moisture_min_pct": 25.0,
            "soil_moisture_max_pct": 85.0,
            "temperature_min_c": 2.0,
            "temperature_max_c": 35.0,
            "humidity_max_rh": 90.0,
        }
    }


def resolve_profile(profile_name: str | None = None) -> tuple[str, dict]:
    profiles = load_crop_profiles()
    key = (profile_name or os.getenv("AGRO_DEFAULT_PROFILE", "demo") or "demo").strip()
    if key not in profiles:
        valid_keys = ", ".join(sorted(profiles.keys()))
        raise ValueError(f"crop_profile no reconocido: '{key}'. Perfiles válidos: {valid_keys}")
    return key, profiles[key]


def validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("Se requiere un objeto JSON")
    for key in ("device_id", "parcel_id"):
        if not isinstance(payload.get(key), str) or not 1 <= len(payload[key]) <= 80:
            raise ValueError(f"{key} inválido")
    if "crop_profile" in payload and payload["crop_profile"] is not None:
        if not isinstance(payload["crop_profile"], str):
            raise ValueError("crop_profile debe ser texto")
        resolve_profile(payload["crop_profile"])
    measurements = payload.get("measurements")
    if not isinstance(measurements, dict):
        raise ValueError("measurements debe ser objeto")
    valid = {}
    for key, value in measurements.items():
        if key not in LIMITS:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not float("-inf") < value < float("inf"):
            raise ValueError(f"Lectura inválida: {key}")
        low, high = LIMITS[key]
        if not low <= value <= high:
            raise ValueError(f"{key} fuera de rango físico de validación")
        valid[key] = float(value)
    if not valid:
        raise ValueError("Se requiere al menos una lectura reconocida")
    return valid


def evaluate(measurements, profile_name: str | None = None):
    prof_key, prof = resolve_profile(profile_name)
    tag = "demo" if prof_key == "demo" else prof["label"]
    alerts = []

    def add(code, severity, metric, value, threshold, title, evidence, action):
        alerts.append(
            dict(
                code=code,
                severity=severity,
                metric=metric,
                value=value,
                threshold=threshold,
                title=title,
                evidence=evidence,
                recommendation=action,
            )
        )

    if "soil_moisture_pct" in measurements:
        v = measurements["soil_moisture_pct"]
        sm_min = float(prof["soil_moisture_min_pct"])
        sm_max = float(prof["soil_moisture_max_pct"])
        if v < sm_min:
            add(
                "SOIL_DRY",
                "high",
                "soil_moisture_pct",
                v,
                f"<{sm_min:g} % ({tag})",
                "Lectura baja de humedad del suelo",
                f"Lectura reportada: {v:g} %. Umbral ({tag}): {sm_min:g} %.",
                "Revisar la sonda y contrastar con inspección del suelo antes de decidir riego.",
            )
        elif v > sm_max:
            add(
                "SOIL_WET",
                "medium",
                "soil_moisture_pct",
                v,
                f">{sm_max:g} % ({tag})",
                "Lectura alta de humedad del suelo",
                f"Lectura reportada: {v:g} %. Umbral ({tag}): {sm_max:g} %.",
                "Comprobar drenaje y confirmar el dato con otra medición.",
            )

    if "temperature_c" in measurements:
        v = measurements["temperature_c"]
        t_max = float(prof["temperature_max_c"])
        t_min = float(prof.get("temperature_min_c", 2.0))
        if v > t_max:
            add(
                "AIR_HOT",
                "medium",
                "temperature_c",
                v,
                f">{t_max:g} °C ({tag})",
                "Temperatura ambiental elevada",
                f"Lectura: {v:g} °C. Umbral ({tag}): {t_max:g} °C.",
                "Verificar hora, ubicación y condiciones antes de intervenir.",
            )
        elif v < t_min:
            add(
                "AIR_COLD",
                "high",
                "temperature_c",
                v,
                f"<{t_min:g} °C ({tag})",
                "Temperatura ambiental baja",
                f"Lectura: {v:g} °C. Umbral ({tag}): {t_min:g} °C.",
                "Verificar exposición a enfriamiento o posible riesgo térmico en campo.",
            )

    if "humidity_rh" in measurements:
        v = measurements["humidity_rh"]
        rh_max = float(prof["humidity_max_rh"])
        if v > rh_max:
            add(
                "AIR_HUMID",
                "low",
                "humidity_rh",
                v,
                f">{rh_max:g} % HR ({tag})",
                "Humedad relativa ambiental alta",
                f"Lectura: {v:g} % HR. Umbral ({tag}): {rh_max:g} %.",
                "Mantener observación; esta lectura aislada no demuestra enfermedad.",
            )

    return alerts


def fallback_message(alerts, measurements):
    if not alerts:
        values = ", ".join(f"{k}: {v:g}" for k, v in measurements.items())
        return (
            f"Sin alertas según umbrales configurados. Últimas lecturas: {values}. "
            "Los umbrales deben calibrarse para el cultivo."
        )
    return " ".join(f'{a["title"]}: {a["evidence"]} {a["recommendation"]}' for a in alerts)


_FORBIDDEN_PATTERNS = (
    re.compile(r"\b(aplique|aplicar|roc[ií]e|rociar|fumigue|fumigar)\b.{0,30}\b(fungicida|pesticida|insecticida|herbicida|agroqu[ií]mico)\b", re.IGNORECASE),
    re.compile(r"\b(active|activar|encienda|encender|abra|abrir)\b.{0,25}\b(v[aá]lvula|bomba|riego\s+autom[aá]tico|actuador)\b", re.IGNORECASE),
    re.compile(r"\bdiagn[oó]stico\s+confirmado\b", re.IGNORECASE),
)

_FALSE_ALARM_PATTERNS = re.compile(
    r"(?<!sin\s)(?<!no\s)(?<!ning[uú]n\s)\b(emergencia|peligro\s+inminente|estr[eé]s\s+severo|riesgo\s+cr[ií]tico)\b",
    re.IGNORECASE,
)

_UNIT_NUMBER_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*(%|°\s*C\b)", re.IGNORECASE)


def _extract_reference_numbers(obj, out: set[float]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, str):
        for m in re.finditer(r"-?\d+(?:[.,]\d+)?", obj):
            try:
                out.add(float(m.group(0).replace(",", ".")))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            _extract_reference_numbers(v, out)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _extract_reference_numbers(item, out)


def validate_llm_output(msg: str, measurements, alerts, profile: dict | None = None) -> tuple[bool, str]:
    """Deterministic post-LLM guardrail against hallucinations, false positives, and policy violations."""
    text = msg.strip()
    if not 1 <= len(text) <= 1600:
        return False, "invalid_length"

    for pat in _FORBIDDEN_PATTERNS:
        if pat.search(text):
            return False, "policy_forbidden_recommendation"

    if not alerts and _FALSE_ALARM_PATTERNS.search(text):
        return False, "false_positive_alarm_without_alerts"

    ref_nums: set[float] = set()
    _extract_reference_numbers(measurements, ref_nums)
    _extract_reference_numbers(alerts, ref_nums)
    if profile:
        _extract_reference_numbers(profile, ref_nums)

    base_list = list(ref_nums)
    for i, a in enumerate(base_list):
        for b in base_list[i + 1 :]:
            ref_nums.add(abs(a - b))

    if ref_nums:
        for match in _UNIT_NUMBER_RE.finditer(text):
            cited = float(match.group(1).replace(",", "."))
            if not any(abs(cited - ref) <= 1.0 for ref in ref_nums):
                return False, f"ungrounded_metric_value:{cited}"

    return True, "ok"


def _parse_llm_json(raw: str) -> dict:
    cleaned = raw.strip()
    if cleaned.startswith("<think>"):
        cleaned = re.sub(r"^<think>.*?</think>\s*", "", cleaned, flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    return json.loads(cleaned)


def ollama_explanation(alerts, measurements, profile_name: str | None = None):
    """Pide a Ollama una interpretación prudente; None activa respaldo determinista."""
    if os.getenv("USE_OLLAMA", "false").strip().lower() != "true":
        logger.debug("LLM desactivado (USE_OLLAMA != true)")
        return None

    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    if url not in ALLOWED_OLLAMA_URLS:
        logger.error("URL de Ollama no local bloqueada: %s", url)
        return None

    prof_key, prof = resolve_profile(profile_name)
    queue_timeout = max(1.0, min(float(os.getenv("OLLAMA_QUEUE_TIMEOUT", "15")), 120.0))
    if not _OLLAMA_SEMAPHORE.acquire(timeout=queue_timeout):
        logger.warning("Cola de concurrencia LLM saturada (>%.1fs); usando fallback", queue_timeout)
        return None

    try:
        model_name = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
        system = (
            "Eres AgroAlerta AI, asistente de análisis agronómico. "
            "Responde EXCLUSIVAMENTE en español y en JSON con una única clave \"message\" (string). "
            "Analiza conjuntamente las mediciones, el perfil de cultivo y las alertas proporcionadas: "
            "relaciona variables entre sí (por ejemplo humedad de suelo vs. temperatura o discrepancias entre nodos), "
            "explica el riesgo potencial y prioriza verificaciones físicas en campo. "
            "NO inventes datos, enfermedades, plagas, clima ni tratamientos químicos. "
            "NO modifiques umbrales ni severidades y NO ordenes activar riego ni actuadores. "
            "Mantén una extensión clara y directa de 60 a 120 palabras."
        )
        schema = {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
            "additionalProperties": False,
        }
        user_context = {
            "crop_profile": {
                "id": prof_key,
                "label": prof["label"],
                "description": prof.get("description", ""),
            },
            "measurements": measurements,
            "alerts": alerts,
        }
        options = {
            "temperature": float(os.getenv("OLLAMA_TEMPERATURE", "0.05")),
            "top_p": float(os.getenv("OLLAMA_TOP_P", "0.85")),
            "repeat_penalty": float(os.getenv("OLLAMA_REPEAT_PENALTY", "1.1")),
            "num_predict": max(64, min(int(os.getenv("OLLAMA_NUM_PREDICT", "280")), 1024)),
            "num_ctx": max(1024, min(int(os.getenv("OLLAMA_NUM_CTX", "2048")), 8192)),
            "num_batch": max(64, min(int(os.getenv("OLLAMA_NUM_BATCH", "256")), 1024)),
            "num_thread": max(1, min(int(os.getenv("OLLAMA_NUM_THREAD", "8")), 32)),
        }
        num_gpu_env = os.getenv("OLLAMA_NUM_GPU", "").strip()
        if num_gpu_env:
            options["num_gpu"] = int(num_gpu_env)

        body = json.dumps(
            {
                "model": model_name,
                "stream": False,
                "think": False,
                "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "15m"),
                "format": schema,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(user_context, ensure_ascii=False)},
                ],
                "options": options,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        timeout = max(10, min(int(os.getenv("OLLAMA_TIMEOUT", "150")), 600))
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        t0 = time.monotonic()
        logger.info("Solicitando Ollama modelo=%s perfil=%s bytes=%d timeout=%ds", model_name, prof_key, len(body), timeout)

        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.load(resp)

        elapsed = time.monotonic() - t0
        if result.get("error"):
            raise ValueError(str(result["error"])[:500])

        raw = (result.get("message") or {}).get("content") or ""
        if not raw.strip():
            logger.warning(
                "Respuesta vacía de Ollama; done_reason=%s eval_count=%s t=%.2fs",
                result.get("done_reason"),
                result.get("eval_count"),
                elapsed,
            )
            return None

        parsed = _parse_llm_json(raw)
        msg = parsed.get("message") if isinstance(parsed, dict) else None
        if not isinstance(msg, str):
            raise ValueError("JSON sin campo message de tipo string")
        is_valid, reason = validate_llm_output(msg, measurements, alerts, profile=prof)
        if not is_valid:
            raise ValueError(f"Respuesta rechazada por guardrail ({reason})")

        logger.info(
            "Ollama OK modelo=%s tokens=%s done_reason=%s t=%.2fs",
            result.get("model", model_name),
            result.get("eval_count"),
            result.get("done_reason"),
            elapsed,
        )
        return msg.strip()

    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace")
        logger.error("Ollama HTTP %d: %s", exc.code, detail)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Fallo LLM (%s: %s); usando fallback determinista", type(exc).__name__, exc)
    finally:
        _OLLAMA_SEMAPHORE.release()

    return None


def check_ollama_health() -> dict:
    use_ollama = os.getenv("USE_OLLAMA", "false").strip().lower() == "true"
    target_model = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
    chat_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    status = {
        "enabled": use_ollama,
        "target_model": target_model,
        "reachable": False,
        "model_installed": False,
        "max_concurrency": _MAX_CONCURRENCY,
    }
    if chat_url not in ALLOWED_OLLAMA_URLS:
        status["error"] = "nonlocal_url_blocked"
        return status
    tags_url = chat_url.rsplit("/api/", 1)[0] + "/api/tags"
    try:
        with urllib.request.urlopen(tags_url, timeout=2) as resp:
            payload = json.load(resp)
        names = [m.get("name", "") for m in payload.get("models", []) if isinstance(m, dict)]
        status["reachable"] = True
        status["model_installed"] = any(n == target_model or n.startswith(target_model + ":") for n in names)
    except Exception as exc:
        status["error"] = type(exc).__name__
    return status


def analyze(payload):
    measurements = validate(payload)
    prof_key, _ = resolve_profile(payload.get("crop_profile"))
    alerts = evaluate(measurements, profile_name=prof_key)
    llm_message = ollama_explanation(alerts, measurements, profile_name=prof_key)
    model_used = llm_message is not None

    message = llm_message if model_used else fallback_message(alerts, measurements)

    return {
        "parcel_id": payload["parcel_id"],
        "device_id": payload["device_id"],
        "crop_profile": prof_key,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "measurements": measurements,
        "alerts": alerts,
        "level": (
            "high"
            if any(a["severity"] == "high" for a in alerts)
            else "medium"
            if any(a["severity"] == "medium" for a in alerts)
            else "low"
            if alerts
            else "ok"
        ),
        "farmer_message": message,
        "model_used": model_used,
        "disclaimer": (
            "Umbrales ilustrativos o de perfil referencial; requieren calibración por sensor, "
            "suelo, cultivo y etapa fenológica."
        ),
    }
