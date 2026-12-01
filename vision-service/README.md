# AgroVision AI — Procesamiento RGB exploratorio

## Qué hace
- Calcula cobertura verde heurística (filtro HSV + ExG) y mapa/estadísticas VARI sobre imágenes RGB (`JPG`, `PNG`, `WEBP`).
- Permite delimitar una región de interés normalizada (`roi`: `x1,y1,x2,y2`) y exportar capas visuales (`vegetation_overlay.png`, `vari_map.png`, `vegetation_mask.png`).
- Incluye revisión cromática manual por polígonos (`leaf_review.py`) y procesamiento por lotes en CLI (`batch.py`) o vía HTTP (`api.py`).
- **No diagnostica enfermedades, plagas ni residuos de pesticidas** (`diagnosis: "no_concluyente"`).

## Instalación (Python 3.10+)

```bash
cd vision-service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

En Windows (PowerShell):
```powershell
cd vision-service
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Arranque de la API HTTP

```bash
export AGRO_API_KEY='cambia-esta-clave-larga-y-aleatoria'
uvicorn api:app --host 127.0.0.1 --port 8770
```

Prueba rápida:
```bash
curl -s http://127.0.0.1:8770/health
curl -s -X POST http://127.0.0.1:8770/v1/vision/analyze \
  -H 'X-Agro-Key: cambia-esta-clave-larga-y-aleatoria' \
  -F 'file=@ruta/a/imagen.jpg' \
  -F 'include_images=false'
```

## Uso por lotes (CLI)

```bash
python3 batch.py --input images --output outputs/lote01
python3 batch.py --input images --output outputs/lote01 --regions leaf_regions.json
```

## Limitaciones y seguridad

- Tamaño máximo por imagen: `30 MB` y `25 MP` (`MAX_PIXELS = 25_000_000`).
- El endpoint `/v1/vision/analyze-batch` acepta entre `1` y `20` archivos y hasta `150 MB` en total.
- Todos los endpoints `/v1/vision/*` requieren el header `X-Agro-Key` configurado en `AGRO_API_KEY`.
- Las métricas VARI y porcentajes de color son descriptivos y dependen de iluminación, sombras y encuadre.

## Pruebas

```bash
python3 -m unittest discover -s tests -v
```
