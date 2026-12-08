from __future__ import annotations

import collections
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from batch_telemetry import analyze_batch
from engine import analyze, check_ollama_health, load_crop_profiles, logger

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, collections.deque[float]] = collections.defaultdict(collections.deque)


def allow_request(client_ip: str) -> bool:
    limit = int(os.getenv("AGRO_RATE_LIMIT_PER_MIN", "60"))
    if limit <= 0:
        return True
    now = time.monotonic()
    cutoff = now - 60.0
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS[client_ip]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


class AgroHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32


class Handler(BaseHTTPRequestHandler):
    timeout = 190

    def log_message(self, fmt, *args):
        logger.debug("HTTP %s - " + fmt, getattr(self, "client_address", ("local", 0))[0], *args)

    def json_response(self, status: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self.json_response(200, {"status": "ok"})
        if self.path == "/health/ready":
            return self.json_response(
                200,
                {
                    "status": "ok",
                    "profiles": sorted(load_crop_profiles().keys()),
                    "ollama": check_ollama_health(),
                },
            )
        if self.path == "/v1/profiles":
            return self.json_response(200, {"profiles": load_crop_profiles()})
        self.json_response(404, {"error": "No encontrado"})

    def do_POST(self):
        t0 = time.monotonic()
        if self.path not in ("/v1/analyze", "/v1/analyze-batch"):
            return self.json_response(404, {"error": "No encontrado"})

        client_ip = getattr(self, "client_address", ("127.0.0.1", 0))[0]
        if not allow_request(client_ip):
            logger.warning("Rate limit excedido ip=%s path=%s", client_ip, self.path)
            return self.json_response(429, {"error": "Demasiadas solicitudes; intenta en un minuto"})

        expected = os.getenv("AGRO_API_KEY", "")
        actual = self.headers.get("X-Agro-Key", "")
        if not expected or not hmac.compare_digest(actual, expected):
            return self.json_response(401, {"error": "No autorizado"})

        try:
            size = int(self.headers.get("Content-Length", "0"))
            max_bytes = 262144 if self.path == "/v1/analyze-batch" else 16384
            if size <= 0 or size > max_bytes:
                return self.json_response(413, {"error": "Tamaño de solicitud no permitido"})
            payload = json.loads(self.rfile.read(size))
            result = analyze_batch(payload) if self.path == "/v1/analyze-batch" else analyze(payload)
            elapsed_ms = (time.monotonic() - t0) * 1000
            logger.info("POST %s -> 200 (%.1f ms) model_used=%s", self.path, elapsed_ms, result.get("model_used"))
            self.json_response(200, result)
        except (ValueError, TypeError, UnicodeDecodeError) as exc:
            logger.info("POST %s -> 400 (%s)", self.path, exc)
            self.json_response(400, {"error": str(exc)})
        except Exception:
            logger.exception("Error interno en POST %s", self.path)
            self.json_response(500, {"error": "Error interno"})


if __name__ == "__main__":
    host = os.getenv("AGRO_HOST", "127.0.0.1")
    port = int(os.getenv("AGRO_PORT", "8765"))
    logger.info("AgroAlerta AI escuchando en http://%s:%d", host, port)
    AgroHTTPServer((host, port), Handler).serve_forever()
