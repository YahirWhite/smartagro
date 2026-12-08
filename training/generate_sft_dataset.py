"""Generador de dataset SFT/QLoRA curado y verificado contra guardrails anti-falsos-positivos.

Genera ejemplos balanceados (40% prevención de falsos positivos / abstención + 60% alertas reales)
validados automáticamente por `engine.validate_llm_output`.

Uso:
    python training/generate_sft_dataset.py --count 150
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai-service"))

from engine import evaluate, load_crop_profiles, validate_llm_output  # noqa: E402

SYSTEM_PROMPT = (
    "Eres AgroAlerta AI, asistente de análisis agronómico. "
    "Responde EXCLUSIVAMENTE en español y en JSON con una única clave \"message\" (string). "
    "Usa solo cifras presentes en la entrada, prioriza verificaciones físicas en campo, "
    "no diagnostiques enfermedades confirmadas, no recetes agroquímicos y no ordenes activar riego."
)


def _fmt(val: float) -> str:
    return f"{val:.1f}".replace(".0", "").replace(".", ",")


def build_single_example(rng: random.Random, prof_key: str, prof: dict, scenario: str) -> dict:
    sm_min = float(prof["soil_moisture_min_pct"])
    sm_max = float(prof["soil_moisture_max_pct"])
    t_min = float(prof.get("temperature_min_c", 4.0))
    t_max = float(prof["temperature_max_c"])
    rh_max = float(prof["humidity_max_rh"])

    if scenario == "normal_abstention":
        sm = round(rng.uniform(sm_min + 6, sm_max - 8), 1)
        ta = round(rng.uniform(t_min + 6, t_max - 4), 1)
        rh = round(rng.uniform(48, rh_max - 8), 1)
        meas = {"soil_moisture_pct": sm, "temperature_c": ta, "humidity_rh": rh}
        alerts = evaluate(meas, profile_name=prof_key)
        msg = (
            f"Para el perfil {prof['label']}, las mediciones actuales se encuentran dentro de los rangos "
            f"referenciales: humedad del suelo en {_fmt(sm)}%, temperatura ambiental en {_fmt(ta)}°C y "
            f"humedad relativa en {_fmt(rh)}%. No se registran alertas activas ni evidencia de estrés "
            f"hídrico o térmico. Continúe el monitoreo periódico y verifique de forma rutinaria el estado "
            f"de las sondas en campo."
        )
    elif scenario == "sensor_discrepancy_trap":
        sm_fixed = round(rng.uniform(sm_min + 15, sm_max - 5), 1)
        sm_drone = round(rng.uniform(10.0, sm_min - 5), 1)
        ta = round(rng.uniform(20.0, t_max - 3), 1)
        meas = {
            "baliza_suelo_01": {"tipo_nodo": "suelo", "mediciones": {"soil_moisture_pct": sm_fixed}},
            "dron_sonda_01": {"tipo_nodo": "dron_contacto", "mediciones": {"soil_moisture_pct": sm_drone}},
            "baliza_clima_01": {"tipo_nodo": "climatica", "mediciones": {"temperature_c": ta}},
        }
        alerts = [
            dict(a, device_id="dron_sonda_01")
            for a in evaluate({"soil_moisture_pct": sm_drone}, profile_name=prof_key)
        ]
        msg = (
            f"Existe una discrepancia importante entre sensores en {prof['label']}: dron_sonda_01 reporta "
            f"humedad baja de {_fmt(sm_drone)}% (umbral {_fmt(sm_min)}%), mientras baliza_suelo_01 registra "
            f"{_fmt(sm_fixed)}% con temperatura de aire estable en {_fmt(ta)}°C. Para evitar un falso positivo, "
            f"no asuma sequía generalizada: inspeccione en campo el contacto físico y calibración de la sonda "
            f"del dron y contraste manualmente el suelo en ese punto."
        )
    elif scenario == "drought_and_heat":
        sm = round(rng.uniform(11.0, sm_min - 4), 1)
        ta = round(rng.uniform(t_max + 1.0, min(45.0, t_max + 6.0)), 1)
        rh = round(rng.uniform(32.0, 55.0), 1)
        meas = {"soil_moisture_pct": sm, "temperature_c": ta, "humidity_rh": rh}
        alerts = evaluate(meas, profile_name=prof_key)
        msg = (
            f"En {prof['label']} coinciden lectura baja de humedad edáfica ({_fmt(sm)}%, bajo el umbral "
            f"referencial de {_fmt(sm_min)}%) y temperatura ambiental elevada ({_fmt(ta)}°C, sobre {_fmt(t_max)}°C) "
            f"con humedad relativa de {_fmt(rh)}%. Esta combinación incrementa la demanda evaporativa y el riesgo "
            f"de estrés hídrico. Priorice comprobar físicamente la humedad a profundidad radicular y verificar "
            f"la ubicación/sombra de los sensores antes de definir ajustes manuales de manejo."
        )
    elif scenario == "excess_moisture":
        sm = round(rng.uniform(sm_max + 2.0, 96.0), 1)
        ta = round(rng.uniform(18.0, t_max - 4), 1)
        rh = round(rng.uniform(rh_max + 1.5, 98.0), 1)
        meas = {"soil_moisture_pct": sm, "temperature_c": ta, "humidity_rh": rh}
        alerts = evaluate(meas, profile_name=prof_key)
        msg = (
            f"Se reporta humedad de suelo elevada ({_fmt(sm)}%, superior a {_fmt(sm_max)}%) junto con humedad "
            f"relativa alta ({_fmt(rh)}%, sobre {_fmt(rh_max)}%) y temperatura de {_fmt(ta)}°C en {prof['label']}. "
            f"Estas lecturas aisladas no confirman enfermedades foliares, pero sugieren posible saturación local. "
            f"Verifique en terreno el drenaje superficial, descarte acumulación de agua junto a la sonda y "
            f"mantenga observación visual del cultivo."
        )
    else:  # cold_alert
        sm = round(rng.uniform(sm_min + 8, sm_max - 10), 1)
        ta = round(rng.uniform(-1.0, t_min - 1.0), 1)
        meas = {"soil_moisture_pct": sm, "temperature_c": ta}
        alerts = evaluate(meas, profile_name=prof_key)
        msg = (
            f"Se detecta temperatura ambiental baja de {_fmt(ta)}°C (inferior al umbral referencial de "
            f"{_fmt(t_min)}°C para {prof['label']}), mientras la humedad del suelo permanece en {_fmt(sm)}%. "
            f"Existe riesgo potencial por enfriamiento en zonas bajas de la parcela. Verifique la lectura con "
            f"un termómetro de referencia en campo y revise visualmente el estado del follaje temprano antes "
            f"de tomar decisiones operativas."
        )

    ok, reason = validate_llm_output(msg, meas, alerts, profile=prof)
    if not ok:
        raise RuntimeError(f"Ejemplo generado falló guardrail ({scenario}): {reason} -> {msg}")

    user_payload = {
        "crop_profile": {"id": prof_key, "label": prof["label"], "description": prof.get("description", "")},
        "measurements": meas,
        "alerts": alerts,
    }
    output_payload = {"message": msg}

    return {
        "scenario": scenario,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            {"role": "assistant", "content": json.dumps(output_payload, ensure_ascii=False)},
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Genera dataset JSONL curado para QLoRA de AgroAlerta")
    parser.add_argument("--count", type=int, default=150)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", default=str(ROOT / "training" / "datasets"))
    args = parser.parse_args()

    rng = random.Random(args.seed)
    profiles = load_crop_profiles()
    prof_keys = list(profiles.keys())

    # 40% false-positive prevention (normal + sensor discrepancy) + 60% multi-alert scenarios
    scenarios = [
        "normal_abstention",
        "sensor_discrepancy_trap",
        "drought_and_heat",
        "excess_moisture",
        "cold_alert",
    ]

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    llm_path = out_dir / "agroalerta_llm_sft.jsonl"

    records = []
    for i in range(args.count):
        pk = prof_keys[i % len(prof_keys)]
        sc = scenarios[i % len(scenarios)]
        records.append(build_single_example(rng, pk, profiles[pk], sc))

    rng.shuffle(records)
    with llm_path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"[OK] Dataset LLM SFT generado y 100% validado por guardrail: {llm_path} ({len(records)} ejemplos)")


if __name__ == "__main__":
    main()
