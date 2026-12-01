"""Exploratory color review of MANUALLY outlined leaves. Not a disease model."""
from __future__ import annotations
import cv2
import numpy as np


def analyze_leaf_polygons(image, polygons):
    """Return per-leaf color summaries and a drawing, using normalized coordinates."""
    h, w = image.shape[:2]
    overlay = image.copy()
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    # Heuristic discoloration, not a biological classification.
    # HSV H in OpenCV: brownish 4..21 (dark/medium V), yellowish 17..36 excluding brown.
    hue, sat, val = cv2.split(hsv)
    brown = (hue >= 4) & (hue < 22) & (sat >= 40) & (val >= 30) & (val < 180)
    yellow = (hue >= 17) & (hue <= 36) & (sat >= 45) & (val >= 90) & ~brown
    records = []
    if not isinstance(polygons, list) or len(polygons) > 100:
        raise ValueError("leaf_polygons debe ser una lista de hasta 100 regiones")
    for i, region in enumerate(polygons):
        name = region.get('label', f'hoja_{i+1}') if isinstance(region, dict) else f'hoja_{i+1}'
        vertices = region.get('polygon') if isinstance(region, dict) else None
        if not isinstance(vertices, list) or len(vertices) < 3 or len(vertices) > 100:
            raise ValueError(f"Poligono invalido en {name}")
        coords = np.asarray(vertices, dtype=float)
        if coords.shape != (len(vertices), 2) or not np.isfinite(coords).all() or (coords < 0).any() or (coords > 1).any():
            raise ValueError(f"Coordenadas invalidas en {name}; rango [0,1]")
        pts = np.rint(coords * [w-1, h-1]).astype(np.int32)
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(mask, [pts], 1)
        area = int(mask.sum())
        if area < 100:
            raise ValueError(f"Region demasiado pequena en {name}")
        # Do not interpret single frames as diagnosis, stress severity, or probabilities.
        records.append({
            'label': str(name)[:80],
            'pixels': area,
            'yellowish_pixels_percent_heuristic': round(float((yellow & (mask > 0)).sum()) / area * 100, 2),
            'brownish_pixels_percent_heuristic': round(float((brown & (mask > 0)).sum()) / area * 100, 2),
            'interpretation': 'variacion_cromatica_para_revision',
        })
        cv2.polylines(overlay, [pts], True, (255, 0, 255), 3)
        x, y = pts[0]
        cv2.putText(overlay, str(name)[:20], (int(x), max(20, int(y)-6)), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255,0,255), 2)
    return records, overlay
