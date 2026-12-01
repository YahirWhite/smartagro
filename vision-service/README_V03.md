# AgroVision AI v0.3 — Regiones candidatas de hojas y anomalías cromáticas

## Alcance real

Esta versión incorpora **propuestas automáticas de regiones de vegetación con forma compatible con hojas** usando HSV, operaciones morfológicas y contornos. Marca parches amarillentos y pardos sobre las regiones propuestas y guarda visualizaciones. **No es segmentación semántica de instancias de hojas**, ni es capaz de diferenciar plátano, maíz y maleza por sí misma. Las hojas solapadas suelen fusionarse. No identifica hongos, insectos, pesticidas, deficiencias o enfermedades.

El campo `diagnosis` siempre es `no_concluyente`. El campo `observation_status` toma `revision_visual` cuando hay variaciones de color suficientes y nitidez de imagen aproximada; si no, `no_concluyente`. Las reglas son **heurísticas sin validación agronómica**.

## Instalación

Trabajar desde `smartagro/vision-service` en la rama `feat/AgroVision_AI` y revisar `git status` antes de reemplazar archivos.

Windows, Git Bash:

```bash
cd ~/smartagro/vision-service
# Si tienes otro venv activo: deactivate
py -3.12 -m venv .venv  # solo si todavía no existe
source .venv/Scripts/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

macOS Terminal:

```bash
cd /ruta/a/smartagro/vision-service
python3 -m venv .venv  # solo si todavía no existe
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Analizar todas las fotografías

```bash
mkdir -p images
# Copiar JPG/PNG/WEBP propios a images/; no subas fotografías privadas a Git sin permiso.
python batch.py --input images --output outputs/pruebas_v03
python -m json.tool outputs/pruebas_v03/batch_report.json
```

Por cada foto se generan `report.json`, `vegetation_overlay.png`, `vegetation_mask.png`, `vari_map.png`, **`auto_leaf_overlay.png`** y **`auto_vegetation_regions.png`**. La primera imagen nueva marca regiones candidatas y recuadros en colores de variación; la segunda es una máscara heurística de vegetación.

Dentro de cada `report.json`, revisar `automatic_leaf_review`:

- `region_count`: componentes cromáticos detectados; NO número de hojas.
- `unverified_leaf_candidate_count`: regiones que superan filtros geométricos; NO conteo confiable de hojas.
- `grouped_vegetation_regions`: grupos que podrían incluir varias hojas o maleza.
- `regions_with_color_variation`: regiones con parches de color considerados para revisión; NO lesiones confirmadas.
- `observation_status`: `revision_visual` o `no_concluyente`.
- `diagnosis`: `no_concluyente` en todos los casos.
- `insufficient_evidence_reasons`: advertencias sobre falta de aislamiento o enfoque.

**Nunca** interpretar amarillo/pardo como porcentaje de hongo ni como prueba para usar pesticidas.

## API local

```bash
python -m uvicorn api:app --host 127.0.0.1 --port 8770
```

Abrir http://127.0.0.1:8770/docs . Los endpoints existentes `/v1/vision/analyze` y `/v1/vision/analyze-batch` incorporan `automatic_leaf_review`; `include_images=true` en el primero devuelve los PNG en base64. No habilitar el servidor públicamente sin autenticación, límites y validación adicionales.

## Git

La carpeta `vision-service/images/`, `vision-service/outputs/`, `.venv/` y secretos locales deben estar ignorados. El ZIP no incluye las imágenes originales.

```bash
cd ..
git status
git add vision-service/auto_leaf.py vision-service/batch.py vision-service/api.py vision-service/tests/test_auto_leaf.py vision-service/README_V03.md
git diff --cached --stat
git commit -m "feat(vision): add automatic foliage proposals and color anomaly review"
git push -u origin feat/AgroVision_AI
```

**Siguiente fase:** anotaciones manuales con polígonos de hojas individuales y síntomas, dataset por especie, revisión profesional y entrenamiento de modelo de segmentación (p. ej. Mask R-CNN / YOLO-seg / SAM con adaptación), evaluación en nuevas parcelas y calibración de incertidumbre. Después conectar detecciones con el servicio Qwen existente. No inferir diagnóstico con el LLM a partir de etiquetas cromáticas.
