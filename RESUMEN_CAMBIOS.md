# Resumen de Cambios y Verificaciones — SmartAgro

Documento resumen de las correcciones, pruebas, respaldos, documentación y validaciones realizadas sobre el proyecto `smartagro`.

---

## 1. Resolución de conflictos y sincronización con GitHub
- Se resolvieron los conflictos de rebase en la rama `feat/AgroVision_AI` (commit `cfb74c3`) en los siguientes archivos:
  - [.gitignore](.gitignore): se eliminaron los marcadores de conflicto (`<<<<<<<`, `=======`, `>>>>>>>`) y las reglas duplicadas o redundantes, conservando todas las exclusiones únicas y añadiendo `*_backup.py`.
  - [vision-service/api.py](vision-service/api.py): se integró `analyze_auto_leaves(frame)` y `automatic_leaf_review` dentro del bloque `try/except` de `/v1/vision/analyze-batch` sin duplicar `analyze_image(frame)`.
  - [vision-service/requirements.txt](vision-service/requirements.txt): se unificaron las versiones de `fastapi`, `uvicorn`, `numpy`, `opencv-python` y `python-multipart`.
  - [vision-service/README.md](vision-service/README.md): se conservó la documentación vigente correspondiente a la API `0.3.0`.
- Se completó el rebase (`git rebase --continue`) y se subió la rama a `origin/feat/AgroVision_AI`.

---

## 2. Edición de servicios y respaldo local
- En [vision-service/api_instances.py](vision-service/api_instances.py): se actualizó el bloque `except Exception as exc:` de `/v1/vision/plant-instances` para registrar el `traceback` en consola antes de lanzar `HTTPException(status_code=503, ...)`.
- Se generó un respaldo completo del proyecto en [smartagro_backup_20261201_1938.zip](smartagro_backup_20261201_1938.zip) (`388` archivos, `2029.45 MB`), excluyendo `.venv`, `venv`, `__pycache__`, `.pytest_cache` y archivos `.zip` previos.

---

## 3. Pruebas HTTP y de manejo de fallos añadidas
- **[ai-service/tests/test_server_and_ollama.py](ai-service/tests/test_server_and_ollama.py)** (`10` pruebas nuevas):
  - Mocks de `ollama_explanation()` y `analyze()`: respuesta válida con `model_used=True`, fallback ante `TimeoutError`, fallback ante JSON inválido y bloqueo de `OLLAMA_URL` no local.
  - Endpoints de `Handler` en [ai-service/server.py](ai-service/server.py): `GET /health` (`200`), ruta inexistente (`404`), `POST /v1/analyze` sin `X-Agro-Key` (`401`), `/v1/analyze` válido (`200`) e inválido (`400`), `/v1/analyze-batch` válido (`200`) e inválido (`400`), y límites de tamaño `413` (`>16384` bytes y `>262144` bytes).
- **[vision-service/tests/test_api.py](vision-service/tests/test_api.py)** (`10` pruebas nuevas con `TestClient`):
  - `GET /health` (`200`), `POST /v1/vision/analyze` sin `X-Agro-Key` (`401`), MIME no permitido (`415`), tamaño excedido (`413`) y análisis RGB válido (`200`).
  - `POST /v1/vision/analyze-batch`: rechazo `422` con `>20` archivos y lote mixto (`ok` + `error`).
  - `POST /v1/vision/plant-instances`: `plants_json` inválido (`422`), flujo `200` con `include_overlay=true` y `mask_file=None` mockeando SAM, y error `503` cuando falla la inferencia.

---

## 4. Dependencias y documentación unificada
- Se creó [vision-service/requirements-sam.txt](vision-service/requirements-sam.txt) (`-r requirements.txt` + `ultralytics>=8.4.0`) para separar las dependencias base RGB de las de SAM 2.1.
- Se completó [api.md](api.md) con el contrato HTTP unificado de **AgroAlerta AI** (`127.0.0.1:8765`) y **AgroVision AI** (`127.0.0.1:8770`).

---

## 5. Resultados de verificación
- **Pruebas unitarias (`46/46` OK)**:
  - `ai-service`: `20/20` OK (`0.007s`).
  - `vision-service` (con `vision-service/.venv`): `23/23` OK (`0.082s`).
  - `AgroAlerta_AI_MVP_Integracion_Local`: `3/3` OK (`0.000s`).
- **Comprobación en vivo de servicios y modelos**:
  - `ai-service` respondió `200` en `/health` y `200` en `POST /v1/analyze-batch` (`level='high'`, `nodes=3`, `alerts=1`, `model_used=False` con `USE_OLLAMA=false`).
  - `vision-service` (`api_instances:app`) respondió `200` en `/health` (`version: 0.3.0`).
  - **Ollama** (`127.0.0.1:11434`) verificado activo con `qwen3-vl:2b-instruct`, `qwen3-vl:2b` y `qwen3.5:4b`.
  - **SAM 2.1**: `ultralytics 8.4.224` verificado en `vision-service/.venv` junto con `vision-service/sam2.1_t.pt`.
