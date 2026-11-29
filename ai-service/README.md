# AgroAlerta AI — MVP local (reglas + LLM opcional)

## Qué hace
- Valida lecturas de balizas y genera alertas **deterministas**.
- Produce mensaje en español para el agricultor; con Ollama opcional, redacta mejor el mismo diagnóstico.
- Responde JSON para que Laravel guarde historial, evite duplicados y notifique a React/PWA.
- Funciona **sin Ollama** con mensajes de respaldo. No requiere instalar paquetes Python.

## Arranque (Ubuntu / Windows con Python 3.10+)

```bash
# Linux/macOS
export AGRO_API_KEY='cambia-esta-clave-larga-y-aleatoria'
python3 server.py
```

PowerShell:
```powershell
$env:AGRO_API_KEY='cambia-esta-clave-larga-y-aleatoria'
py server.py
```

En otra terminal:
```bash
curl -X POST http://127.0.0.1:8765/v1/analyze -H 'Content-Type: application/json' -H 'X-Agro-Key: cambia-esta-clave-larga-y-aleatoria' --data-binary @example.json
```

PowerShell (sin `curl` alias):
```powershell
$headers = @{ 'X-Agro-Key' = 'cambia-esta-clave-larga-y-aleatoria' }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/v1/analyze -Headers $headers -ContentType 'application/json' -InFile example.json
```

## LLM local opcional

Instalar Ollama en el equipo Edge, descargar un modelo compatible con español (por ejemplo `ollama pull llama3.2:3b`), después activar:

```bash
export USE_OLLAMA=true
export OLLAMA_MODEL='llama3.2:3b'
# por defecto http://127.0.0.1:11434/api/chat
python3 server.py
```

No se necesita entrenar un modelo desde cero. Se usa Ollama mediante `/api/chat` con salida JSON estructurada, tiempo máximo de 12 s y fallback a mensajes deterministas. Los umbrales no los inventa el modelo: salen de `engine.py`.

## Integración con Laravel Edge

1. ESP32 transmite mediciones a Laravel por endpoint autenticado. Laravel valida identidad del dispositivo, fecha, valores y procedencia.
2. Laravel guarda la lectura en PostgreSQL, con ID único y unidad explícita.
3. Un **Job de Laravel en cola** llama `/v1/analyze` con HTTP y clave secreta; ver `laravel/AgroAlertaClient.php`.
4. Laravel persiste alertas: `id`, `parcel_id`, `device_id`, `reading_id`, `code`, `severity`, `status`, `created_at`, `notification_sent_at`; índice único `(reading_id, code)`.
5. Laravel define deduplicación entre lecturas, ventanas de silencio, reglas de entrega y envía notificaciones PWA/SSE/Push con reintentos.
6. Si se pierde internet, Edge guarda alertas y al sincronizar VPS aplica identificadores idempotentes. No guardar secretos en el ESP32 ni exponer la API de Ollama a internet.

## Limitaciones y seguridad

- Las reglas de 25%, 85%, 35°C y 90% HR son **umbrales arbitrarios para demostración**, NO recomendaciones agrícolas calibradas.
- `soil_moisture_pct` solo debe usarse con un sensor debidamente calibrado. Un AB054 resistivo no entrega un porcentaje volumétrico fiable: para él, reportar `raw_adc` con algoritmo y calibración propios; esta API por defecto ignorará `raw_adc`.
- No realiza predicciones ni diagnóstico de enfermedades/plagas, tampoco decide automáticamente riego, fertilización o pesticidas.
- Las salidas del LLM no deben modificar el nivel de alerta ni disparar acciones físicas.
- La respuesta incluye `model_used` para distinguir la redacción con LLM del fallback.
- La API escucha solo en localhost por defecto. Proteja autenticación, TLS, rate limiting, secretos y logs antes de cualquier despliegue de red.
- El MVP no implementa almacenamiento, cola, idempotencia ni envío Push: corresponden a Laravel.
- El endpoint acepta como máximo 16 KiB por lectura.

## Pruebas

```bash
python3 -m unittest discover -s tests -v
```
