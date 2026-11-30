"""AgroVision AI v0.1: descriptive RGB processing, NOT disease diagnosis."""
from __future__ import annotations
import json
from pathlib import Path
import cv2
import numpy as np

MAX_PIXELS = 25_000_000


def parse_roi(text, width, height):
    if text is None:
        return (0, 0, width, height)
    if isinstance(text, str):
        try:
            values = [float(x.strip()) for x in text.split(",")]
        except ValueError as e:
            raise ValueError("ROI debe ser x1,y1,x2,y2 (coordenadas normalizadas entre 0 y 1)") from e
    else:
        values = list(text)
    if len(values) != 4 or not all(np.isfinite(v) and 0 <= v <= 1 for v in values):
        raise ValueError("ROI debe contener cuatro coordenadas normalizadas entre 0 y 1")
    x1, y1, x2, y2 = values
    if x1 >= x2 or y1 >= y2:
        raise ValueError("ROI invalida: x1<x2 y y1<y2")
    xa, ya = int(x1 * width), int(y1 * height)
    xb, yb = max(xa + 1, int(x2 * width)), max(ya + 1, int(y2 * height))
    return xa, ya, min(width, xb), min(height, yb)


def load_rgb(path):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Imagen no encontrada: {p}")
    if p.stat().st_size > 30 * 1024 * 1024:
        raise ValueError("Archivo supera el limite de 30 MB")
    img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Archivo no es una imagen legible")
    if img.shape[0] * img.shape[1] > MAX_PIXELS:
        raise ValueError("Imagen demasiado grande (>25 MP)")
    return img


def analyze_image(image, roi=None):
    """Return report + visual layers from BGR uint8 image."""
    if not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("Se requiere una imagen RGB/BGR de 3 canales")
    height, width = image.shape[:2]
    if height * width > MAX_PIXELS:
        raise ValueError("Imagen demasiado grande")
    x1, y1, x2, y2 = parse_roi(roi, width, height)
    inside = np.zeros((height, width), dtype=np.uint8)
    inside[y1:y2, x1:x2] = 255
    b, g, r = [channel.astype(np.float32) / 255 for channel in cv2.split(image)]
    # VARI uses visible R, G, B. Avoid unstable denominator: record excluded pixels.
    denom = g + r - b
    stable = np.abs(denom) >= 0.08
    vari = np.full((height, width), np.nan, dtype=np.float32)
    np.divide(g - r, denom, out=vari, where=stable)
    vari = np.clip(vari, -2, 2)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    # Heuristic green cover. High-confidence color filter, NOT semantic crop separation.
    hsv_green = cv2.inRange(hsv, (28, 40, 30), (92, 255, 255)) > 0
    excess_green = (2 * g - r - b) > 0.07
    green = hsv_green & excess_green & (inside > 0)
    if min(height, width) >= 20:
        kernel = np.ones((3, 3), np.uint8)
        green = cv2.morphologyEx(green.astype(np.uint8), cv2.MORPH_OPEN, kernel).astype(bool)
    valid = (inside > 0) & stable
    count_roi = int(np.count_nonzero(inside))
    count_green = int(np.count_nonzero(green))
    valid_green = green & stable
    mean_vari = float(np.mean(vari[valid_green])) if np.any(valid_green) else None
    values = vari[valid_green]
    p10 = float(np.percentile(values, 10)) if values.size else None
    p90 = float(np.percentile(values, 90)) if values.size else None
    # Description only. A spatial change requires field reference/time series.
    result = {
        "schema_version": "0.1.0",
        "project": "AgroVision AI",
        "analysis_type": "rgb_exploratory",
        "image": {"width": width, "height": height},
        "roi_normalized": [round(v, 5) for v in (x1 / width, y1 / height, x2 / width, y2 / height)],
        "metrics": {
            "roi_pixels": count_roi,
            "green_cover_percent_heuristic": round(count_green / count_roi * 100, 2),
            "vari_mean_on_green": round(mean_vari, 4) if mean_vari is not None else None,
            "vari_p10_on_green": round(p10, 4) if p10 is not None else None,
            "vari_p90_on_green": round(p90, 4) if p90 is not None else None,
            "unstable_vari_percent_in_roi": round(100 * (1 - np.count_nonzero(valid) / count_roi), 2),
        },
        "assessment": {
            "diagnosis": "no_concluyente",
            "disease_detected": False,
            "pests_detected": False,
            "pesticide_residue_detected": False,
            "note": "No se ejecuta un detector de patologias. La mascara verde y VARI describen color RGB, no salud vegetal.",
            "recommendation": "Delimitar la parcela y contrastar con fotografias de hojas cercanas y observacion de campo.",
        },
        "limitations": [
            "El color verde puede incluir arboles, maleza y vegetacion ajena al cultivo.",
            "Sombras, exposicion, suelo y cambios de iluminacion alteran las mediciones.",
            "VARI no diagnostica hongos, insectos, estres hidrico ni residuos de pesticidas.",
            "Las diferencias espaciales no implican anomalias agronomicas sin datos de referencia.",
        ],
    }
    original = image.copy()
    overlay = image.copy()
    overlay[green] = (0.55 * overlay[green] + 0.45 * np.array([20, 230, 40])).astype(np.uint8)
    cv2.rectangle(overlay, (x1, y1), (x2-1, y2-1), (255, 160, 10), 2)
    # Heat map only where stable and within ROI; do not miscolor invalid pixels.
    mapping = np.zeros((height, width), dtype=np.uint8)
    mapping[valid] = np.round(np.clip((vari[valid] + 0.5) / 1.0, 0, 1) * 255).astype(np.uint8)
    heat = cv2.applyColorMap(mapping, cv2.COLORMAP_TURBO)
    heat[~valid] = (45, 45, 45)
    heat[inside == 0] = original[inside == 0]
    return result, {"vegetation_overlay.png": overlay, "vari_map.png": heat,
                    "vegetation_mask.png": green.astype(np.uint8) * 255}


def save_output(image_path, output_dir, roi=None):
    img = load_rgb(image_path)
    report, layers = analyze_image(img, roi=roi)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    for filename, layer in layers.items():
        success, encoded = cv2.imencode(".png", layer)
        if not success:
            raise RuntimeError(f"No se pudo codificar {filename}")
        encoded.tofile(str(output / filename))
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
