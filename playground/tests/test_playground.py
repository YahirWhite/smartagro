import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import playground.app as pg_app


class TestPlaygroundApp(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(pg_app.app)

    def test_index_and_static_assets(self):
        res_html = self.client.get("/")
        self.assertEqual(res_html.status_code, 200)
        self.assertIn("AgroAlerta", res_html.text)

        res_js = self.client.get("/static/app.js")
        self.assertEqual(res_js.status_code, 200)
        self.assertIn("PILOT_PARCEL_POLYGON", res_js.text)

    def test_sample_telemetry(self):
        res = self.client.get("/api/samples/telemetry?source=example")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["document"]["proyecto"], "AgroAlerta")

    def test_status_aggregates_services(self):
        def fake_upstream(url, method="GET", body=None, headers=None, timeout=180):
            if url.endswith("/health/ready"):
                return 200, {"status": "ok", "ollama": {"enabled": True, "reachable": True, "model_installed": True, "target_model": "qwen3.5:4b"}}
            if url.endswith("/health"):
                return 200, {"status": "ok"}
            if url.endswith("/openapi.json"):
                return 200, {"paths": {"/v1/vision/plant-instances": {}}}
            return 404, {}

        with patch.object(pg_app, "_upstream_json", side_effect=fake_upstream):
            res = self.client.get("/api/status")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["spec_version"], "1.1")
        self.assertTrue(data["ai"]["online"])
        self.assertTrue(data["vision"]["sam_enabled"])

    def test_proxy_ai_injects_api_key_and_elapsed(self):
        captured = {}

        def fake_upstream(url, method="GET", body=None, headers=None, timeout=180):
            captured["url"] = url
            captured["headers"] = headers
            return 200, {"level": "ok", "model_used": False, "farmer_message": "OK"}

        with patch.object(pg_app, "_upstream_json", side_effect=fake_upstream):
            res = self.client.post(
                "/api/ai/analyze",
                headers={"X-Playground-Key": "custom-edge-key"},
                json={"device_id": "d1", "parcel_id": "p1", "measurements": {"temperature_c": 24}},
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(captured["headers"]["X-Agro-Key"], "custom-edge-key")
        self.assertIn("_elapsed_sec", res.json())


if __name__ == "__main__":
    unittest.main()
