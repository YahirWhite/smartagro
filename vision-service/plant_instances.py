"""AgroVision v0.4: SAM 2.1 proposals within user-identified plant boxes.

SAM returns object masks, not botanical labels. Filtering generates unverified
leaf proposals; human confirmation is mandatory before any health diagnosis.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

SUPPORTED = {'.jpg', '.jpeg', '.png', '.webp'}


def check_box(box, width, height):
    if len(box) != 4 or not all(isinstance(v, (int, float)) and np.isfinite(v) for v in box):
        raise ValueError('bbox requiere cuatro numeros [x1,y1,x2,y2]')
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        raise ValueError('bbox fuera de los limites de la imagen')
    return x1, y1, x2, y2


def load_plants(path, image_shape):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('plants'), list) or not data['plants']:
        raise ValueError('Se requiere {"plants": [{"plant_id":"planta_01","bbox_xyxy":[...] }]}')
    h, w = image_shape[:2]
    out, ids = [], set()
    for item in data['plants']:
        pid = item.get('plant_id')
        if not isinstance(pid, str) or not pid.strip() or pid in ids:
            raise ValueError('Cada planta necesita plant_id unico')
        ids.add(pid)
        out.append((pid, check_box(item['bbox_xyxy'], w, h)))
    return out


def leaf_color_metrics(bgr, mask):
    """Descriptive HSV percentages INSIDE a proposed mask, never disease rates."""
    if mask.dtype != np.bool_:
        mask = mask.astype(bool)
    pixels = int(mask.sum())
    if not pixels:
        return {'yellowish_percent': 0., 'brownish_percent': 0., 'greenish_percent': 0.}
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    H, S, V = cv2.split(hsv)
    yellow = (H >= 15) & (H <= 34) & (S >= 55) & (V >= 50)
    brown = (H >= 4) & (H <= 22) & (S >= 45) & (V >= 25) & (V <= 175)
    green = (H >= 35) & (H <= 90) & (S >= 35) & (V >= 35)
    return { 'yellowish_percent': round(100 * np.count_nonzero(yellow & mask)/pixels, 2),
             'brownish_percent': round(100 * np.count_nonzero(brown & mask)/pixels, 2),
             'greenish_percent': round(100 * np.count_nonzero(green & mask)/pixels, 2) }


def mask_iou(a, b):
    union = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / union) if union else 1.


def pick_proposals(masks, crop, min_area_percent=.15, max_area_percent=60., max_masks=40):
    """Filter SAM proposals; green filter is only a coarse botanical heuristic."""
    h, w = crop.shape[:2]
    selected = []
    for m in masks:
        if m.shape != (h, w):
            m = cv2.resize(m.astype('uint8'), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
        else:
            m = m.astype(bool)
        area = float(m.mean() * 100)
        if not min_area_percent <= area <= max_area_percent:
            continue
        stats = leaf_color_metrics(crop, m)
        if (stats['greenish_percent'] + stats['yellowish_percent'] + stats['brownish_percent']) < 35:
            continue
        selected.append((m, area, stats))
    selected.sort(key=lambda r: r[1], reverse=True)
    dedup = []
    for item in selected:
        if all(mask_iou(item[0], old[0]) < .75 for old in dedup):
            dedup.append(item)
        if len(dedup) >= max_masks:
            break
    return dedup


def extract_sam_masks(model, crop, imgsz=1024):
    results = model.predict(source=crop, imgsz=imgsz, verbose=False)
    if not results or results[0].masks is None:
        return []
    return [(arr > .5) for arr in results[0].masks.data.cpu().numpy()]


def analyze(image, plants, model, output, imgsz=1024):
    h, w = image.shape[:2]
    result = {'version': '0.4.0', 'image': {'width': w, 'height': h},
              'method': 'SAM2.1_mask_proposals_with_plant_ROI',
              'diagnosis': 'no_concluyente', 'plants': [],
              'note': 'Las mascaras son propuestas no verificadas; no detecta especies, patogenos ni insectos.'}
    view = image.copy()
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    for pid, (x1,y1,x2,y2) in plants:
        crop = image[y1:y2, x1:x2].copy()
        proposals = pick_proposals(extract_sam_masks(model, crop, imgsz=imgsz), crop)
        details = []
        for index, (mask, area, stats) in enumerate(proposals, start=1):
            ys, xs = np.where(mask)
            bx = [int(xs.min()+x1), int(ys.min()+y1), int(xs.max()+x1+1), int(ys.max()+y1+1)]
            globalmask = np.zeros((h,w), np.uint8)
            globalmask[y1:y2, x1:x2] = mask.astype('uint8')*255
            mask_name = f'{pid}_candidate_{index:02d}.png'
            cv2.imwrite(str(output / mask_name), globalmask)
            overlay = view[y1:y2, x1:x2]
            blend = overlay.copy(); blend[mask] = (0,210,255)
            cv2.addWeighted(blend, .27, overlay, .73, 0, dst=overlay)
            cv2.rectangle(view, (bx[0],bx[1]), (bx[2],bx[3]), (0,205,255), 2)
            cv2.putText(view, f'{pid}/H{index:02d}', (bx[0], max(12,bx[1]-5)), cv2.FONT_HERSHEY_SIMPLEX, .65, (10,10,10), 3)
            cv2.putText(view, f'{pid}/H{index:02d}', (bx[0], max(12,bx[1]-5)), cv2.FONT_HERSHEY_SIMPLEX, .65, (255,255,255), 1)
            details.append({'candidate_id':f'{pid}_H{index:02d}', 'bbox_xyxy':bx,
                            'mask_file':mask_name, 'area_percent_of_plant_roi':round(area,2),
                            'color_observations':stats, 'status':'pendiente_revision_humana',
                            'diagnosis':'no_concluyente'})
        cv2.rectangle(view, (x1,y1), (x2,y2), (255,160,50), 3)
        result['plants'].append({'plant_id':pid, 'bbox_xyxy':[x1,y1,x2,y2],
                                 'candidate_count':len(details), 'leaves':details,
                                 'status':'revision_requerida' if details else 'no_concluyente',
                                 'reason':None if details else 'sin_mascaras_verificables'})
    cv2.imwrite(str(output/'plant_leaf_overlay.jpg'), view)
    (output/'plant_report.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    return result


def main():
    p=argparse.ArgumentParser(description='SAM2.1: segmentacion asistida planta por planta')
    p.add_argument('--image',required=True)
    p.add_argument('--plants',required=True,help='JSON con cuadros de plantas en pixeles')
    p.add_argument('--output',required=True)
    p.add_argument('--model',default='sam2.1_t.pt')
    p.add_argument('--imgsz',type=int,default=1024)
    a=p.parse_args()
    if Path(a.image).suffix.lower() not in SUPPORTED:
        p.error('Se requiere imagen JPG, PNG o WEBP')
    frame=cv2.imread(a.image)
    if frame is None:
        p.error('No se pudo leer la imagen')
    plants=load_plants(a.plants, frame.shape)
    try:
        from ultralytics import SAM
    except ImportError:
        p.error('Instala ultralytics: python -m pip install ultralytics')
    model=SAM(a.model)
    report=analyze(frame,plants,model,a.output,imgsz=a.imgsz)
    print(json.dumps({'plants':len(report['plants']),
                      'leaf_proposals':sum(x['candidate_count'] for x in report['plants']),
                      'diagnosis':'no_concluyente', 'output':str(a.output)}, ensure_ascii=False))


if __name__=='__main__':
    main()
