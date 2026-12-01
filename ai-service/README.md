# AgroAlerta LLM — Parche diagnóstico (Windows / macOS)

Este `engine.py` se basa en el motor original de AgroAlerta AI MVP. Cambia únicamente la comunicación con Ollama: timeout configurable (120 s por defecto) y mensajes de error visibles en la terminal del servicio, manteniendo el fallback.

## Precaución
Antes de copiar, haz copia de `ai-service/engine.py`; si contiene personalizaciones posteriores, aplica solamente el bloque de `ollama_explanation` del parche, no reemplaces todo el archivo. No modifiques `batch_telemetry.py` ni `server.py`.

## En Git Bash
```bash
cd ~/smartagro/ai-service
cp engine.py engine.py.backup
# copiar engine.py de este kit a ai-service tras revisar diferencias
export USE_OLLAMA=true
export OLLAMA_MODEL=qwen3.5:4b
export OLLAMA_TIMEOUT=120
export AGRO_API_KEY='tu-clave-para-desarrollo'
python -u server.py
```

Ollama debe responder por separado en http://127.0.0.1:11434/api/chat. Si el proceso falla, leer terminal del servicio. `model_used: false` indica fallback.
