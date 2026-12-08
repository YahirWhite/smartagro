import io
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from engine import analyze, ollama_explanation, validate_llm_output
from server import Handler, _RATE_BUCKETS


class FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self, *args):
        return self._buf.read(*args)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestOllamaMocks(unittest.TestCase):
    def _sample_payload(self):
        return {
            "device_id": "baliza-01",
            "parcel_id": "parcela-01",
            "measurements": {"soil_moisture_pct": 18, "temperature_c": 32},
        }

    def test_ollama_ok_sets_model_used_true(self):
        fake_resp = FakeHTTPResponse({
            "message": {"content": json.dumps({"message": "  Revisar sonda de humedad.  "})},
            "eval_count": 42,
            "done_reason": "stop",
        })
        with patch.dict(os.environ, {"USE_OLLAMA": "true"}, clear=False):
            with patch("urllib.request.urlopen", return_value=fake_resp):
                result = analyze(self._sample_payload())
        self.assertTrue(result["model_used"])
        self.assertEqual(result["farmer_message"], "Revisar sonda de humedad.")

    def test_ollama_timeout_falls_back(self):
        with patch.dict(os.environ, {"USE_OLLAMA": "true"}, clear=False):
            with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
                result = analyze(self._sample_payload())
        self.assertFalse(result["model_used"])
        self.assertIn("Lectura baja de humedad del suelo", result["farmer_message"])

    def test_ollama_invalid_json_falls_back(self):
        fake_resp = FakeHTTPResponse({"message": {"content": "not-json"}})
        with patch.dict(os.environ, {"USE_OLLAMA": "true"}, clear=False):
            with patch("urllib.request.urlopen", return_value=fake_resp):
                msg = ollama_explanation([], {"temperature_c": 25.0})
        self.assertIsNone(msg)

    def test_ollama_blocks_nonlocal_url(self):
        with patch.dict(
            os.environ,
            {"USE_OLLAMA": "true", "OLLAMA_URL": "http://example.com:11434/api/chat"},
            clear=False,
        ):
            with patch("urllib.request.urlopen") as mocked:
                msg = ollama_explanation([], {"temperature_c": 25.0})
        self.assertIsNone(msg)
        mocked.assert_not_called()

    def test_ollama_strips_think_tags_and_code_fences(self):
        wrapped = "<think>razonamiento interno</think>\n```json\n{\"message\": \"Verificar humedad en campo.\"}\n```"
        fake_resp = FakeHTTPResponse({"message": {"content": wrapped}, "eval_count": 30, "done_reason": "stop"})
        with patch.dict(os.environ, {"USE_OLLAMA": "true"}, clear=False):
            with patch("urllib.request.urlopen", return_value=fake_resp):
                result = analyze(self._sample_payload())
        self.assertTrue(result["model_used"])
        self.assertEqual(result["farmer_message"], "Verificar humedad en campo.")

    def test_crop_profile_thresholds(self):
        payload_tomate = {
            "device_id": "baliza-01",
            "parcel_id": "parcela-01",
            "crop_profile": "tomate_floracion",
            "measurements": {"temperature_c": 33.0, "soil_moisture_pct": 50.0},
        }
        payload_demo = {
            "device_id": "baliza-01",
            "parcel_id": "parcela-01",
            "measurements": {"temperature_c": 33.0, "soil_moisture_pct": 50.0},
        }
        with patch.dict(os.environ, {"USE_OLLAMA": "false"}, clear=False):
            res_tomate = analyze(payload_tomate)
            res_demo = analyze(payload_demo)
        self.assertEqual(res_tomate["alerts"][0]["code"], "AIR_HOT")
        self.assertEqual(res_demo["alerts"], [])

    def test_guardrail_rejects_hallucinated_numbers_and_forbidden_actions(self):
        meas = {"soil_moisture_pct": 18.0, "temperature_c": 32.0}
        alerts = [{"code": "SOIL_DRY", "value": 18.0, "threshold": "<25 %"}]

        ok1, r1 = validate_llm_output("La humedad reportada es 18% con 32°C; verificar sonda en campo.", meas, alerts)
        self.assertTrue(ok1, r1)

        ok2, r2 = validate_llm_output("La humedad cayó a 4% y el aire subió a 47°C.", meas, alerts)
        self.assertFalse(ok2)
        self.assertIn("ungrounded_metric_value", r2)

        ok3, r3 = validate_llm_output("Aplique fungicida sistémico en toda la parcela.", meas, alerts)
        self.assertFalse(ok3)
        self.assertEqual(r3, "policy_forbidden_recommendation")

        ok4, r4 = validate_llm_output("Existe riesgo crítico y emergencia hídrica.", {"soil_moisture_pct": 55.0}, [])
        self.assertFalse(ok4)
        self.assertEqual(r4, "false_positive_alarm_without_alerts")


