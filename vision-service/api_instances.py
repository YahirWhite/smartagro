"""Extended local AgroVision API; original routes remain available.
Run: python -m uvicorn api_instances:app --host 127.0.0.1 --port 8770
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path

from fastapi import Depends, File, Form, HTTPException, UploadFile

from api import app, check_rate_limit, decode_validated_upload, logger, require_api_key
from plant_instances import analyze, check_box

_SAM_CONCURRENCY = max(1, min(int(os.getenv("SAM_MAX_CONCURRENCY", "1")), 4))
_SAM_SEMAPHORE = threading.BoundedSemaphore(_SAM_CONCURRENCY)


@lru_cache(maxsize=1)
def get_model():
    try:
        from ultralytics import SAM
    except ImportError as exc:
        raise RuntimeError("Instala ultralytics: python -m pip install ultralytics") from exc
    return SAM("sam2.1_t.pt")


@app.post(
    "/v1/vision/plant-instances",
    dependencies=[Depends(require_api_key), Depends(check_rate_limit)],
)
async def plant_instances(
    file: UploadFile = File(...),
    plants_json: str = Form(...),
    include_overlay: bool = Form(False),
    imgsz: int = Form(1024),
):
    """Guided plant ROI; returns unverified SAM2.1 proposals and anomaly color stats."""
    img = await decode_validated_upload(file)
    if not 256 <= imgsz <= 1536:
        raise HTTPException(422, "imgsz debe estar entre 256 y 1536")
    try:
        parsed = json.loads(plants_json)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("plants"), list) or not 1 <= len(parsed["plants"]) <= 12:
            raise ValueError("plants debe contener entre 1 y 12 regiones")
        ids = set()
        rois = []
        for item in parsed["plants"]:
            pid = item["plant_id"]
            if not isinstance(pid, str) or not pid or pid in ids:
                raise ValueError("plant_id debe ser unico y no vacio")
            ids.add(pid)
            rois.append((pid, check_box(item["bbox_xyxy"], img.shape[1], img.shape[0])))
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, f"plants_json invalido: {exc}") from exc

    queue_timeout = max(1.0, min(float(os.getenv("SAM_QUEUE_TIMEOUT", "30")), 120.0))
    if not _SAM_SEMAPHORE.acquire(timeout=queue_timeout):
        logger.warning("Cola de inferencia SAM saturada (>%.1fs)", queue_timeout)
        raise HTTPException(status_code=503, detail="Servidor SAM ocupado; reintenta en unos segundos")

    t0 = time.monotonic()
    try:
        model = get_model()
        with tempfile.TemporaryDirectory() as tmp:
            report = analyze(img, rois, model, tmp, imgsz=imgsz)
            if include_overlay:
                overlay = Path(tmp, "plant_leaf_overlay.jpg").read_bytes()
                report["overlay_base64_jpeg"] = base64.b64encode(overlay).decode("ascii")
            for plant in report["plants"]:
                for leaf in plant["leaves"]:
                    leaf["mask_file"] = None
            logger.info("POST /v1/vision/plant-instances -> 200 (%.1f ms) plants=%d", (time.monotonic() - t0) * 1000, len(rois))
            return report
    except Exception as exc:
        logger.exception("Error durante inferencia SAM")
        raise HTTPException(
            status_code=503,
            detail="No se pudo ejecutar el modelo SAM; consulta logs del servidor",
        ) from exc
    finally:
        _SAM_SEMAPHORE.release()
