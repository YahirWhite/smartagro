# SmartAgro — Contrato HTTP de Servicios

Documentación unificada de los microservicios locales **AgroAlerta AI** (`ai-service`) y **AgroVision AI** (`vision-service`).

> [!IMPORTANT]
> Ninguno de los servicios emite diagnósticos fitosanitarios concluyentes ni controla actuadores (riego, válvulas o dosificadores). Los umbrales de telemetría son demostrativos y requieren calibración agronómica.

---

## 1. AgroAlerta AI (`ai-service`)

- **Base URL por defecto**: `http://127.0.0.1:8765`
- **Arranque**: `python server.py` (variables: `AGRO_HOST`, `AGRO_PORT`, `AGRO_API_KEY`, `USE_OLLAMA`, `OLLAMA_MODEL`, `OLLAMA_URL`, `OLLAMA_TIMEOUT`)
- **Autenticación**: Header `X-Agro-Key: <AGRO_API_KEY>` obligatorio en los endpoints `POST`.

### `GET /health`
Verifica que el servicio esté activo.
- **Respuesta `200`**: `{"status": "ok"}`

### `GET /health/ready`
Verifica disponibilidad de perfiles agronómicos y estado local de Ollama (`enabled`, `reachable`, `model_installed`, `max_concurrency`).

### `GET /v1/profiles`
Devuelve el catálogo de perfiles agronómicos configurados en `crop_profiles.json` (`demo`, `maiz_vegetativo`, `tomate_floracion`, `cafe_sombra`, `papa_tuberizacion`).

### `POST /v1/analyze`
Evalúa las lecturas de un solo dispositivo (`Content-Length` máximo: `16384` bytes).
- **Body JSON**:
  ```json
  {
    "device_id": "baliza-01",
    "parcel_id": "parcela-01",
    "crop_profile": "tomate_floracion",
    "measurements": {
      "temperature_c": 28.5,
      "humidity_rh": 65.0,
      "soil_moisture_pct": 22.0,
      "soil_temperature_c": 24.0
    }
  }
  ```
  *(El campo `crop_profile` es opcional; por defecto usa `AGRO_DEFAULT_PROFILE` o `"demo"`).*
- **Respuesta `200`**: incluye `parcel_id`, `device_id`, `crop_profile`, `analyzed_at`, `measurements`, `alerts`, `level` (`ok` | `low` | `medium` | `high`), `farmer_message`, `model_used` (`bool`) y `disclaimer`.
- **Errores**: `400` (payload o `crop_profile` inválido), `401` (clave inválida o faltante), `413` (solicitud > 16 KB), `429` (rate limit excedido).

### `POST /v1/analyze-batch`
Evalúa un documento consolidado `AgroAlerta 1.0.0` con hasta 3 nodos (`payload_baliza_climatica`, `payload_baliza_suelo`, `payload_nodo_dron`) y `crop_profile` opcional. `Content-Length` máximo: `262144` bytes.
- **Respuesta `200`**: incluye `proyecto`, `version_esquema`, `crop_profile`, `analyzed_at`, `node_count`, `nodes`, `alerts_total`, `level`, `farmer_message`, `model_used` y `disclaimer`.
- **Errores**: `400`, `401`, `413` (solicitud > 256 KB), `429`.

---

## 2. AgroVision AI (`vision-service`)

- **Base URL por defecto**: `http://127.0.0.1:8770`
- **Arranque**:
  - Solo RGB: `uvicorn api:app --host 127.0.0.1 --port 8770`
  - Con SAM 2.1: `python -m uvicorn api_instances:app --host 127.0.0.1 --port 8770`
- **Límites globales de imagen**: formatos `image/jpeg`, `image/png`, `image/webp`; máximo `30 MB` y `25 MP` (`MAX_PIXELS = 25_000_000`).

### `GET /health`
- **Respuesta `200`**: `{"status": "ok", "service": "agrovision-ai", "version": "0.3.0"}`

### `POST /v1/vision/analyze`
Análisis RGB exploratorio (cobertura verde heurística, VARI y revisión automática de hojas).
- **Autenticación**: Header `X-Agro-Key: <AGRO_API_KEY>` obligatorio.
- **Body (`multipart/form-data`)**:
  - `file`: imagen (`JPG`, `PNG` o `WEBP`)
  - `roi` *(opcional)*: `"x1,y1,x2,y2"` normalizado entre `0` y `1`
  - `include_images` *(opcional, bool)*: si es `true`, incluye `visualizations_base64_png`
- **Errores**: `401`, `413` (> 30 MB / > 25 MP), `415` (MIME no soportado), `422` (`roi` inválido).

### `POST /v1/vision/analyze-batch`
Procesa entre `1` y `20` imágenes en un solo request (máximo `150 MB` acumulados).
- **Autenticación**: Header `X-Agro-Key: <AGRO_API_KEY>` obligatorio.
- **Body (`multipart/form-data`)**: `files` (lista de archivos).
- **Respuesta `200`**: `project`, `version`, `files_total`, `diagnosis: "no_concluyente"`, `results` (cada elemento con `status: "ok"` o `"error"`), `warning`.
- **Errores**: `401`, `413` (> 150 MB), `422` (cantidad de archivos fuera de `1..20`).

### `POST /v1/vision/plant-instances` *(en `api_instances.py`)*
Genera propuestas de hojas con SAM 2.1 (`sam2.1_t.pt`) dentro de cajas de plantas indicadas por el usuario.
- **Autenticación**: Header `X-Agro-Key: <AGRO_API_KEY>` obligatorio.
- **Body (`multipart/form-data`)**:
  - `file`: imagen (`JPG`, `PNG` o `WEBP`)
  - `plants_json`: JSON `{"plants": [{"plant_id": "planta_01", "bbox_xyxy": [x1, y1, x2, y2]}]}` (entre `1` y `12` regiones)
  - `include_overlay` *(opcional, bool)*: incluye `overlay_base64_jpeg`
  - `imgsz` *(opcional, int)*: entre `256` y `1536` (default `1024`)
- **Errores**: `401`, `413`, `415`, `422` (`imgsz` o `plants_json` inválido), `429` (rate limit excedido), `503` (modelo SAM no disponible, cola ocupada o error en inferencia).
