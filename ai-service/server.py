import hmac, json, os
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from engine import analyze
from batch_telemetry import analyze_batch

class Handler(BaseHTTPRequestHandler):
    def json_response(self,status,data):
        body=json.dumps(data,ensure_ascii=False).encode('utf-8')
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path=='/health': return self.json_response(200,{'status':'ok'})
        self.json_response(404,{'error':'No encontrado'})
    def do_POST(self):
        if self.path not in ('/v1/analyze','/v1/analyze-batch'): return self.json_response(404,{'error':'No encontrado'})
        expected=os.getenv('AGRO_API_KEY','')
        actual=self.headers.get('X-Agro-Key','')
        if not expected or not hmac.compare_digest(actual,expected): return self.json_response(401,{'error':'No autorizado'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size<=0 or size>(262144 if self.path=='/v1/analyze-batch' else 16384): return self.json_response(413,{'error':'Tamaño de solicitud no permitido'})
            payload=json.loads(self.rfile.read(size))
            result=analyze_batch(payload) if self.path=='/v1/analyze-batch' else analyze(payload)
            self.json_response(200,result)
        except (ValueError,TypeError,UnicodeDecodeError) as exc: self.json_response(400,{'error':str(exc)})
        except Exception: self.json_response(500,{'error':'Error interno'})

if __name__=='__main__':
    host=os.getenv('AGRO_HOST','127.0.0.1'); port=int(os.getenv('AGRO_PORT','8765'))
    print(f'AgroAlerta AI escuchando en http://{host}:{port}')
    ThreadingHTTPServer((host,port),Handler).serve_forever()
