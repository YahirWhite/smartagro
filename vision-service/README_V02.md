# AgroVision AI v0.2 — fotografías del dron

Actualización **aditiva** a v0.1: mantiene `main.py`, `processor.py` y `api.py`, e incorpora `batch.py` y `leaf_review.py`.

## Alcance
- Lote de JPG/PNG/WEBP originales sin modificar.
- VARI y máscara de verdor **exploratorios**, para cada fotografía.
- Regiones de hojas **marcadas manualmente** con polígonos normalizados para estimar áreas de color amarillo/pardo.
- Reporte JSON individual y un `batch_report.json` consolidado.
- **No diagnostica hongos, insectos, fertilizantes, pesticidas ni causas de daño.** No es todavía un clasificador entrenado.
- Las fotos de plátano/banano y otras plantas NO deben etiquetarse con enfermedades del maíz. Tampoco son muestras independientes si muestran la misma planta varias veces.

## Windows (VS Code Git Bash)
Desde `smartagro/vision-service`:

```bash
py -3.12 -m venv .venv
source .venv/Scripts/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
mkdir -p images
# Copia los JPG del dron a images desde Explorador de Windows
python batch.py --input images --output outputs/lote01
python -m json.tool outputs/lote01/batch_report.json
```

Si ya tienes el `.venv` de v0.1, actívalo, no necesitas recrearlo. `python` debe apuntar al entorno activo. Usa Python 3.12 si 3.15 da problemas con librerías.

## macOS (Terminal)
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
mkdir -p images
python batch.py --input images --output outputs/lote01
```

## API de procesamiento múltiple

Con el servicio local `uvicorn api:app --host 127.0.0.1 --port 8770` activo:

```bash
curl -sS -X POST http://127.0.0.1:8770/v1/vision/analyze-batch \
  -F "files=@images/IMG_9895.JPG.jpeg" \
  -F "files=@images/IMG_9896.JPG.jpeg" > vision_batch_api.json
```

Envía entre 1 y 20 imágenes por solicitud. Este endpoint devuelve datos JSON; para guardar máscaras y mapas utiliza el comando `batch.py`.

## Revisión de color SOLO en hojas delimitadas
Para hacer un análisis localizado, crea `leaf_regions.json` con polígonos de la **misma imagen**:

```json
{
  "foto_ejemplo.jpg": [
    {"label": "hoja_1", "polygon": [[0.20, 0.20], [0.55, 0.19], [0.60, 0.54], [0.21, 0.56]]}
  ]
}
```

Coordenadas relativas entre `0` y `1`, en orden alrededor de la hoja. Deben ser dibujadas o ajustadas a la fotografía concreta; el ejemplo NO marca una hoja real. Luego:

```bash
python batch.py --input images --output outputs/con_hojas --regions leaf_regions.json
```

Se creará `leaf_review_overlay.png` y el informe guardará porcentajes exploratorios `yellowish_pixels_percent_heuristic`, `brownish_pixels_percent_heuristic`; no interpretarlos como porcentaje de área enferma. Polígonos imprecisos contaminan los resultados.

## Archivos
```
vision-service/
  batch.py
  leaf_review.py
  processor.py
  main.py
  api.py
  tests/test_batch.py
  README_V02.md
  images/              # fotos originales locales, excluidas de Git
  outputs/             # resultados, excluidos de Git
```

## Git
Añade a `vision-service/.gitignore`:
```
.venv/
images/
outputs/
__pycache__/
*.pyc
```

Antes de hacer commit, revisa `git diff --cached --stat`. **No publiques automáticamente fotos originales ni coordenadas GPS/EXIF** de terceros. Conserva datos originales para trazabilidad sin incorporarlos al repositorio público.

## Siguiente fase
Crear anotaciones validadas por especie y causa, separar entrenamiento y prueba por planta/sesión y comparar modelos CNN con mediciones por clase. Mostrar «no concluyente» cuando no exista certeza.
