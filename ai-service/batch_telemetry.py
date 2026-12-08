"""Procesamiento agregado de la estructura AgroAlerta 1.0.0.
No convierte TDS/EC ni ADC en humedad de suelo. No controla actuadores.
"""
import math
from datetime import datetime, timezone
from engine import evaluate, fallback_message, ollama_explanation, resolve_profile

NODE_FIELDS = (
    ('payload_baliza_climatica', 'telemetria', {'temp_ambiente_promedio_c':'temperature_c','humedad_relativa_promedio_pct':'humidity_rh'}),
    ('payload_baliza_suelo', 'telemetria', {'temp_suelo_c':'soil_temperature_c','humedad_capacitiva_pct':'soil_moisture_pct'}),
    ('payload_nodo_dron', 'telemetria_contacto', {'temp_suelo_c':'soil_temperature_c','humedad_suelo_pct':'soil_moisture_pct'}),
)
MAX_NODES = 3


def _number(value, path, lo=None, hi=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'Valor numérico inválido: {path}')
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        raise ValueError(f'Valor fuera de rango físico: {path}')
    return float(value)


def _alert(code, severity, metric, value, threshold, title, evidence, action):
    return dict(code=code, severity=severity, metric=metric, value=value,
                threshold=threshold, title=title, evidence=evidence, recommendation=action)


def _check_node(node, field, telemetry_field):
    if not isinstance(node, dict):
        raise ValueError(f'{field} debe ser un objeto')
    ident = node.get('nodo_id')
    if not isinstance(ident, str) or not 1 <= len(ident) <= 80:
        raise ValueError(f'{field}.nodo_id inválido')
    telemetry = node.get(telemetry_field)
    if not isinstance(telemetry, dict) or not telemetry:
        raise ValueError(f'{field}.{telemetry_field} debe ser un objeto no vacío')
    if len(telemetry) > 100:
        raise ValueError(f'{field}.{telemetry_field} tiene demasiados campos')
    for key, value in telemetry.items():
        path=f'{field}.{telemetry_field}.{key}'
        if key.endswith(('_pct','_grados')):
            _number(value,path,0,360 if key.endswith('_grados') else 100)
        elif key.endswith(('_c','_hpa','_us_cm','_ppm')):
            _number(value,path)
    state = node.get('estado_sistema',{})
    if not isinstance(state,dict):
        raise ValueError(f'{field}.estado_sistema debe ser un objeto')
    if 'bateria_pct' in state:
        _number(state['bateria_pct'],f'{field}.estado_sistema.bateria_pct',0,100)
    if 'timestamp_unix' in node:
        _number(node['timestamp_unix'],f'{field}.timestamp_unix',0)
    return ident,telemetry,state


def _extra_alerts(node,telemetry,state):
    alerts=[]
    if 'bateria_pct' in state:
        battery=state['bateria_pct']
        if battery < 20:
            alerts.append(_alert('BATTERY_LOW','medium','bateria_pct',battery,'<20 % (demo)',
                'Batería baja',f'Batería indicada: {battery} %.',
                'Verificar alimentación y condiciones de carga del dispositivo.'))
    if 'rssi_wifi' in state:
        rssi=_number(state['rssi_wifi'],'estado_sistema.rssi_wifi',-130,0)
        if rssi < -80:
            alerts.append(_alert('WIFI_WEAK','low','rssi_wifi',rssi,'<-80 dBm (demo)',
                'Señal Wi-Fi débil',f'RSSI: {rssi:g} dBm.',
                'Revisar cobertura y pérdidas de conexión.'))
    if 'lluvia_detectada' in telemetry:
        if not isinstance(telemetry['lluvia_detectada'],bool):
            raise ValueError('lluvia_detectada debe ser booleano')
        if telemetry['lluvia_detectada']:
            alerts.append(_alert('RAIN_DETECTED','low','lluvia_detectada',True,'true',
                'Sensor reporta lluvia', 'El detector reporta presencia de gotas.',
                'Confirmar condiciones locales; no equivale a milímetros de lluvia.'))
    if 'ec_valida_por_riego' in telemetry and not isinstance(telemetry['ec_valida_por_riego'],bool):
        raise ValueError('ec_valida_por_riego debe ser booleano')
    if 'conductividad_ec_us_cm' in telemetry and telemetry.get('ec_valida_por_riego') is False:
        alerts.append(_alert('EC_UNVERIFIED','low','ec_valida_por_riego',False,'true',
                'Lectura EC sin validación contextual', 'El nodo marcó la medición EC como no validada.',
                'Revisar método de medición y calibración antes de interpretar conductividad.'))
    return alerts


