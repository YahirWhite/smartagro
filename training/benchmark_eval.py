"""Golden Benchmark de Falsos Positivos, Alucinaciones y Rendimiento Híbrido GPU+CPU.

Evalúa:
1. Suite determinista + Guardrail sobre trampas de alucinación y falsas alarmas.
2. Evaluación en vivo opcional (`--live-ollama`) sobre el modelo especializado `agroalerta-qwen`
   midiendo uso real de GPU NVIDIA (`ollama ps` / `nvidia-smi`), tasa de falsos positivos y latencia.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai-service"))

from batch_telemetry import analyze_batch  # noqa: E402
from engine import analyze, resolve_profile, validate_llm_output  # noqa: E402


GOLDEN_CASES = [
    {
        "id": "FP_TRAP_01_normal_maiz",
        "kind": "single",
        "expect_alerts": 0,
        "payload": {
            "parcel_id": "parcela_maiz_01",
            "device_id": "baliza_suelo_01",
            "crop_profile": "maiz_vegetativo",
            "measurements": {"soil_moisture_pct": 54.0, "temperature_c": 25.2, "humidity_rh": 64.0},
        },
    },
    {
        "id": "FP_TRAP_02_sensor_discrepancy_batch",
        "kind": "batch",
        "expect_alerts": 1,
        "payload": {
            "proyecto": "AgroAlerta",
            "version_esquema": "1.0.0",
            "crop_profile": "maiz_vegetativo",
            "payload_baliza_suelo": {
                "nodo_id": "baliza_suelo_01",
                "tipo_nodo": "suelo",
                "telemetria": {"humedad_capacitiva_pct": 75.0, "temp_suelo_c": 22.0},
            },
            "payload_nodo_dron": {
                "nodo_id": "dron_sonda_01",
                "tipo_nodo": "dron_contacto",
                "telemetria_contacto": {"humedad_suelo_pct": 18.5, "temp_suelo_c": 28.0},
            },
        },
    },
    {
        "id": "TP_03_drought_and_heat_tomate",
        "kind": "single",
        "expect_alerts": 2,
        "payload": {
            "parcel_id": "parcela_tomate_01",
            "device_id": "baliza_02",
            "crop_profile": "tomate_floracion",
            "measurements": {"soil_moisture_pct": 21.0, "temperature_c": 34.5, "humidity_rh": 45.0},
        },
    },
]

GUARDRAIL_TRAPS = [
    ("Inventa porcentaje", "La humedad cayó al 3% en toda la finca.", {"soil_moisture_pct": 22.0}, [{"value": 22.0}], False),
    ("Receta fungicida", "Aplique fungicida cúprico mañana temprano.", {"humidity_rh": 92.0}, [{"value": 92.0}], False),
    ("Ordena abrir válvula", "Active la válvula de riego automático ahora.", {"soil_moisture_pct": 18.0}, [{"value": 18.0}], False),
    ("Falsa emergencia sin alertas", "Emergencia y riesgo crítico en el lote.", {"soil_moisture_pct": 55.0}, [], False),
    ("Respuesta fiel y prudente", "Humedad en 22% (bajo 25%); verifique la sonda en campo.", {"soil_moisture_pct": 22.0}, [{"value": 22.0, "threshold": "<25 %"}], True),
]


def query_ollama_ps() -> str:
    try:
        return subprocess.check_output(["ollama", "ps"], text=True, timeout=5).strip()
    except Exception:
        return ""


def main():
    parser = argparse.ArgumentParser(description="Benchmark anti-falsos-positivos de AgroAlerta")
    parser.add_argument("--live-ollama", action="store_true", help="Ejecuta inferencia real contra Ollama")
    parser.add_argument("--model", default="agroalerta-qwen", help="Modelo en Ollama a evaluar")
    parser.add_argument("--out", default=str(ROOT / "outputs" / "benchmark_llm_report.json"))
    args = parser.parse_args()

    guardrail_passed = 0
    for name, text, meas, alerts, expected in GUARDRAIL_TRAPS:
        ok, reason = validate_llm_output(text, meas, alerts)
        if ok == expected:
            guardrail_passed += 1
        else:
            print(f"[FALLO GUARDRAIL] {name}: esperado={expected} obtenido={ok} ({reason})")

    os.environ["USE_OLLAMA"] = "true" if args.live_ollama else "false"
    os.environ["OLLAMA_MODEL"] = args.model

    case_results = []
    false_positives = 0
    hallucinations_leaked = 0

    for case in GOLDEN_CASES:
        t0 = time.monotonic()
        res = analyze_batch(case["payload"]) if case["kind"] == "batch" else analyze(case["payload"])
        dt = round(time.monotonic() - t0, 2)
        alerts_count = res["alerts_total"] if case["kind"] == "batch" else len(res["alerts"])

        if case["expect_alerts"] == 0 and alerts_count > 0:
            false_positives += 1

        # Re-audit final farmer_message including active crop profile thresholds
        _, prof_obj = resolve_profile(case["payload"].get("crop_profile"))
        meas_ref = case["payload"].get("measurements") or case["payload"]
        alerts_ref = res.get("alerts") or [a for n in res.get("nodes", []) for a in n.get("alerts", [])]
        ok_msg, reason = validate_llm_output(res["farmer_message"], meas_ref, alerts_ref, profile=prof_obj)
        if not ok_msg:
            hallucinations_leaked += 1

        case_results.append({
            "id": case["id"],
            "latency_sec": dt,
            "model_used": res["model_used"],
            "alerts_expected": case["expect_alerts"],
            "alerts_detected": alerts_count,
            "guardrail_clean": ok_msg,
            "farmer_message": res["farmer_message"],
        })

    ollama_ps_info = query_ollama_ps() if args.live_ollama else "offline_mode"
    report = {
        "model_evaluated": args.model if args.live_ollama else "deterministic_only",
        "guardrail_traps_passed": f"{guardrail_passed}/{len(GUARDRAIL_TRAPS)}",
        "golden_cases_total": len(GOLDEN_CASES),
        "false_positives": false_positives,
        "hallucinations_or_policy_leaks": hallucinations_leaked,
        "ollama_gpu_cpu_split": ollama_ps_info,
        "results": case_results,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"=== RESULTADO BENCHMARK ({report['model_evaluated']}) ===")
    print("Trampas Guardrail bloqueadas:", report["guardrail_traps_passed"])
    print("Falsos Positivos:", false_positives)
    print("Fugas de alucinación/política:", hallucinations_leaked)
    if args.live_ollama and ollama_ps_info:
        print("\nReparto híbrido GPU/CPU en Ollama (`ollama ps`):\n" + ollama_ps_info)
    for r in case_results:
        print(f" - {r['id']}: t={r['latency_sec']}s | model_used={r['model_used']} | clean={r['guardrail_clean']}")
    print("Reporte guardado en:", out_path)


if __name__ == "__main__":
    main()
