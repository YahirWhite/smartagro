"""Extended local AgroVision API; original routes remain available.
Run: python -m uvicorn api_instances:app --host 127.0.0.1 --port 8770
"""
from __future__ import annotations
import base64
import json
import tempfile
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
from fastapi import File, Form, HTTPException, UploadFile
from api import app  # preserve existing v0.3 routes
from plant_instances import analyze, check_box

MAX_UPLOAD = 30 * 1024 * 1024

@lru_cache(maxsize=1)
def get_model():
    try:
        from ultralytics import SAM
    except ImportError as exc:
        raise RuntimeError('Instala ultralytics: python -m pip install ultralytics') from exc
    return SAM('sam2.1_t.pt')


@app.post('/v1/vision/plant-instances')
async def plant_instances(file: UploadFile = File(...), plants_json: str = Form(...),
                          include_overlay: bool = Form(False), imgsz: int = Form(1024)):
    """Guided plant ROI; returns unverified SAM2.1 proposals and anomaly color stats."""
    if file.content_type not in {'image/jpeg','image/png','image/webp'}:
        raise HTTPException(415, 'Solo JPG, PNG o WEBP')
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, 'Imagen mayor a 30 MB')
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.shape[0]*img.shape[1] > 25_000_000:
        raise HTTPException(413, 'Imagen invalida o mayor a 25 MP')
    if not 256 <= imgsz <= 1536:
        raise HTTPException(422, 'imgsz debe estar entre 256 y 1536')
    try:
        parsed=json.loads(plants_json)
        if not isinstance(parsed,dict) or not isinstance(parsed.get('plants'),list) or not 1 <= len(parsed['plants']) <= 12:
            raise ValueError('plants debe contener entre 1 y 12 regiones')
        ids=set(); rois=[]
        for item in parsed['plants']:
            pid=item['plant_id']
            if not isinstance(pid,str) or not pid or pid in ids:
                raise ValueError('plant_id debe ser unico y no vacio')
            ids.add(pid)
            rois.append((pid,check_box(item['bbox_xyxy'],img.shape[1],img.shape[0])))
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, f'plants_json invalido: {exc}') from exc
    try:
        model=get_model()
        with tempfile.TemporaryDirectory() as tmp:
            report=analyze(img, rois, model, tmp, imgsz=imgsz)
            if include_overlay:
                overlay=Path(tmp,'plant_leaf_overlay.jpg').read_bytes()
                report['overlay_base64_jpeg']=base64.b64encode(overlay).decode('ascii')
            # Masks omitted by default to keep HTTP response small.
            for plant in report['plants']:
                for leaf in plant['leaves']:
                    leaf['mask_file']=None
            return report
    except Exception as exc:
        import traceback

        print("\n[AgroVision] ERROR DURANTE INFERENCIA SAM", flush=True)
        traceback.print_exc()

        raise HTTPException(
            status_code=503,
            detail="No se pudo ejecutar el modelo SAM; consulta logs del servidor"
        ) from exc
