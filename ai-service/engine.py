"""AgroAlerta: evaluation deterministic; optional LLM writes farmer-facing summaries."""
import json, os, urllib.request, urllib.error, sys
from datetime import datetime, timezone

# DEMO thresholds only; adjust with crop stage, soil type, calibration and agronomist.
LIMITS = {'temperature_c':(-10,50),'humidity_rh':(0,100),'soil_moisture_pct':(0,100),'soil_temperature_c':(-10,60)}


def validate(payload):
    if not isinstance(payload,dict): raise ValueError('Se requiere un objeto JSON')
    for key in ('device_id','parcel_id'):
        if not isinstance(payload.get(key),str) or not 1<=len(payload[key])<=80: raise ValueError(f'{key} inválido')
    measurements=payload.get('measurements')
    if not isinstance(measurements,dict): raise ValueError('measurements debe ser objeto')
    valid={}
    for key, value in measurements.items():
        if key not in LIMITS: continue
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not float('-inf')<value<float('inf'):
            raise ValueError(f'Lectura inválida: {key}')
        low,high=LIMITS[key]
        if not low<=value<=high: raise ValueError(f'{key} fuera de rango físico de validación')
        valid[key]=float(value)
    if not valid: raise ValueError('Se requiere al menos una lectura reconocida')
    return valid


def evaluate(measurements):
    alerts=[]
    def add(code,severity,metric,value,threshold,title,evidence,action):
        alerts.append(dict(code=code,severity=severity,metric=metric,value=value,threshold=threshold,title=title,evidence=evidence,recommendation=action))
    if 'soil_moisture_pct' in measurements:
        v=measurements['soil_moisture_pct']
        if v<25: add('SOIL_DRY','high','soil_moisture_pct',v,'<25 % (demo)', 'Lectura baja de humedad del suelo',f'Lectura reportada: {v:g} %. Umbral de demostración: 25 %.','Revisar la sonda y contrastar con inspección del suelo antes de decidir riego.')
        elif v>85: add('SOIL_WET','medium','soil_moisture_pct',v,'>85 % (demo)','Lectura alta de humedad del suelo',f'Lectura reportada: {v:g} %. Umbral de demostración: 85 %.','Comprobar drenaje y confirmar el dato con otra medición.')
    if 'temperature_c' in measurements:
        v=measurements['temperature_c']
        if v>35: add('AIR_HOT','medium','temperature_c',v,'>35 °C (demo)','Temperatura ambiental elevada',f'Lectura: {v:g} °C. Umbral de demostración: 35 °C.','Verificar hora, ubicación y condiciones antes de intervenir.')
    if 'humidity_rh' in measurements:
        v=measurements['humidity_rh']
        if v>90: add('AIR_HUMID','low','humidity_rh',v,'>90 % HR (demo)','Humedad relativa ambiental alta',f'Lectura: {v:g} % HR. Umbral de demostración: 90 %.','Mantener observación; esta lectura aislada no demuestra enfermedad.')
    return alerts


def fallback_message(alerts, measurements):
    if not alerts:
        values=', '.join(f'{k}: {v:g}' for k,v in measurements.items())
        return f'Sin alertas según umbrales de demostración. Últimas lecturas: {values}. Los umbrales deben calibrarse para el cultivo.'
    return ' '.join(f'{a["title"]}: {a["evidence"]} {a["recommendation"]}' for a in alerts)


def ollama_explanation(alerts, measurements):
    """Pide a Ollama una interpretacion prudente; None activa respaldo determinista."""
    import sys
    if os.getenv("USE_OLLAMA", "false").strip().lower() != "true":
        print("[AgroAlerta LLM] DESACTIVADO: USE_OLLAMA != true", file=sys.stderr, flush=True)
        return None

    import time
    system = (
        "Eres el asistente agronomico AgroAlerta. Responde SOLO en espanol y en JSON "
        "con una propiedad message de tipo string. Analiza diferencias entre nodos "
        "y prioriza verificaciones antes de recomendar acciones. Usa solamente "
        "las mediciones y alertas recibidas; las alertas y sus umbrales son "
        "demostrativos. No inventes enfermedades, mediciones, ubicaciones ni "
        "tratamientos. No ordenes riegos, pesticidas ni actuadores. "
        "En 70-130 palabras explica evidencia, riesgo e incertidumbre."
    )
    schema = {
        "type": "object",
        "properties": {"message": {"type": "string"}},
        "required": ["message"],
        "additionalProperties": False,
    }
    body = json.dumps({
        "model": os.getenv("OLLAMA_MODEL", "qwen3.5:4b"),
        "stream": False,
        "think": False,
        "keep_alive": "10m",
        "format": schema,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps({
                "measurements": measurements, "alerts": alerts
            }, ensure_ascii=False)},
        ],
        "options": {"temperature": 0.1, "num_predict": 300, "num_ctx": 4096},
    }, ensure_ascii=False).encode("utf-8")
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    if url != "http://127.0.0.1:11434/api/chat" and url != "http://localhost:11434/api/chat":
        print("[AgroAlerta LLM] URL no local no autorizada", file=sys.stderr, flush=True)
        return None
    try:
        timeout = max(10, min(int(os.getenv("OLLAMA_TIMEOUT", "150")), 600))
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        t0 = time.monotonic()
        print(f"[AgroAlerta LLM] Solicitando {os.getenv('OLLAMA_MODEL', 'qwen3.5:4b')}, "
              f"payload={len(body)} bytes, timeout={timeout}s", file=sys.stderr, flush=True)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            result = json.load(resp)
        elapsed = time.monotonic() - t0
        if "error" in result:
            raise ValueError(str(result["error"])[:500])
        raw = (result.get("message") or {}).get("content") or ""
        if not raw.strip():
            print(f"[AgroAlerta LLM] Respuesta vacia; done_reason={result.get('done_reason')}; "
                  f"eval_count={result.get('eval_count')}; t={elapsed:.1f}s", file=sys.stderr, flush=True)
            return None
        parsed = json.loads(raw)
        message = parsed.get("message") if isinstance(parsed, dict) else None
        if not isinstance(message, str) or not 1 <= len(message.strip()) <= 1600:
            raise ValueError("JSON sin message de longitud valida")
        print(f"[AgroAlerta LLM] OK: t={elapsed:.1f}s; tokens={result.get('eval_count')}; "
              f"done_reason={result.get('done_reason')}", file=sys.stderr, flush=True)
        return message.strip()
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace")
        print(f"[AgroAlerta LLM] HTTP {exc.code}: {detail}", file=sys.stderr, flush=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[AgroAlerta LLM] {type(exc).__name__}: {exc}; fallback", file=sys.stderr, flush=True)
    return None



def analyze(payload):
    measurements=validate(payload)
    alerts=evaluate(measurements)
    llm_message = ollama_explanation(alerts, measurements)
    model_used = llm_message is not None

    message = (
        llm_message
        if model_used
        else fallback_message(alerts, measurements)
    )

    return {
        "parcel_id": payload["parcel_id"],
        "device_id": payload["device_id"],
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "measurements": measurements,
        "alerts": alerts,
        "level": (
            "high" if any(a["severity"] == "high" for a in alerts)
            else "medium" if any(a["severity"] == "medium" for a in alerts)
            else "low" if alerts
            else "ok"
        ),
        "farmer_message": message,
        "model_used": model_used,
        "disclaimer": (
            "Umbrales ilustrativos; requieren calibración por sensor, "
            "suelo, cultivo y etapa fenológica."
        )
    }
