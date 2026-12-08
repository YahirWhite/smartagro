# Resumen de Avances, Integraciones y Mejoras (Fase Pre-Producción, UI Edge Lab y Entrenamiento Híbrido GPU+CPU)

Este documento detalla todos los cambios, integraciones y validaciones realizados con posterioridad a [RESUMEN_CAMBIOS.md](RESUMEN_CAMBIOS.md), alineados al **Paper de Arquitectura y Stack Tecnológico Integral AgroAlerta v1.1 (05.12.2026)**.

---

## 1. Endurecimiento Pre-Producción de Microservicios

### Seguridad de borde y validación
- **Autenticación uniforme (`X-Agro-Key`)**:
  - Se protegió el endpoint `POST /v1/vision/plant-instances` en [vision-service/api_instances.py](vision-service/api_instances.py) con `Depends(require_api_key)`.
  - Se actualizó [AgroAlerta_AI_MVP_Integracion_Local/mvp_runner.py](AgroAlerta_AI_MVP_Integracion_Local/mvp_runner.py) para enviar `X-Agro-Key` también hacia el servicio de visión.
- **Validación centralizada de imágenes**:
  - Se extrajo `decode_validated_upload()` en [vision-service/api.py](vision-service/api.py) para validar MIME (`JPG`, `PNG`, `WEBP`), límite de `30 MB` y `25 MP` en un único punto compartido con `api_instances.py`.
- **Rate Limiting por IP**:
  - Control de ventana deslizante (`AGRO_RATE_LIMIT_PER_MIN`, por defecto `60` req/min → `HTTP 429`) implementado tanto en [ai-service/server.py](ai-service/server.py) como en [vision-service/api.py](vision-service/api.py).

### Concurrencia, perfiles agronómicos y despliegue
- **Control de concurrencia hacia modelos**:
  - Semáforo `BoundedSemaphore` en [ai-service/engine.py](ai-service/engine.py) (`OLLAMA_MAX_CONCURRENCY=2`, `OLLAMA_QUEUE_TIMEOUT=15s`) con caída automática al respaldo determinista si la cola se satura.
  - Semáforo `BoundedSemaphore` en [vision-service/api_instances.py](vision-service/api_instances.py) (`SAM_MAX_CONCURRENCY=1`, `SAM_QUEUE_TIMEOUT=30s`) para proteger la memoria durante inferencias con SAM 2.1.
- **Parametrización agronómica por cultivo**:
  - Se creó [ai-service/crop_profiles.json](ai-service/crop_profiles.json) con perfiles configurables (`demo`, `maiz_vegetativo`, `tomate_floracion`, `cafe_sombra`, `papa_tuberizacion`).
  - Soporte opcional de `crop_profile` en `/v1/analyze` ([ai-service/engine.py](ai-service/engine.py)) y `/v1/analyze-batch` ([ai-service/batch_telemetry.py](ai-service/batch_telemetry.py)), manteniendo `demo` por defecto para compatibilidad hacia atrás.
  - Nuevos endpoints `GET /health/ready` y `GET /v1/profiles` en [ai-service/server.py](ai-service/server.py).
- **Observabilidad y contenedores**:
  - Migración de `print` a `logging` estructurado con tiempos de respuesta en milisegundos.
  - Creación de [ai-service/.env.example](ai-service/.env.example), [vision-service/.env.example](vision-service/.env.example), [ai-service/Dockerfile](ai-service/Dockerfile), [vision-service/Dockerfile](vision-service/Dockerfile), [docker-compose.yml](docker-compose.yml) (expuesto únicamente en `127.0.0.1` con `healthcheck` y `restart: unless-stopped`) y actualización de [api.md](api.md).

---

## 2. Consola Gráfica de Pruebas — AgroAlerta Edge Lab (`playground/`)

Interfaz web local construida sobre el stack oficial (`Python 3.11+ · FastAPI`) para pruebas integrales mientras se desarrolla el frontend definitivo (APK React Native / Laravel 13):

- **Backend BFF / Proxy FastAPI ([playground/app.py](playground/app.py))**:
  - Sirve la aplicación en `http://127.0.0.1:8780` (con esquema OpenAPI en `/docs`).
  - Inyecta `X-Agro-Key` del lado del servidor hacia `:8765` y `:8770`, agrega tiempos de respuesta (`_elapsed_sec`) y expone estado consolidado en `/api/status`.
- **Interfaz gráfica ([playground/static/index.html](playground/static/index.html), [styles.css](playground/static/styles.css), [app.js](playground/static/app.js))**:
  - **Tokens visuales v1.1**: tipografías `Inter` y `Roboto Mono`, barra translúcida (`blur`) solo en navegación/controles y tarjetas de fondo sólido para datos críticos.
  - **Inicio & Mapa GIS (Leaflet EPSG:4326)**: polígono de parcela piloto de **Maíz (*Zea mays L.*)**, pines de balizas coloreados por severidad, KPIs de latencia/fallback y simulación rápida en 1 clic.
  - **Sensores & Qwen AI**: evaluación por lote de 3 nodos (carga directa de `datos_balizas_ejemplo.json` o `datos_balizas.json`) y modo nodo individual con sliders y escenarios rápidos.
  - **Aéreo (VARI & SAM 2.1)**: lienzo `<canvas>` interactivo para dibujar con el mouse el ROI de `VARI = (G - R) / (G + R - B)` (con visualización de capas `vari_map.png`, `vegetation_overlay.png`, `vegetation_mask.png`) o dibujar hasta 12 cajas `bbox_xyxy` de plantas para SAM 2.1, más generador de imagen sintética de prueba.
  - **Tareas & Configuración**: simulador de cola local de tareas humanas textuales con ubicación, estado y **UUID v4 de cliente para idempotencia**.

