# AgroAlerta AI: análisis de JSON integral

Esta ampliación acepta el esquema AgroAlerta `1.0.0` con los bloques `payload_baliza_climatica`, `payload_baliza_suelo` y `payload_nodo_dron` en **una sola solicitud**.

## Windows / Git Bash en VS Code

Desde `ai-service`:

```bash
source .venv/Scripts/activate
export AGRO_API_KEY="agroalerta-desarrollo-local"
export USE_OLLAMA=true
export OLLAMA_MODEL="qwen3.5:4b"
python -u server.py
```

En una segunda terminal Git Bash dentro de `ai-service`:

```bash
curl -sS -X POST http://127.0.0.1:8765/v1/analyze-batch \
  -H "Content-Type: application/json" \
  -H "X-Agro-Key: agroalerta-desarrollo-local" \
  --data-binary @datos_balizas.json > reporte_balizas.json
python -m json.tool reporte_balizas.json
```

Si aún no tienes `datos_balizas.json`, prueba con `datos_balizas_ejemplo.json` (sin coordenadas reales).

## macOS

Mismos comandos, excepto activar el entorno con `source .venv/bin/activate` y usar `python3` si tu Python se llama así.

## Diseño

- Se mantiene `/v1/analyze` para lecturas unitarias.
- `/v1/analyze-batch` acepta un JSON completo (máximo 256 KiB), hasta los tres tipos de bloque definidos en esquema 1.0.0.
- Analiza variables comprendidas por el motor de reglas; conserva **todas** las mediciones originales, variables de estado y metadatos extras en la respuesta para futuras reglas. No significa que todas las variables tengan alertas configuradas.
- Un único llamado opcional a Ollama redacta un resumen del lote; si falla, se conserva un mensaje determinista. Los resultados de alerta son calculados antes del LLM.
- La respuesta no almacena datos ni envía notificaciones a usuarios. Laravel debe encargarse de persistencia, deduplicación y notificaciones.
- No utilizar `micro_riego_activado` para ordenar riego: solo es una declaración del JSON.
- Los umbrales son ilustrativos y requieren calibración agronómica; ni la medición EC ni el porcentaje del suelo están verificados físicamente.
- No exponer la API en la red o internet con esta autenticación de desarrollo.

Pruebas: `python -m unittest discover -s tests -v`.
