"""Batch analyze local JPG/PNG/WEBP imagery, optionally with manual leaf polygons.

Windows Git Bash/macOS:
  python batch.py --input images --output outputs/lote01
  python batch.py --input images --output outputs/lote01 --regions leaf_regions.json
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import cv2
from processor import load_rgb, analyze_image
from leaf_review import analyze_leaf_polygons
from auto_leaf import analyze_auto_leaves

SUFFIXES={'.jpg', '.jpeg', '.png', '.webp'}

def run_batch(input_dir, output_dir, regions_path=None):
    inp, out = Path(input_dir), Path(output_dir)
    if not inp.is_dir():
        raise ValueError(f'Carpeta no encontrada: {inp}')
    if regions_path is not None:
        regions = json.loads(Path(regions_path).read_text(encoding='utf-8'))
        if not isinstance(regions, dict):
            raise ValueError('El archivo de regiones debe ser un objeto JSON')
    else:
        regions = {}
    photos = sorted(p for p in inp.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES)
    if not photos:
        raise ValueError('No se encontraron imágenes JPG, PNG o WEBP')
    if len(photos) > 500:
        raise ValueError('Maximo 500 imágenes por lote')
    out.mkdir(parents=True,exist_ok=True)
    reports=[]
    for photo in photos:
        label=photo.name
        target=out/photo.stem
        try:
            img=load_rgb(photo)
            report,layers=analyze_image(img)
            auto_report,auto_layers=analyze_auto_leaves(img)
            layers.update(auto_layers)
            report["automatic_leaf_review"]=auto_report
            entries=regions.get(label,[])
            if entries:
                leaf_results, overlay=analyze_leaf_polygons(img,entries)
                layers['leaf_review_overlay.png']=overlay
                report['leaf_regions'] = leaf_results
            else:
                report['leaf_regions'] = []
                report['leaf_review_status']='sin_regiones_marcadas'
            report['source_filename']=label
            report['assessment']['diagnosis']='no_concluyente'
            target.mkdir(parents=True,exist_ok=True)
            for name, layer in layers.items():
                success, encoded=cv2.imencode('.png',layer)
                if not success:
                    raise RuntimeError('Error al codificar '+name)
                encoded.tofile(str(target/name))
            (target/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            reports.append({'file':label,'status':'ok','report':str((target/'report.json').relative_to(out)),
                            'green_cover_heuristic_pct':report['metrics']['green_cover_percent_heuristic'],
                            'leaf_regions_reviewed':len(report['leaf_regions']),
                            'automatic_candidates':auto_report['unverified_leaf_candidate_count'],
                            'visual_observation':auto_report['observation_status']})
        except (ValueError, OSError, RuntimeError, cv2.error) as error:
            reports.append({'file':label,'status':'error','message':str(error)})
    summary={'project':'AgroVision AI','version':'0.3.0','analysis_type':'exploratory_rgb_batch',
             'files_total':len(photos),'files_ok':sum(x['status']=='ok' for x in reports),
             'files_error':sum(x['status']=='error' for x in reports),
             'diagnosis':'no_concluyente',
             'warning':'Fotos de la misma planta o vuelo NO son ejemplos independientes para evaluar precisión. Los porcentajes se refieren a color, no a enfermedad.',
             'files':reports}
    (out/'batch_report.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')
    return summary

def main():
    parser=argparse.ArgumentParser(description='AgroVision AI v0.2 procesamiento por lotes')
    parser.add_argument('--input',required=True,help='Carpeta con fotografías')
    parser.add_argument('--output',default='outputs/lote')
    parser.add_argument('--regions',help='JSON opcional de polígonos manuales por archivo')
    args=parser.parse_args()
    result=run_batch(args.input,args.output,args.regions)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
