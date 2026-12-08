#!/usr/bin/env python3
"""MVP local E2E, sin dependencias externas. No controla actuadores."""
import argparse, base64, json, os, secrets, sys, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path


def request_json(url, method='GET', data=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw)
    except urllib.error.HTTPError as ex:
        body = ex.read(8192).decode('utf-8', errors='replace')
        try: detail = json.loads(body)
        except ValueError: detail = {'detail': body}
        return ex.code, detail


def multipart(fields, files):
    boundary='agro-'+secrets.token_hex(12)
    output=[]
    def add(val): output.append(val if isinstance(val,bytes) else val.encode())
    for key,value in fields.items():
        add(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n')
    for key, filename, mime, content in files:
        add(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n')
        add(content)
        add('\r\n')
    add(f'--{boundary}--\r\n')
    return b''.join(output),f'multipart/form-data; boundary={boundary}'


def safe_summary(vision, telemetry):
    plants = vision.get('plants', []) if isinstance(vision,dict) else []
    if not isinstance(plants,list): plants=[]
    return {'version':'mvp-0.1','created_at':datetime.now(timezone.utc).isoformat(),
            'diagnosis':'no_concluyente',
            'vision':{'model_version':vision.get('version') if isinstance(vision,dict) else None,
                      'plant_count':len(plants),
                      'candidate_count':sum(p.get('candidate_count',0) for p in plants if isinstance(p,dict)),
                      'plants':plants,
                      'diagnosis':vision.get('diagnosis','no_concluyente') if isinstance(vision,dict) else 'no_concluyente'},
            'agriculturist':{'available':telemetry is not None,'report':telemetry},
            'limitations':['Mascaras candidatas sin validacion humana','Color RGB no confirma hongos ni plagas',
                           'El analisis LLM se limita al servicio existente de telemetria; no se invoca un VLM ni se crea un diagnostico fusionado'],
            'ready_for_field_decisions':False}


def execute(args):
    basev=args.vision_url.rstrip('/'); basea=args.ai_url.rstrip('/')
    errors=[]; checks={}
    try:
        status,schema=request_json(basev+'/openapi.json',timeout=8)
        checks['vision_api']=status==200 and '/v1/vision/plant-instances' in schema.get('paths',{})
        if not checks['vision_api']: errors.append('API de vision no expone /v1/vision/plant-instances')
    except Exception as ex:
        checks['vision_api']=False; errors.append('No responde Vision: '+str(ex))
    try:
        status,health=request_json(basea+'/health',timeout=8)
        checks['ai_api']=status==200 and health.get('status')=='ok'
        if not checks['ai_api']: errors.append('API de agricultor /health no es OK')
    except Exception as ex:
        checks['ai_api']=False; errors.append('No responde Agricultor: '+str(ex))
    vision=None; telemetry=None
    if args.image and args.plants:
        if not checks.get('vision_api'):
            errors.append('Segmentacion omitida: API vision no disponible')
        elif not args.api_key:
            errors.append('Falta AGRO_API_KEY para invocar Vision')
        else:
            image=Path(args.image); plants=Path(args.plants)
            if image.stat().st_size>30*1024*1024: raise ValueError('Imagen superior a 30 MB')
            obj=json.loads(plants.read_text(encoding='utf-8'))
            if not isinstance(obj,dict) or not isinstance(obj.get('plants'),list) or not obj['plants']:
                raise ValueError('plants.json requiere plants no vacio')
            mime={'.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp'}.get(image.suffix.lower())
            if not mime: raise ValueError('Formato de imagen no permitido')
            body,content_type=multipart({'plants_json':json.dumps(obj,ensure_ascii=False),'include_overlay':'true','imgsz':str(args.imgsz)},
                          [('file',image.name,mime,image.read_bytes())])
            status,payload=request_json(basev+'/v1/vision/plant-instances','POST',body,
                          {'Content-Type':content_type,'X-Agro-Key':args.api_key},args.timeout)
            if status==200:
                vision=payload; checks['vision_inference']=True
            else:
                checks['vision_inference']=False; errors.append(f'Vision HTTP {status}: {str(payload)[:500]}')
    if args.telemetry:
        if not checks.get('ai_api'):
            errors.append('Telemetria omitida: API agricultor no disponible')
        elif not args.api_key:
            errors.append('Falta AGRO_API_KEY; nunca uses una clave real en los argumentos de terminal')
        else:
            obj=json.loads(Path(args.telemetry).read_text(encoding='utf-8'))
            body=json.dumps(obj,ensure_ascii=False).encode('utf-8')
            status,payload=request_json(basea+'/v1/analyze-batch','POST',body,
                            {'Content-Type':'application/json','X-Agro-Key':args.api_key},args.timeout)
            if status==200:
                telemetry=payload; checks['telemetry_inference']=True
            else:
                checks['telemetry_inference']=False; errors.append(f'Agricultor HTTP {status}: {str(payload)[:500]}')
    if vision or telemetry:
        out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
        if vision and 'overlay_base64_jpeg' in vision:
            try:
                (out/'overlay.jpg').write_bytes(base64.b64decode(vision.pop('overlay_base64_jpeg'),validate=True))
            except Exception as ex: errors.append('No se pudo extraer overlay: '+str(ex))
        (out/'mvp_report.json').write_text(json.dumps(safe_summary(vision or {},telemetry),ensure_ascii=False,indent=2),encoding='utf-8')
        print('Informe:',out/'mvp_report.json')
        if (out/'overlay.jpg').exists(): print('Overlay:',out/'overlay.jpg')
    print('Verificaciones:',json.dumps(checks,ensure_ascii=False))
    for err in errors: print('ERROR:',err,file=sys.stderr)
    return 0 if not errors and all(checks.values()) else 1


def main():
    parser=argparse.ArgumentParser(description='Prueba de integracion local AgroAlerta (sin VPS)')
    parser.add_argument('--vision-url',default='http://127.0.0.1:8770')
    parser.add_argument('--ai-url',default='http://127.0.0.1:8765')
    parser.add_argument('--image'); parser.add_argument('--plants'); parser.add_argument('--telemetry')
    parser.add_argument('--imgsz',type=int,default=768)
    parser.add_argument('--timeout',type=int,default=180)
    parser.add_argument('--out',default='outputs/mvp_integration')
    args=parser.parse_args()
    args.api_key=os.getenv('AGRO_API_KEY','')
    if bool(args.image)!=bool(args.plants): parser.error('--image y --plants deben usarse juntos')
    return execute(args)

if __name__=='__main__': sys.exit(main())
