"""AgroAlerta: evaluation deterministic; optional LLM writes farmer-facing summaries."""
import json, os, urllib.request
from datetime import datetime, timezone

# DEMO thresholds only; adjust with crop stage, soil type, calibration and agronomist.
LIMITS = {'temperature_c':(-10,50),'humidity_rh':(0,100),'soil_moisture_pct':(0,100),'soil_temperature_c':(-10,60)}


def validate(payload):
    if not isinstance(payload,dict): raise ValueError('Se requiere un objeto JSON')
    for key in ('device_id','parcel_id'):
        if not isinstance(payload.get(key),str) or not 1<=len(payload[key])<=80: raise ValueError(f'{key} inválido')
    measurements=payload.get('measurements')
    if not isinstance(measurements,dict): raise ValueError('measurements debe ser objeto')
    valid={}
    for key, value in measurements.items():
        if key not in LIMITS: continue
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not float('-inf')<value<float('inf'):
            raise ValueError(f'Lectura inválida: {key}')
        low,high=LIMITS[key]
        if not low<=value<=high: raise ValueError(f'{key} fuera de rango físico de validación')
        valid[key]=float(value)
    if not valid: raise ValueError('Se requiere al menos una lectura reconocida')
    return valid


def evaluate(measurements):
    alerts=[]
    def add(code,severity,metric,value,threshold,title,evidence,action):
        alerts.append(dict(code=code,severity=severity,metric=metric,value=value,threshold=threshold,title=title,evidence=evidence,recommendation=action))
    if 'soil_moisture_pct' in measurements:
        v=measurements['soil_moisture_pct']
        if v<25: add('SOIL_DRY','high','soil_moisture_pct',v,'<25 % (demo)', 'Lectura baja de humedad del suelo',f'Lectura reportada: {v:g} %. Umbral de demostración: 25 %.','Revisar la sonda y contrastar con inspección del suelo antes de decidir riego.')
        elif v>85: add('SOIL_WET','medium','soil_moisture_pct',v,'>85 % (demo)','Lectura alta de humedad del suelo',f'Lectura reportada: {v:g} %. Umbral de demostración: 85 %.','Comprobar drenaje y confirmar el dato con otra medición.')
    if 'temperature_c' in measurements:
        v=measurements['temperature_c']
        if v>35: add('AIR_HOT','medium','temperature_c',v,'>35 °C (demo)','Temperatura ambiental elevada',f'Lectura: {v:g} °C. Umbral de demostración: 35 °C.','Verificar hora, ubicación y condiciones antes de intervenir.')
    if 'humidity_rh' in measurements:
        v=measurements['humidity_rh']
        if v>90: add('AIR_HUMID','low','humidity_rh',v,'>90 % HR (demo)','Humedad relativa ambiental alta',f'Lectura: {v:g} % HR. Umbral de demostración: 90 %.','Mantener observación; esta lectura aislada no demuestra enfermedad.')
    return alerts


def fallback_message(alerts, measurements):
    if not alerts:
        values=', '.join(f'{k}: {v:g}' for k,v in measurements.items())
        return f'Sin alertas según umbrales de demostración. Últimas lecturas: {values}. Los umbrales deben calibrarse para el cultivo.'
    return ' '.join(f'{a["title"]}: {a["evidence"]} {a["recommendation"]}' for a in alerts)


def ollama_explanation(alerts,measurements):
    if os.getenv('USE_OLLAMA','false').lower() != 'true': return None
    system=('Eres asistente de AgroAlerta. Redacta en español claro, máximo 90 palabras. '
        'Usa SOLO los datos y alertas proporcionados, no inventes diagnósticos, enfermedades, clima ni recomendaciones de pesticidas. '
        'No alteres severidades o umbrales. Explica que son límites de DEMOSTRACIÓN y propone verificar mediciones. '
        'Responde JSON con una sola clave "message" de tipo string.')
    schema={'type':'object','properties':{'message':{'type':'string'}},'required':['message'],'additionalProperties':False}
    body=json.dumps({'model':os.getenv('OLLAMA_MODEL','llama3.2:3b'),'stream':False,'format':schema,
      'messages':[{'role':'system','content':system},{'role':'user','content':json.dumps({'measurements':measurements,'alerts':alerts},ensure_ascii=False)}],
      'options':{'temperature':0.1}},ensure_ascii=False).encode()
    url=os.getenv('OLLAMA_URL','http://127.0.0.1:11434/api/chat')
    # Never accept nonlocal URL without explicit deployment/security review.
    req=urllib.request.Request(url,data=body,headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=12) as resp: result=json.load(resp)
        parsed=json.loads(result['message']['content'])
        msg=parsed.get('message')
        if isinstance(msg,str) and 1<=len(msg)<=700: return msg
    except (OSError,ValueError,KeyError,TypeError): pass
    return None


def analyze(payload):
    measurements=validate(payload)
    alerts=evaluate(measurements)
    message=ollama_explanation(alerts,measurements) or fallback_message(alerts,measurements)
    return {'parcel_id':payload['parcel_id'],'device_id':payload['device_id'],
        'analyzed_at':datetime.now(timezone.utc).isoformat(), 'measurements':measurements,
        'alerts':alerts,'level':('high' if any(a['severity']=='high' for a in alerts) else 'medium' if any(a['severity']=='medium' for a in alerts) else 'low' if alerts else 'ok'),
        'farmer_message':message,'model_used':bool(os.getenv('USE_OLLAMA','false').lower()=='true' and message != fallback_message(alerts,measurements)),
        'disclaimer':'Umbrales ilustrativos; requieren calibración por sensor, suelo, cultivo y etapa fenológica.'}
