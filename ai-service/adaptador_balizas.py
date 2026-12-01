
import json
from pathlib import Path

ARCHIVO_ORIGEN = Path("datos_balizas.json")
CARPETA_SALIDA = Path("datos_adaptados")
PARCELA_ID = "parcela_maiz_01"


def crear_payload(nodo, mediciones):
    return {
        "device_id": nodo["nodo_id"],
        "parcel_id": PARCELA_ID,
        "measurements": mediciones,
    }


def adaptar_climatica(nodo):
    telemetria = nodo["telemetria"]

    mediciones = {}

    if "temp_ambiente_promedio_c" in telemetria:
        mediciones["temperature_c"] = (
            telemetria["temp_ambiente_promedio_c"]
        )

    if "humedad_relativa_promedio_pct" in telemetria:
        mediciones["humidity_rh"] = (
            telemetria["humedad_relativa_promedio_pct"]
        )

    return crear_payload(nodo, mediciones)


def adaptar_suelo(nodo):
    telemetria = nodo["telemetria"]

    mediciones = {}

    if "temp_suelo_c" in telemetria:
        mediciones["soil_temperature_c"] = (
            telemetria["temp_suelo_c"]
        )

    if "humedad_capacitiva_pct" in telemetria:
        mediciones["soil_moisture_pct"] = (
            telemetria["humedad_capacitiva_pct"]
        )

    return crear_payload(nodo, mediciones)


def adaptar_dron(nodo):
    telemetria = nodo["telemetria_contacto"]

    mediciones = {}

    if "temp_suelo_c" in telemetria:
        mediciones["soil_temperature_c"] = (
            telemetria["temp_suelo_c"]
        )

    if "humedad_suelo_pct" in telemetria:
        mediciones["soil_moisture_pct"] = (
            telemetria["humedad_suelo_pct"]
        )

    return crear_payload(nodo, mediciones)


def main():
    with ARCHIVO_ORIGEN.open("r", encoding="utf-8") as archivo:
        datos = json.load(archivo)

    CARPETA_SALIDA.mkdir(exist_ok=True)

    nodos = {
        "climatica": adaptar_climatica(
            datos["payload_baliza_climatica"]
        ),
        "suelo": adaptar_suelo(
            datos["payload_baliza_suelo"]
        ),
        "dron": adaptar_dron(
            datos["payload_nodo_dron"]
        ),
    }

    for nombre, payload in nodos.items():
        salida = CARPETA_SALIDA / f"{nombre}.json"

        with salida.open("w", encoding="utf-8") as archivo:
            json.dump(
                payload,
                archivo,
                indent=2,
                ensure_ascii=False,
            )

        print(f"[OK] Generado: {salida}")
        print(json.dumps(payload, ensure_ascii=False))
        print()

    print("Adaptación terminada. JSON original conservado.")


if __name__ == "__main__":
    main()
