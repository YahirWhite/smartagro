# SmartAgro — Contrato de APIs Internas

Documentación de los contratos HTTP expuestos por los microservicios Python (`ai-service` y `vision-service`). Ambos servicios están pensados para ejecutarse en red local/Edge detrás del backend (Laravel) y requieren la variable de entorno `AGRO_API_KEY` para autenticar los endpoints `/v1/*`.

## Autenticación común

Todos los endpoints `POST /v1/*` exigen el header:

- `X-Agro-Key: <AGRO_API_KEY>`

Respuestas de error de autenticación:
- `401 Unauthorized` (`{"error": "No autorizado"}` en `ai-service`, `{"detail": "No autorizado"}` en `vision-service`) si falta `AGRO_API_KEY` en el servidor o el header no coincide.

Los endpoints `GET /health` son públicos y no requieren clave.

---

## 1. AgroAlerta AI (`ai-service`, puerto por defecto `8765`)

### `GET /health`
- **200 OK**: `{"status": "ok"}`

### `POST /v1/analyze`
Evalúa una lectura unitaria de telemetría con umbrales deterministas de demostración y genera un mensaje en español (opcionalmente redactado por Ollama si `USE_OLLAMA=true`).

- **Límite de cuerpo**: `16 KiB` (`16384` bytes). Si `Content-Length <= 0` o supera el límite, responde `413`.
- **Request (`application/json`)**:
  ```json
  {
    "device_id": "baliza-01",
    "parcel_id": "parcela-maiz-01",
    "measurements": {
      "temperature_c": 36.2,
      "humidity_rh": 72,
      "soil_temperature_c": 29.1,
      "soil_moisture_pct": 19.5
    }
  }
  ```
  - `device_id`, `parcel_id`: strings de 1 a 80 caracteres.
  - `measurements`: objeto con al menos una métrica reconocida (`temperature_c` `[-10, 50]`, `humidity_rh` `[0, 100]`, `soil_moisture_pct` `[0, 100]`, `soil_temperature_c` `[-10, 60]`). No acepta booleanos ni valores no finitos.
- **Response `200 OK`**:
  ```json
  {
    "parcel_id": "parcela-maiz-01",
    "device_id": "baliza-01",
    "analyzed_at": "2026-11-30T22:48:00+00:00",
    "measurements": {
      "temperature_c": 36.2,
      "humidity_rh": 72.0,
      "soil_temperature_c": 29.1,
      "soil_moisture_pct": 19.5
    },
    "alerts": [
      {
        "code": "SOIL_DRY",
        "severity": "high",
        "metric": "soil_moisture_pct",
        "value": 19.5,
        "threshold": "<25 % (demo)",
        "title": "Lectura baja de humedad del suelo",
        "evidence": "...",
        "recommendation": "..."
      }
    ],
    "level": "high",
    "farmer_message": "...",
    "model_used": false,
    "disclaimer": "Umbrales ilustrativos; requieren calibración por sensor, suelo, cultivo y etapa fenológica."
  }
  ```
  - Códigos de alerta posibles: `SOIL_DRY` (`high`), `SOIL_WET` (`medium`), `AIR_HOT` (`medium`), `AIR_HUMID` (`low`).
  - `level`: `"ok"` | `"low"` | `"medium"` | `"high"`.
- **Errores**: `400` (payload o lectura inválida), `401`, `413`, `500`.

### `POST /v1/analyze-batch`
Evalúa un documento integral esquema AgroAlerta `1.0.0` con 1 a 3 bloques (`payload_baliza_climatica`, `payload_baliza_suelo`, `payload_nodo_dron`).

- **Límite de cuerpo**: `256 KiB` (`262144` bytes).
- **Request (`application/json`)**:
  - Requiere `"proyecto": "AgroAlerta"`, `"version_esquema": "1.0.0"` y al menos uno de los tres bloques de nodo (`nodo_id` 1..80 chars, objeto de telemetría no vacío con hasta 100 campos). Ver `ai-service/datos_balizas_ejemplo.json`.
- **Response `200 OK`**:
  - Devuelve `proyecto`, `version_esquema`, `analyzed_at`, `node_count`, `nodes` (conservando `telemetria_original`, `estado_sistema`, `ubicacion`, `metadatos_adicionales`, `alerts`, `level` y `farmer_message` por nodo), `alerts_total`, `level`, `farmer_message`, `model_used` y `disclaimer`.
  - Alertas adicionales de sistema/campo: `BATTERY_LOW` (`medium`), `WIFI_WEAK` (`low`), `RAIN_DETECTED` (`low`), `EC_UNVERIFIED` (`low`).
- **Errores**: `400`, `401`, `413`, `500`.

---

## 2. AgroVision AI (`vision-service`, puerto por defecto `8770`)

### `GET /health`
- **200 OK**: `{"status": "ok", "service": "agrovision-ai", "version": "0.2.0"}`

### `POST /v1/vision/analyze`
Análisis RGB exploratorio de una imagen (cobertura verde heurística y estadísticas VARI).

- **Content-Type**: `multipart/form-data`
  - `file`: archivo `image/jpeg`, `image/png` o `image/webp` (máx. `30 MB` y `25 MP`).
  - `roi` (opcional): string `"x1,y1,x2,y2"` en coordenadas normalizadas `[0, 1]` con `x1 < x2` y `y1 < y2`.
  - `include_images` (opcional, boolean, default `false`): si es `true`, adjunta `visualizations_base64_png` (`vegetation_overlay.png`, `vari_map.png`, `vegetation_mask.png`).
- **Response `200 OK`**:
  - Incluye `schema_version` (`"0.1.0"`), `project` (`"AgroVision AI"`), `analysis_type` (`"rgb_exploratory"`), `image`, `roi_normalized`, `metrics` (`roi_pixels`, `green_cover_percent_heuristic`, `vari_mean_on_green`, `vari_p10_on_green`, `vari_p90_on_green`, `unstable_vari_percent_in_roi`), `assessment` (`diagnosis: "no_concluyente"`, `disease_detected: false`, `pests_detected: false`, `pesticide_residue_detected: false`, `note`, `recommendation`) y `limitations`.
- **Errores**: `400` (imagen ilegible), `401`, `413` (`> 30 MB` o `> 25 MP`), `415` (MIME no permitido), `422` (`roi` inválida).

### `POST /v1/vision/analyze-batch`
Procesa hasta 20 imágenes en una solicitud HTTP sin persistencia ni diagnóstico.

- **Content-Type**: `multipart/form-data`
  - `files`: entre `1` y `20` archivos (`image/jpeg`, `image/png` o `image/webp`). Límite por archivo `30 MB` / `25 MP`; límite acumulado del lote `150 MB`.
- **Response `200 OK`**:
  - Devuelve `project`, `version` (`"0.2.0"`), `files_total`, `diagnosis: "no_concluyente"`, `warning` y `results` (lista con `filename`, `status: "ok" | "error"`, y `report` o `error` por archivo).
- **Errores**: `401`, `413` (lote supera `150 MB`), `422` (cantidad de archivos fuera de `1..20`).