class TestServerHTTP(unittest.TestCase):
    def _invoke(self, method, path, body=None, headers=None):
        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = dict(headers or {})
        if body is not None:
            hdrs.setdefault("Content-Length", str(len(raw_body)))
            hdrs.setdefault("Content-Type", "application/json")

        handler = Handler.__new__(Handler)
        handler.path = path
        handler.headers = hdrs
        handler.rfile = io.BytesIO(raw_body)
        handler.wfile = io.BytesIO()
        responses = []
        handler.send_response = lambda code: responses.append(code)
        handler.send_header = lambda k, v: None
        handler.end_headers = lambda: None

        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()

        return responses[-1], json.loads(handler.wfile.getvalue().decode("utf-8"))

    def test_health(self):
        status, body = self._invoke("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"status": "ok"})

    def test_not_found(self):
        status, _ = self._invoke("GET", "/missing")
        self.assertEqual(status, 404)

    def test_analyze_requires_api_key(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "secret-key"}, clear=False):
            status, _ = self._invoke(
                "POST",
                "/v1/analyze",
                body={"device_id": "d1", "parcel_id": "p1", "measurements": {"temperature_c": 25}},
            )
        self.assertEqual(status, 401)

    def test_analyze_ok_and_bad_payload(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "secret-key", "USE_OLLAMA": "false"}, clear=False):
            status_ok, body_ok = self._invoke(
                "POST",
                "/v1/analyze",
                body={"device_id": "d1", "parcel_id": "p1", "measurements": {"temperature_c": 25}},
                headers={"X-Agro-Key": "secret-key"},
            )
            status_bad, _ = self._invoke(
                "POST",
                "/v1/analyze",
                body={"device_id": "d1", "parcel_id": "p1", "measurements": {"humidity_rh": 999}},
                headers={"X-Agro-Key": "secret-key"},
            )
        self.assertEqual(status_ok, 200)
        self.assertEqual(body_ok["level"], "ok")
        self.assertEqual(status_bad, 400)

    def test_analyze_batch_ok_and_bad(self):
        valid_batch = {
            "proyecto": "AgroAlerta",
            "version_esquema": "1.0.0",
            "payload_baliza_climatica": {
                "nodo_id": "clima-01",
                "tipo_nodo": "climatica",
                "telemetria": {"temp_ambiente_promedio_c": 26.5, "humedad_relativa_promedio_pct": 65.0},
            },
        }
        with patch.dict(os.environ, {"AGRO_API_KEY": "secret-key", "USE_OLLAMA": "false"}, clear=False):
            status_ok, body_ok = self._invoke(
                "POST",
                "/v1/analyze-batch",
                body=valid_batch,
                headers={"X-Agro-Key": "secret-key"},
            )
            status_bad, _ = self._invoke(
                "POST",
                "/v1/analyze-batch",
                body={"proyecto": "Otro", "version_esquema": "1.0.0"},
                headers={"X-Agro-Key": "secret-key"},
            )
        self.assertEqual(status_ok, 200)
        self.assertEqual(body_ok["node_count"], 1)
        self.assertEqual(body_ok["level"], "ok")
        self.assertEqual(status_bad, 400)

    def test_payload_too_large_returns_413(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "secret-key"}, clear=False):
            status_single, _ = self._invoke(
                "POST",
                "/v1/analyze",
                body={},
                headers={"X-Agro-Key": "secret-key", "Content-Length": "16385"},
            )
            status_batch, _ = self._invoke(
                "POST",
                "/v1/analyze-batch",
                body={},
                headers={"X-Agro-Key": "secret-key", "Content-Length": "262145"},
            )
        self.assertEqual(status_single, 413)
        self.assertEqual(status_batch, 413)

    def test_ready_and_profiles_endpoints(self):
        status_p, body_p = self._invoke("GET", "/v1/profiles")
        self.assertEqual(status_p, 200)
        self.assertIn("tomate_floracion", body_p["profiles"])
        with patch("server.check_ollama_health", return_value={"enabled": True, "reachable": True, "model_installed": True}):
            status_r, body_r = self._invoke("GET", "/health/ready")
        self.assertEqual(status_r, 200)
        self.assertTrue(body_r["ollama"]["model_installed"])

    def test_rate_limit_returns_429(self):
        _RATE_BUCKETS.clear()
        try:
            with patch.dict(os.environ, {"AGRO_API_KEY": "secret-key", "AGRO_RATE_LIMIT_PER_MIN": "2", "USE_OLLAMA": "false"}, clear=False):
                s1, _ = self._invoke("POST", "/v1/analyze", body={"device_id": "d1", "parcel_id": "p1", "measurements": {"temperature_c": 25}}, headers={"X-Agro-Key": "secret-key"})
                s2, _ = self._invoke("POST", "/v1/analyze", body={"device_id": "d1", "parcel_id": "p1", "measurements": {"temperature_c": 25}}, headers={"X-Agro-Key": "secret-key"})
                s3, _ = self._invoke("POST", "/v1/analyze", body={"device_id": "d1", "parcel_id": "p1", "measurements": {"temperature_c": 25}}, headers={"X-Agro-Key": "secret-key"})
            self.assertEqual((s1, s2, s3), (200, 200, 429))
        finally:
            _RATE_BUCKETS.clear()


if __name__ == "__main__":
    unittest.main()
