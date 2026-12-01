# AgroAlerta AI — Kit de integración local de MVP (sin VPS)

## Alcance
Este kit **no reemplaza ni modifica** `ai-service` ni `vision-service`. Orquesta un test de aceptación end-to-end contra las API existentes:

- Agricultor: `http://127.0.0.1:8765/health`, `POST /v1/analyze-batch` (JSON, `X-Agro-Key`).
- AgroVision: `http://127.0.0.1:8770/openapi.json`, `POST /v1/vision/plant-instances` (imagen + `plants_json` multipart).
- Guarda `outputs/mvp_integration/mvp_report.json` y `overlay.jpg`.

La salida **no es un diagnóstico de hongos o plagas**, las máscaras siguen sin validar, y el servicio Qwen existente **interpreta telemetría**; no realiza fusión visual automática de informes.

## Instalación — Windows Git Bash

1. Descomprime este directorio como `smartagro/mvp-integration/`.
2. Terminal A: `cd ~/smartagro/ai-service && source .venv/Scripts/activate && export AGRO_API_KEY='una-clave-larga-de-prueba' && export USE_OLLAMA=true && export OLLAMA_MODEL='qwen3.5:4b' && python -u server.py`.
3. Terminal B: `cd ~/smartagro/vision-service && source .venv/Scripts/activate && python -m uvicorn api_instances:app --host 127.0.0.1 --port 8770`. Activa el entorno que realmente tenga Ultralytics y PyTorch instalados.
4. Terminal C: `cd ~/smartagro/mvp-integration && export AGRO_API_KEY='la-misma-clave-de-prueba'`.
5. Solo estado: `python mvp_runner.py`.
6. Prueba completa:

```bash
python mvp_runner.py \
  --image ../vision-service/images/IMG_9895.JPG.jpeg \
  --plants ../vision-service/plants.json \
  --telemetry ../ai-service/datos_balizas.json \
  --out outputs/mvp_integration
```

`plants.json` debe tener una caja **ajustada a una planta real** y dentro de las dimensiones de la foto:

```json
{"plants": [{"plant_id":"planta_01", "bbox_xyxy":[400,180,3600,2850]}]}
```

Las coordenadas son ilustrativas y pueden incluir múltiples plantas. No constituyen anotación validada.

Si el endpoint responde 422, el script imprime el detalle. Si cualquiera de los dos servicios falla, el comando termina con código de salida distinto de cero. Por seguridad `mvp_report.json` contiene los resultados de telemetría y no debe publicarse sin revisar datos de ubicación y propiedades.

## macOS
Usar `source .venv/bin/activate` para ambos servicios, y los mismos comandos de ejecución del script. Requiere Python 3.10+.

## Pruebas del kit
`python -m unittest discover -s tests -v`

## Criterios de aceptación MVP
- [ ] Ambos servicios están activos y responden desde Windows.
- [ ] Se procesa una imagen original sin HTTP 422 / 503.
- [ ] SAM entrega regiones y overlay, revisados visualmente.
- [ ] `/v1/analyze-batch` procesa `datos_balizas.json` de esquema 1.0.0.
- [ ] Ollama responde con el modelo configurado; no asumir que usar `/v1/analyze-batch` implica que el LLM generó texto si el servicio devuelve un fallback.
- [ ] Se realiza una prueba con doce fotografías y se registran falsos positivos.
- [ ] Las salidas no confunden variación de color con enfermedad.
- [ ] Se verifica privacidad, control de acceso y filtrado de archivos antes de cualquier exposición pública.

## No incluido
Detección automática de TODAS las plantas, segmentación al 95 %, clasificador fitopatológico, integración Laravel/PWA, autenticación de usuarios, colas, almacenamiento multiusuario y despliegue VPS. Son etapas posteriores; este kit es un **ensayo reproducible de ambos servicios**.
