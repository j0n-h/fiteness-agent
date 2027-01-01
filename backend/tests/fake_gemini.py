"""代替 Google 的本機伺服器。記下收到的每個請求，並依序回覆指定的內容。測試不會連到外部。"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TEXT = ["generateContent", "countTokens"]
MODELS = {"models": [
    {"name": "models/gemini-helium", "displayName": "Gemini Helium", "supportedGenerationMethods": TEXT},
    {"name": "models/gemini-4-neon", "displayName": "Gemini 4 Neon", "supportedGenerationMethods": TEXT},
    {"name": "models/gemini-3.8-flash-tts", "displayName": "Gemini 3.8 Flash TTS", "supportedGenerationMethods": TEXT},
    {"name": "models/gemini-3-pro-image", "displayName": "Nano Banana Pro", "supportedGenerationMethods": TEXT},
    {"name": "models/gemini-embedding-2", "displayName": "Embedding", "supportedGenerationMethods": ["embedContent"]},
    {"name": "models/lyria-4", "displayName": "Lyria 4", "supportedGenerationMethods": TEXT},
]}


def reply(text: str, status="completed") -> dict:
    """Interactions API 的回應格式。思考過程在前，答案在後。"""
    return {"status": status, "model": "gemini-helium-001", "steps": [
        {"type": "thought", "summary": [{"type": "text", "text": "想一想"}]},
        {"type": "model_output", "content": [{"type": "text", "text": text}]},
    ], "usage": {"total_input_tokens": 900, "total_output_tokens": 300, "total_thought_tokens": 500}}


class FakeGemini:
    def __init__(self):
        self.requests: list[dict] = []
        self.replies: list[tuple[int, object]] = []   # 用完後，模型清單照常回覆
        self.answering = threading.Event()            # 清除後，收到請求也不回應
        self.answering.set()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers.items()),
                                      "body": json.loads(body) if body else None})
                fake.answering.wait(20)
                status, content = fake.replies.pop(0) if fake.replies else (200, MODELS)
                data = content.encode() if isinstance(content, str) else json.dumps(content).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass   # 對方已經中止連線

            do_GET = do_POST = handle_any
            log_message = lambda self, *args: None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.answering.set()
        self.server.shutdown()
        self.server.server_close()
