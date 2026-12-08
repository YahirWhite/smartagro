import os
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

import api
import api_instances


def make_png_bytes(width=40, height=40):
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:] = (25, 180, 35)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


class TestVisionAPI(unittest.TestCase):
    def setUp(self):
        api._RATE_BUCKETS.clear()
        self.client = TestClient(api_instances.app)
        self.png = make_png_bytes()

    def test_health(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

    def test_analyze_requires_api_key(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            res = self.client.post(
                "/v1/vision/analyze",
                files={"file": ("leaf.png", self.png, "image/png")},
            )
        self.assertEqual(res.status_code, 401)

    def test_analyze_rejects_bad_mime(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            res = self.client.post(
                "/v1/vision/analyze",
                headers={"X-Agro-Key": "test-secret"},
                files={"file": ("notes.txt", b"hello", "text/plain")},
            )
        self.assertEqual(res.status_code, 415)

    def test_analyze_rejects_oversized_upload(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            with patch.object(api, "MAX_UPLOAD", 10):
                res = self.client.post(
                    "/v1/vision/analyze",
                    headers={"X-Agro-Key": "test-secret"},
                    files={"file": ("leaf.png", self.png, "image/png")},
                )
        self.assertEqual(res.status_code, 413)

    def test_analyze_ok(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            res = self.client.post(
                "/v1/vision/analyze",
                headers={"X-Agro-Key": "test-secret"},
                files={"file": ("leaf.png", self.png, "image/png")},
            )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["assessment"]["diagnosis"], "no_concluyente")
        self.assertIn("automatic_leaf_review", body)

    def test_plant_instances_requires_api_key(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            res = self.client.post(
                "/v1/vision/plant-instances",
                files={"file": ("leaf.png", self.png, "image/png")},
                data={"plants_json": '{"plants": [{"plant_id": "p1", "bbox_xyxy": [0, 0, 30, 30]}]}'},
            )
        self.assertEqual(res.status_code, 401)

    def test_plant_instances_invalid_plants_json(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            res = self.client.post(
                "/v1/vision/plant-instances",
                headers={"X-Agro-Key": "test-secret"},
                files={"file": ("leaf.png", self.png, "image/png")},
                data={"plants_json": '{"plants": []}'},
            )
        self.assertEqual(res.status_code, 422)

    def test_analyze_batch_rejects_too_many_files(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            files = [("files", (f"leaf_{i}.png", self.png, "image/png")) for i in range(21)]
            res = self.client.post(
                "/v1/vision/analyze-batch",
                headers={"X-Agro-Key": "test-secret"},
                files=files,
            )
        self.assertEqual(res.status_code, 422)

    def test_analyze_batch_mixed_results(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            res = self.client.post(
                "/v1/vision/analyze-batch",
                headers={"X-Agro-Key": "test-secret"},
                files=[
                    ("files", ("leaf.png", self.png, "image/png")),
                    ("files", ("notes.txt", b"not-an-image", "text/plain")),
                ],
            )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["files_total"], 2)
        self.assertEqual(body["results"][0]["status"], "ok")
        self.assertIn("automatic_leaf_review", body["results"][0]["report"])
        self.assertEqual(body["results"][1]["status"], "error")

    def test_plant_instances_ok_with_mocked_sam(self):
        def fake_analyze(img, rois, model, tmp, imgsz=1024):
            from pathlib import Path
            Path(tmp, "plant_leaf_overlay.jpg").write_bytes(b"fake-jpeg")
            return {
                "version": "0.4.0",
                "diagnosis": "no_concluyente",
                "plants": [{"plant_id": "p1", "candidate_count": 1, "leaves": [{"mask_file": "m.png"}]}],
            }

        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            with patch.object(api_instances, "get_model", return_value=object()):
                with patch.object(api_instances, "analyze", side_effect=fake_analyze):
                    res = self.client.post(
                        "/v1/vision/plant-instances",
                        headers={"X-Agro-Key": "test-secret"},
                        files={"file": ("leaf.png", self.png, "image/png")},
                        data={
                            "plants_json": '{"plants": [{"plant_id": "p1", "bbox_xyxy": [0, 0, 30, 30]}]}',
                            "include_overlay": "true",
                        },
                    )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["diagnosis"], "no_concluyente")
        self.assertIsNone(body["plants"][0]["leaves"][0]["mask_file"])
        self.assertIn("overlay_base64_jpeg", body)

    def test_plant_instances_returns_503_on_model_error(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret"}, clear=False):
            with patch.object(api_instances, "get_model", side_effect=RuntimeError("SAM unavailable")):
                res = self.client.post(
                    "/v1/vision/plant-instances",
                    headers={"X-Agro-Key": "test-secret"},
                    files={"file": ("leaf.png", self.png, "image/png")},
                    data={"plants_json": '{"plants": [{"plant_id": "p1", "bbox_xyxy": [0, 0, 30, 30]}]}'},
                )
        self.assertEqual(res.status_code, 503)

    def test_rate_limit_returns_429(self):
        with patch.dict(os.environ, {"AGRO_API_KEY": "test-secret", "AGRO_RATE_LIMIT_PER_MIN": "2"}, clear=False):
            r1 = self.client.post("/v1/vision/analyze", headers={"X-Agro-Key": "test-secret"}, files={"file": ("a.png", self.png, "image/png")})
            r2 = self.client.post("/v1/vision/analyze", headers={"X-Agro-Key": "test-secret"}, files={"file": ("b.png", self.png, "image/png")})
            r3 = self.client.post("/v1/vision/analyze", headers={"X-Agro-Key": "test-secret"}, files={"file": ("c.png", self.png, "image/png")})
        self.assertEqual((r1.status_code, r2.status_code, r3.status_code), (200, 200, 429))


if __name__ == "__main__":
    unittest.main()
