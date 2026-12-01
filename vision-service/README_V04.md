# AgroVision AI v0.4 — Segmentación asistida por planta

**Qué es:** complemento para `vision-service` v0.3 que usa **SAM 2.1 Tiny** en los rectángulos de plantas seleccionados por el usuario. SAM devuelve **propuestas de máscaras de objetos**, que se filtran por color y tamaño. No son hojas botánicamente confirmadas; las máscaras deben revisarse y corregirse.

**Importante:** no ofrece ni garantiza 95 % de exactitud. No diagnostica hongos, plagas ni residuos de pesticidas. Un mismo ejemplar fotografiado repetidas veces NO cuenta como nuevas muestras independientes para validar el modelo.

## Windows — VS Code Git Bash

```bash
cd ~/smartagro/vision-service
source .venv/Scripts/activate
python -m pip install ultralytics
python -m unittest discover -s tests -v
```

## macOS — Terminal

```bash
cd /ruta/al/repositorio/vision-service
source .venv/bin/activate
python -m pip install ultralytics
python -m unittest discover -s tests -v
```

### Crear zonas de plantas

Abre una fotografía original en un editor que muestre coordenadas en píxeles y marca una caja **por planta**. Crea `plants.json` con sus cuadros en el orden `[izquierda, arriba, derecha, abajo]`, en píxeles **de la fotografía original**. Se incluye `plants.example.json` solo para mostrar el formato; sus coordenadas **no están anotadas ni validadas** para una planta real.

```json
{"plants": [{"plant_id": "planta_01", "bbox_xyxy": [400, 180, 3600, 2850]}]}
```

### Ejecutar

```bash
python plant_instances.py --image images/IMG_9895.JPG.jpeg --plants plants.json --output outputs/sam_planta_01
```

**Primer uso:** Ultralytics puede descargar pesos `sam2.1_t.pt` y necesita conexión a Internet. El modelo SAM puede ser **lento en CPU**; usar GPU puede mejorar desempeño. Si la RAM es limitada, utiliza una región menor y `--imgsz 640` para un ensayo exploratorio.

**Salida:** `plant_report.json`, `plant_leaf_overlay.jpg`, y máscaras binarias `planta_01_candidate_XX.png` por candidato. Los porcentajes de amarillo/pardo son medidas de color **dentro de cada máscara propuesta**, no porcentajes de enfermedad. Una propuesta puede corresponder a partes de hoja, hojas superpuestas u otros elementos.

### Evaluar 95 %

Un revisor anota máscaras binarias de hojas reales sobre fotografías independientes. Compara cada máscara predicha contra la anotación con:

```bash
python segmentation_metrics.py --prediction outputs/sam_planta_01/planta_01_candidate_01.png --truth labels/hoja_01.png
```

El objetivo de 0.95 debe definirse (ejemplo: Dice medio ≥0.95) y además medir **recall de hojas**, IoU, cantidad de falsos positivos y resultados por especie/plantación. Dice ≥0.95 para una máscara aislada no demuestra 95 % para todas las hojas. Idealmente contar con >30 fotografías de distintas plantas/parcela/iluminación y múltiples hojas etiquetadas; estas 12 fotos del mismo sitio sirven para piloto, no para certificación.

### Integración segura con LLM

No enviar la foto a un LLM de texto esperando máscaras. Entregar `plant_report.json` como contexto estructurado a `ai-service`/Qwen **después** de revisar las máscaras. Qwen redacta observaciones y solicita inspección, no valida segmentaciones ni emite un diagnóstico confirmado. Para automatizar la elección de plantas necesitaremos un detector de instancias entrenado y validado por especie, o un modelo de segmentación guiada por conceptos que se evalúe sobre fotos reales.

**Licencias:** revisar pesos y términos de Ultralytics y Meta antes de distribuir un producto comercial.

### API compatible con la v0.3 (Windows/macOS)

Detén la API anterior antes de levantar esta (ambas usan puerto 8770):

```bash
python -m uvicorn api_instances:app --host 127.0.0.1 --port 8770
```

En `http://127.0.0.1:8770/docs`, el nuevo endpoint `POST /v1/vision/plant-instances` recibe `file`, `plants_json` (texto JSON) y `include_overlay=true`. Selecciona la foto, pega el JSON de regiones y ejecuta. También conserva las rutas originales de `api.py`. `overlay_base64_jpeg` contiene la visualización; la API no guarda las máscaras en disco, a diferencia del comando CLI.

Ejemplo de Git Bash desde `vision-service`:

```bash
curl -sS -X POST http://127.0.0.1:8770/v1/vision/plant-instances \
 -F "file=@images/IMG_9895.JPG.jpeg" \
 -F 'plants_json={"plants":[{"plant_id":"planta_01","bbox_xyxy":[400,180,3600,2850]}]}' \
 -F 'include_overlay=false' > resultado_instancias.json
python -m json.tool resultado_instancias.json
```

**Atención:** la API es solo para `127.0.0.1` en desarrollo; aún no tiene autenticación, trabajos asíncronos ni revisión de máscaras en la PWA. Si falla la primera carga, inspecciona la terminal del servicio (los pesos SAM se descargan allí). En servidores con varias peticiones simultáneas se requiere cola y límites de cómputo.
