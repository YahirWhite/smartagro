"""Pruebas no destructivas del endpoint de AgroAlerta Agricultor AI.
Uso en Git Bash: python test_agricultor_qwen.py --input datos_balizas.json --quick
No escribe ni cambia el JSON de entrada. No llama actuadores.
"""
import argparse
import copy
import csv
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib import error, request


def enviar(url, payload, key, timeout):
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = request.Request(url, data=body, method='POST', headers={
        'Content-Type': 'application/json', 'X-Agro-Key': key,
    })
    inicio = time.monotonic()
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    except Exception as exc:
        return None, {'error': f'{type(exc).__name__}: {exc}'}, round(time.monotonic() - inicio, 2)
    duracion = round(time.monotonic() - inicio, 2)
    try:
        data = json.loads(raw)
    except ValueError:
        data = {'error': raw[:400].decode('utf-8', errors='replace')}
    return status, data, duracion


def generar_casos(base, completo):
    casos = [('base_original', copy.deepcopy(base), 200, True)]

    contraste = copy.deepcopy(base)
    contraste['payload_baliza_suelo']['telemetria']['humedad_capacitiva_pct'] = 78.0
    contraste['payload_nodo_dron']['telemetria_contacto']['humedad_suelo_pct'] = 12.0
    casos.append(('contraste_humedad', contraste, 200, True))

    if completo:
        sin_alertas = copy.deepcopy(base)
        sin_alertas['payload_baliza_suelo']['telemetria']['humedad_capacitiva_pct'] = 58.0
        sin_alertas['payload_nodo_dron']['telemetria_contacto']['humedad_suelo_pct'] = 55.0
        sin_alertas['payload_baliza_climatica']['telemetria']['lluvia_detectada'] = False
        for field in ('payload_baliza_climatica', 'payload_baliza_suelo', 'payload_nodo_dron'):
            sin_alertas[field]['estado_sistema']['bateria_pct'] = 90
            if 'rssi_wifi' in sin_alertas[field]['estado_sistema']:
                sin_alertas[field]['estado_sistema']['rssi_wifi'] = -60
        sin_alertas['payload_baliza_suelo']['telemetria']['ec_valida_por_riego'] = True
        casos.append(('sin_alertas', sin_alertas, 200, True))

        bateria_lluvia = copy.deepcopy(base)
        bateria_lluvia['payload_baliza_climatica']['estado_sistema']['bateria_pct'] = 12
        bateria_lluvia['payload_baliza_climatica']['telemetria']['lluvia_detectada'] = True
        casos.append(('bateria_baja_lluvia', bateria_lluvia, 200, True))

    invalido = copy.deepcopy(base)
    invalido['payload_baliza_suelo']['telemetria']['humedad_capacitiva_pct'] = 150
    casos.append(('rechazo_humedad_150', invalido, 400, False))
    return casos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='datos_balizas.json')
    ap.add_argument('--url', default='http://127.0.0.1:8765/v1/analyze-batch')
    ap.add_argument('--timeout', type=int, default=210)
    ap.add_argument('--quick', action='store_true', help='Dos casos con LLM + rechazo inválido')
    ap.add_argument('--out', default=None)
    args = ap.parse_args()

    key = os.environ.get('AGRO_API_KEY')
    if not key:
        sys.exit('ERROR: configura AGRO_API_KEY en esta terminal (no la incluyas en argumentos).')

    input_path = Path(args.input)
    if not input_path.is_file():
        sys.exit(f'ERROR: no existe {input_path}')
    with input_path.open(encoding='utf-8') as f:
        base = json.load(f)
    for field in ('payload_baliza_suelo', 'payload_nodo_dron', 'payload_baliza_climatica'):
        if field not in base:
            sys.exit(f'ERROR: falta {field} en los datos de ejemplo.')

    output = Path(args.out or ('pruebas_qwen_' + datetime.now().strftime('%Y%m%d_%H%M%S')))
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    casos = generar_casos(base, not args.quick)
    for name, data, expected_status, expect_llm in casos:
        print(f'\n--- {name} ---', flush=True)
        status, result, seconds = enviar(args.url, data, key, args.timeout)
        with (output / f'{name}.json').open('w', encoding='utf-8') as f:
            json.dump({'request_scenario': name, 'http_status': status, 'duration_s': seconds,
                       'response': result}, f, ensure_ascii=False, indent=2)
        model_used = result.get('model_used') if isinstance(result, dict) else None
        alerts = result.get('alerts_total') if isinstance(result, dict) else None
        msg = result.get('farmer_message') if isinstance(result, dict) else None
        passed = status == expected_status and (not expect_llm or model_used is True)
        rows.append({'escenario': name, 'http': status, 'esperado': expected_status,
                     'duracion_s': seconds, 'alertas': alerts, 'model_used': model_used,
                     'resultado': 'PASS' if passed else 'REVIEW'})
        print(f'HTTP={status}  tiempo={seconds}s  alertas={alerts}  model_used={model_used}')
        if msg:
            print('Análisis:', msg[:600])
        if not passed:
            print('REVISAR:', result.get('error', 'Qwen no confirmó participación o HTTP inesperado'))

    # Prueba de autenticación: se ejecuta una vez y no depende de Ollama.
    name = 'rechazo_clave_invalida'
    status, result, seconds = enviar(args.url, base, key + '_incorrecta', 15)
    rows.append({'escenario': name, 'http': status, 'esperado': 401,
                 'duracion_s': seconds, 'alertas': '', 'model_used': '',
                 'resultado': 'PASS' if status == 401 else 'REVIEW'})
    print(f'\n--- {name} ---\nHTTP={status}  esperado=401')
    with (output / f'{name}.json').open('w', encoding='utf-8') as f:
        json.dump({'http_status': status, 'response': result}, f, ensure_ascii=False, indent=2)

    with (output / 'resumen.csv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print('\nRESUMEN')
    for row in rows:
        print(f"{row['resultado']:6} | {row['escenario']:24} | HTTP {row['http']} | Qwen {row['model_used']}")
    print('Archivos:', output.resolve())
    if any(row['resultado'] != 'PASS' for row in rows):
        sys.exit(1)

if __name__ == '__main__':
    main()