---

## 3. Ejecución Híbrida GPU + CPU, Blindaje Anti-Falsos-Positivos y Entrenamiento (`training/`)

### Guardrail determinista post-LLM
- En [ai-service/engine.py](ai-service/engine.py) se implementaron `_parse_llm_json()` (limpieza de bloques `<think>` y Markdown) y `validate_llm_output()`:
  1. **Anclaje numérico**: toda cifra acompañada de `%` o `°C` citada por el LLM debe corresponder a las mediciones recibidas, los umbrales del perfil activo o sus diferencias reales.
  2. **Bloqueo de falsas alarmas**: si `alerts` está vacío (`[]`), rechaza respuestas que inventen emergencias o riesgos críticos.
  3. **Cumplimiento de política agronómica**: bloquea recetas de fungicidas/pesticidas, diagnósticos confirmados u órdenes afirmativas de activar válvulas/bombas/riego automático (permitiendo advertencias preventivas como *"no active riego automático"*).

### Modelos especializados en Ollama con reparto híbrido GPU (`RTX 3050 4 GB`) + CPU (`Intel 12 hilos`)
- **[training/Modelfile.agroalerta-llm](training/Modelfile.agroalerta-llm)** → registrado en Ollama como `agroalerta-qwen`:
  - Basado en `qwen3.5:4b` con `temperature 0.05`, `top_p 0.85`, `repeat_penalty 1.1`, `num_ctx 2048`, `num_batch 256`, `num_thread 8` y ejemplos *Few-Shot* de abstención limpia y contradicción entre sondas.
- **[training/Modelfile.agrovision-vlm](training/Modelfile.agrovision-vlm)** → registrado en Ollama como `agrovision-vlm`:
  - Basado en `qwen3-vl:2b-instruct` con `temperature 0.0`, `num_ctx 2048`, `num_batch 128`, `num_thread 8` y reglas de juez visual prudente (`no_concluyente` ante desenfoque, reflejos o contradicción con clasificador).

### Pipeline de Dataset, Entrenamiento Híbrido y Benchmark
- **[training/generate_sft_dataset.py](training/generate_sft_dataset.py)**:
  - Generó [training/datasets/agroalerta_llm_sft.jsonl](training/datasets/agroalerta_llm_sft.jsonl) con **150 ejemplos curados** (`40%` prevención de falsas alarmas + `60%` alertas reales en los 5 perfiles de cultivo), validados al `100%` contra `validate_llm_output()`.
- **[training/train_hybrid_gpu_cpu.py](training/train_hybrid_gpu_cpu.py)**:
  - `--check-gpu`: diagnóstico de `nvidia-smi` y CUDA en PyTorch.
  - `--task classifier`: reentrenamiento balanceado en FP16 AMP (GPU + workers CPU) con `WeightedRandomSampler`, *label smoothing* (`0.08`) y umbral de abstención (`prob >= 0.80`, margen `>= 0.18`) para corregir la confusión entre `mancha_gris` y `tizon_foliar`.
  - `--task llm-qlora`: fine-tuning QLoRA 4-bit (`NF4`) con reparto híbrido de memoria `max_memory={0: "3100MiB", "cpu": "12GiB"}` (`device_map="auto"`).
- **[training/benchmark_eval.py](training/benchmark_eval.py)**:
  - Evaluación automática con reporte en [outputs/benchmark_llm_report.json](outputs/benchmark_llm_report.json).

---

## 4. Métricas Verificadas

| Verificación | Resultado observado |
| :--- | :--- |
| Pruebas unitarias `ai-service` | **25 / 25 OK** |
| Pruebas unitarias `vision-service` | **25 / 25 OK** |
| Pruebas unitarias `AgroAlerta_AI_MVP_Integracion_Local` | **3 / 3 OK** |
| Pruebas unitarias `playground` (FastAPI UI) | **4 / 4 OK** |
| **Total suites automatizadas** | **57 / 57 OK** |
| Reparto híbrido medido en `ollama ps` (`agroalerta-qwen`) | **53% GPU (RTX 3050) / 47% CPU (Intel)** |
| Latencia por inferencia completa con `agroalerta-qwen` | **6.47 s – 9.31 s** *(antes ~75.9 s en frío)* |
| Trampas de Guardrail bloqueadas en Benchmark | **5 / 5 (100%)** |
| Falsos positivos / fugas de alucinación en vivo | **0 falsos positivos · 0 fugas** |
