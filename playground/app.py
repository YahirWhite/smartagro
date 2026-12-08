"""AgroAlerta Edge Playground — FastAPI testing console aligned with Architecture Spec v1.1.

Stack alignment:
- Python 3.11+ & FastAPI (BFF local proxy to AgroAlerta AI :8765 and AgroVision AI :8770)
- Enforces local-only Edge calls, X-Agro-Key injection, structured responses, and zero actuator control.

Run from repository root:
    .\\vision-service\\.venv\\Scripts\\python.exe -m uvicorn playground.app:app --host 127.0.0.1 --port 8780
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT_DIR = Path(__file__).resolve().parents[1]
STATIC_DIR = Path(__file__).resolve().parent / "static"
SAMPLE_TELEMETRY_PATH = ROOT_DIR / "ai-service" / "datos_balizas_ejemplo.json"
REAL_TELEMETRY_PATH = ROOT_DIR / "ai-service" / "datos_balizas.json"

MAX_PROXY_BYTES = 35 * 1024 * 1024

app = FastAPI(
    title="AgroAlerta Edge Playground",
    version="1.1.0",
    description="Consola gráfica de validación pre-producción (Sensores IoT, VARI, SAM 2.1 y Qwen 3.5 4B) alineada al Paper de Arquitectura v1.1.",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _ai_base() -> str:
    return os.getenv("AGRO_AI_URL", "http://127.0.0.1:8765").rstrip("/")


def _vision_base() -> str:
    return os.getenv("AGRO_VISION_URL", "http://127.0.0.1:8770").rstrip("/")


def _api_key(override: str = "") -> str:
    return override.strip() or os.getenv("AGRO_API_KEY", "mi-clave-local-123")


def _upstream_json(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 180,
) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read(16384).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {"error": raw or f"HTTP {exc.code}"}
        return exc.code, parsed
    except Exception as exc:
        return 502, {"error": f"Servicio no disponible ({url}): {type(exc).__name__}: {exc}"}


@app.get("/", include_in_schema=False)
def index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.is_file():
        raise HTTPException(404, "Interfaz no encontrada")
    return FileResponse(str(index_file))


@app.get("/api/status")
def status():
    ai_url = _ai_base()
    vis_url = _vision_base()

    ai_code, ai_ready = _upstream_json(f"{ai_url}/health/ready", timeout=3)
    if ai_code == 200:
        ai_info = {"online": True, **ai_ready}
    else:
        h_code, h_body = _upstream_json(f"{ai_url}/health", timeout=2)
        ai_info = {"online": h_code == 200, "detail": h_body}

    v_code, v_health = _upstream_json(f"{vis_url}/health", timeout=2)
    sam_enabled = False
    if v_code == 200:
        o_code, openapi = _upstream_json(f"{vis_url}/openapi.json", timeout=2)
        if o_code == 200 and isinstance(openapi, dict):
            sam_enabled = "/v1/vision/plant-instances" in openapi.get("paths", {})

    return {
        "spec_version": "1.1",
        "pilot_crop": "Zea mays L. (maiz_vegetativo)",
        "ai_url": ai_url,
        "vision_url": vis_url,
        "ai": ai_info,
        "vision": {
            "online": v_code == 200,
            "sam_enabled": sam_enabled,
            "detail": v_health if v_code == 200 else None,
        },
    }


@app.get("/api/profiles")
def profiles():
    code, payload = _upstream_json(f"{_ai_base()}/v1/profiles", timeout=4)
    return JSONResponse(status_code=code, content=payload)


@app.get("/api/samples/telemetry")
def sample_telemetry(source: str = "example"):
    target = REAL_TELEMETRY_PATH if (source == "local" and REAL_TELEMETRY_PATH.is_file()) else SAMPLE_TELEMETRY_PATH
    if not target.is_file():
        raise HTTPException(404, "No se encontró el archivo JSON de ejemplo")
    data = json.loads(target.read_text(encoding="utf-8"))
    return {"source": target.name, "document": data}


async def _proxy_post(request: Request, target_url: str) -> Response:
    raw = await request.body()
    if not raw or len(raw) > MAX_PROXY_BYTES:
        raise HTTPException(413, "Carga vacía o superior al límite permitido (35 MB)")
    content_type = request.headers.get("content-type", "application/json")
    key = _api_key(request.headers.get("x-playground-key", ""))
    t0 = time.monotonic()
    code, resp = _upstream_json(
        target_url,
        method="POST",
        body=raw,
        headers={"Content-Type": content_type, "X-Agro-Key": key},
        timeout=185,
    )
    elapsed = round(time.monotonic() - t0, 2)
    if isinstance(resp, dict):
        resp["_elapsed_sec"] = elapsed
    return JSONResponse(status_code=code, content=resp)


@app.post("/api/ai/analyze")
async def proxy_ai_analyze(request: Request):
    return await _proxy_post(request, f"{_ai_base()}/v1/analyze")


@app.post("/api/ai/analyze-batch")
async def proxy_ai_analyze_batch(request: Request):
    return await _proxy_post(request, f"{_ai_base()}/v1/analyze-batch")


@app.post("/api/vision/analyze")
async def proxy_vision_analyze(request: Request):
    return await _proxy_post(request, f"{_vision_base()}/v1/vision/analyze")


@app.post("/api/vision/plant-instances")
async def proxy_vision_instances(request: Request):
    return await _proxy_post(request, f"{_vision_base()}/v1/vision/plant-instances")
