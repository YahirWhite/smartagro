"""Development HTTP API. Run locally: uvicorn api:app --host 127.0.0.1 --port 8770"""
from __future__ import annotations
import base64
import hmac
import os
import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from processor import MAX_PIXELS, analyze_image
from auto_leaf import analyze_auto_leaves

app = FastAPI(title="AgroVision AI", version="0.3.0")
MAX_UPLOAD = 30 * 1024 * 1024


def require_api_key(x_agro_key: str = Header(default="", alias="X-Agro-Key")) -> None:
    expected = os.getenv("AGRO_API_KEY", "")
    if not expected or not hmac.compare_digest(x_agro_key, expected):
        raise HTTPException(401, "No autorizado")


@app.get("/health")
def health():
    return {"status": "ok", "service": "agrovision-ai", "version": "0.3.0"}

@app.post("/v1/vision/analyze", dependencies=[Depends(require_api_key)])
async def analyze(file: UploadFile = File(...), roi: str | None = Form(None), include_images: bool = Form(False)):
    if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(415, "Sube JPG, PNG o WEBP")
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "La imagen supera 30 MB")
    img = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "Imagen invalida")
    if img.shape[0] * img.shape[1] > MAX_PIXELS:
        raise HTTPException(413, "Imagen supera 25 MP")
    try:
        report, layers = analyze_image(img, roi=roi)
        auto_report, auto_layers = analyze_auto_leaves(img)
        report["automatic_leaf_review"] = auto_report
        layers.update(auto_layers)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if include_images:
        report["visualizations_base64_png"] = {}
        for name, layer in layers.items():
            ok, enc = cv2.imencode(".png", layer)
            if ok:
                report["visualizations_base64_png"][name] = base64.b64encode(enc.tobytes()).decode("ascii")
    return report


@app.post("/v1/vision/analyze-batch", dependencies=[Depends(require_api_key)])
async def analyze_batch(files: list[UploadFile] = File(...)):
    """Analyze up to 20 images in one HTTP request (no diagnosis or persistence)."""
    if not 1 <= len(files) <= 20:
        raise HTTPException(422, "Envía entre 1 y 20 imágenes")
    results = []
    total_size = 0
    for file in files:
        if file.content_type not in {"image/jpeg", "image/png", "image/webp"}:
            results.append({"filename": file.filename, "status": "error", "error": "Formato no permitido"})
            continue
        data = await file.read(MAX_UPLOAD + 1)
        total_size += len(data)
        if total_size > 150 * 1024 * 1024:
            raise HTTPException(413, "Lote supera 150 MB")
        if len(data) > MAX_UPLOAD:
            results.append({"filename": file.filename, "status": "error", "error": "Imagen supera 30 MB"})
            continue
        try:
            frame = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
            if frame is None or frame.shape[0] * frame.shape[1] > MAX_PIXELS:
                results.append({"filename": file.filename, "status": "error", "error": "Imagen invalida o supera 25 MP"})
                continue
            report, _ = analyze_image(frame)
            auto_report, _ = analyze_auto_leaves(frame)
            report["automatic_leaf_review"] = auto_report
        except (ValueError, cv2.error) as exc:
            results.append({"filename": file.filename, "status": "error", "error": str(exc)})
            continue
        results.append({"filename": file.filename, "status": "ok", "report": report})
    return {"project": "AgroVision AI", "version": "0.3.0", "files_total": len(files),
            "diagnosis": "no_concluyente", "results": results,
            "warning": "Análisis RGB exploratorio; no identifica enfermedad ni insectos."}