def analyze_batch(document):
    if not isinstance(document,dict):
        raise ValueError('Se requiere un objeto JSON')
    if document.get('version_esquema') != '1.0.0':
        raise ValueError('version_esquema no soportada; se espera 1.0.0')
    if document.get('proyecto') != 'AgroAlerta':
        raise ValueError('proyecto inválido; se espera AgroAlerta')
    if 'crop_profile' in document and document['crop_profile'] is not None and not isinstance(document['crop_profile'], str):
        raise ValueError('crop_profile debe ser texto')
    prof_key, _ = resolve_profile(document.get('crop_profile'))

    results=[]
    for field,telemetry_field,field_map in NODE_FIELDS:
        if field not in document:
            continue
        node=document[field]
        ident,telemetry,state=_check_node(node,field,telemetry_field)
        normalized={}
        for src,dst in field_map.items():
            if src in telemetry:
                normalized[dst]=_number(telemetry[src],f'{field}.{src}',
                    0 if dst in ('humidity_rh','soil_moisture_pct') else -10,
                    100 if dst in ('humidity_rh','soil_moisture_pct') else 60 if dst=='soil_temperature_c' else 50)
        alerts=evaluate(normalized, profile_name=prof_key)+_extra_alerts(node,telemetry,state)
        level=('high' if any(a['severity']=='high' for a in alerts)
            else 'medium' if any(a['severity']=='medium' for a in alerts)
            else 'low' if alerts else 'ok')
        results.append({
            'device_id':ident,'tipo_nodo':node.get('tipo_nodo'),
            'timestamp_unix':node.get('timestamp_unix'),
            'measurements':normalized, 'telemetria_original':telemetry,
            'estado_sistema':state,'ubicacion':node.get('ubicacion'),
            'metadatos_adicionales':{k:v for k,v in node.items()
                if k not in ('nodo_id','tipo_nodo','timestamp_unix','ubicacion',telemetry_field,'estado_sistema')},
            'alerts':alerts,'level':level,
            'farmer_message':fallback_message(alerts,normalized) if normalized else
                (' '.join(a['title'] for a in alerts) if alerts else 'Datos registrados; no hay umbrales configurados para estas variables.'),
        })
    if not results:
        raise ValueError('No se encontró ningún payload reconocido (climatica, suelo, dron)')
    if len(results) > MAX_NODES:
        raise ValueError('Demasiados nodos')

    # Un único llamado a Ollama para explicar el conjunto; NO cambia las alertas.
    # Contexto compacto para Qwen. El reporte mantiene la telemetria completa.
    contextual = {
        r['device_id']: {
            'tipo_nodo': r['tipo_nodo'],
            'mediciones': r['measurements'],
            'alertas': r['alerts'],
        } for r in results
    }
    all_alerts=[dict(a,device_id=r['device_id']) for r in results for a in r['alerts']]
    llm_message=ollama_explanation(all_alerts,contextual,profile_name=prof_key)
    fallback=' '.join(f"{r['device_id']}: {r['farmer_message']}" for r in results)
    return {'proyecto':'AgroAlerta', 'version_esquema':'1.0.0',
        'crop_profile':prof_key,
        'analyzed_at':datetime.now(timezone.utc).isoformat(),
        'node_count':len(results),'nodes':results,
        'alerts_total':len(all_alerts),
        'level':('high' if any(r['level']=='high' for r in results) else
                 'medium' if any(r['level']=='medium' for r in results) else
                 'low' if any(r['level']=='low' for r in results) else 'ok'),
        'farmer_message':llm_message or fallback,
        'model_used':llm_message is not None,
        'disclaimer':'Datos y flags reportados por los dispositivos, no verificados físicamente. Umbrales demo, sujetos a calibración. El LLM no activa riego.'}
