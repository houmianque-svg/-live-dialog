import http.server
import json
import urllib.request
import urllib.parse
import base64
import os
import sys
import webbrowser
import threading
import time
from socketserver import ThreadingMixIn

# 判断运行环境：PyInstaller 打包后用 sys.executable 定位，脚本运行用 __file__
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

PORT = 8765
TTS_URL = 'https://openspeech.bytedance.com/api/v3/tts/unidirectional'

state = {
    'message': None,
    'bg': None,
    'sound': None,
}
sse_clients = []
sse_lock = threading.Lock()

def send_sse(event, data):
    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n"
    with sse_lock:
        dead = []
        for i, wfile in enumerate(sse_clients):
            try:
                wfile.write(msg.encode('utf-8'))
                wfile.flush()
            except:
                dead.append(i)
        for i in reversed(dead):
            sse_clients.pop(i)

class ThreadedHTTPServer(ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

# 路由别名：英文路径 -> 实际文件名（优先英文，兼容中文）
ALIAS = {
    '/display': '/display.html',
    '/control': '/control.html',
}

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        try:
            super().__init__(*args, directory=BASE_DIR, **kwargs)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def do_GET(self):
        decoded_path = urllib.parse.unquote(self.path)
        if self.path == '/test':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write('<html><body style="background:#000;margin:0"><h1 style="color:#0f0;font-size:60px">OBS TEST OK</h1></body></html>'.encode('utf-8'))
        elif self.path == '/events':
            self.handle_sse()
        elif self.path == '/api/message':
            self.send_json(state.get('message') or {})
        elif self.path == '/api/bg':
            self.send_json(state.get('bg') or {})
        elif self.path == '/api/sound':
            self.send_json(state.get('sound') or {})
        elif self.path == '/api/info':
            import socket
            try:
                hostname = socket.gethostname()
                lan_ip = socket.gethostbyname(hostname)
            except Exception:
                lan_ip = '127.0.0.1'
            self.send_json({'port': PORT, 'lanIp': lan_ip})
        elif self.path in ALIAS:
            self.path = ALIAS[self.path]
            super().do_GET()
        elif decoded_path in ALIAS:
            self.path = ALIAS[decoded_path]
            super().do_GET()
        else:
            super().do_GET()

    def handle_sse(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()

        with sse_lock:
            sse_clients.append(self.wfile)

        try:
            if state.get('message'):
                self.wfile.write(f"event: message\ndata: {json.dumps(state['message'])}\n\n".encode('utf-8'))
                self.wfile.flush()
            if state.get('bg'):
                self.wfile.write(f"event: bg\ndata: {json.dumps(state['bg'])}\n\n".encode('utf-8'))
                self.wfile.flush()
            if state.get('sound'):
                self.wfile.write(f"event: sound\ndata: {json.dumps(state['sound'])}\n\n".encode('utf-8'))
                self.wfile.flush()

            while True:
                time.sleep(30)
                self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except:
            pass
        finally:
            with sse_lock:
                try:
                    sse_clients.remove(self.wfile)
                except ValueError:
                    pass

    def do_POST(self):
        if self.path == '/tts':
            self.handle_tts()
        elif self.path == '/api/message':
            self.handle_store('message')
        elif self.path == '/api/bg':
            self.handle_store('bg')
        elif self.path == '/api/sound':
            self.handle_store('sound')
        elif self.path == '/api/reset':
            send_sse('reset', {})
            self.send_json({'ok': True})
        else:
            self.send_error(404)

    def handle_store(self, key):
        try:
            length = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(length))
            state[key] = body
            send_sse(key, body)
            self.send_json({'ok': True})
        except Exception as e:
            self.send_json({'ok': False, 'error': str(e)}, 500)

    def send_json(self, data, code=200):
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))

    def handle_tts(self):
        try:
            length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(length)
            data = json.loads(body)

            headers = {'Content-Type': 'application/json'}

            api_key = data.get('apiKey', '')
            if api_key:
                headers['X-Api-Key'] = api_key
            else:
                if data.get('appId'):
                    headers['X-Api-App-Id'] = data['appId']
                if data.get('accessKey'):
                    headers['X-Api-Access-Key'] = data['accessKey']

            resource_id = data.get('resourceId') or 'seed-tts-1.0'
            headers['X-Api-Resource-Id'] = resource_id

            payload = data.get('payload', {})

            req = urllib.request.Request(
                TTS_URL,
                data=json.dumps(payload).encode('utf-8'),
                headers=headers,
                method='POST'
            )

            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                print(f'[TTS] 响应长度: {len(raw)}')
                print(f'[TTS] 响应前500字符: {raw[:500]}')

                decoder = json.JSONDecoder()
                audio_chunks = []
                error_result = None
                pos = 0
                while pos < len(raw):
                    while pos < len(raw) and raw[pos] in ' \t\n\r':
                        pos += 1
                    if pos >= len(raw):
                        break
                    try:
                        chunk, end = decoder.raw_decode(raw, pos)
                        pos = end
                        code = chunk.get('code', -1)
                        print(f'[TTS] chunk code={code}, has_data={bool(chunk.get("data"))}')
                        if code == 0 and chunk.get('data'):
                            audio_chunks.append(base64.b64decode(chunk['data']))
                        elif code == 20000000:
                            print(f'[TTS] 合成完成, 音频块数: {len(audio_chunks)}')
                            break
                        elif code not in (0, 20000000):
                            error_result = chunk
                            print(f'[TTS] 错误: {chunk}')
                            break
                    except json.JSONDecodeError:
                        pos += 1

                if error_result:
                    result = error_result
                else:
                    result = {'code': 0, 'data': base64.b64encode(b''.join(audio_chunks)).decode('ascii')}

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps(result).encode('utf-8'))

        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', errors='replace')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(err_body.encode('utf-8'))
        except Exception as e:
            self.send_response(500)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps({'code': -1, 'message': str(e)}).encode('utf-8'))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Methods', 'POST, GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def log_message(self, format, *args):
        pass

    def handle_error(self, request, client_address):
        pass

if __name__ == '__main__':
    server = ThreadedHTTPServer(('0.0.0.0', PORT), Handler)
    url = f'http://localhost:{PORT}/control'
    print(f'服务器已启动: {url}')
    print(f'OBS浏览器源URL: http://localhost:{PORT}/display')
    import socket
    try:
        hostname = socket.gethostname()
        local_ip = socket.gethostbyname(hostname)
        print(f'局域网访问: http://{local_ip}:{PORT}/control')
        print(f'局域网OBS:   http://{local_ip}:{PORT}/display')
    except:
        pass
    print('按 Ctrl+C 停止')
    threading.Timer(1, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n服务器已停止')
        server.server_close()
