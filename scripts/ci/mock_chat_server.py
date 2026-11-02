#!/usr/bin/env python3
"""Minimal chat-completions server for container smoke tests.

Answers `POST /v1/chat/completions` (OpenAI wire format, which the `ollama`
provider family speaks) and `POST /api/chat` (Ollama wire format) with a fixed
assistant message, and appends every chat request body to a JSON-lines file so
the caller can assert on what the agent sent (for example, which tools it
offered). Answers `GET /api/tags` and `GET /v1/models` so callers can probe
readiness. Every request line (`METHOD PATH`) is also appended to
`<request-log>.paths`. Standard library only.

Usage: mock_chat_server.py <port> <request-log> <reply-text>
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def make_handler(request_log, reply_text):
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, status, payload):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _note(self):
            with open(request_log + ".paths", "a", encoding="utf-8") as paths:
                paths.write(f"{self.command} {self.path}\n")

        def do_GET(self):
            self._note()
            if self.path == "/api/tags":
                self._send_json(200, {"models": []})
            elif self.path == "/v1/models":
                self._send_json(200, {"object": "list", "data": []})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self):
            self._note()
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            if self.path not in ("/v1/chat/completions", "/api/chat"):
                self._send_json(404, {"error": "not found"})
                return
            try:
                request = json.loads(raw)
            except ValueError:
                self._send_json(400, {"error": "invalid json"})
                return
            with open(request_log, "a", encoding="utf-8") as log:
                log.write(json.dumps(request) + "\n")
            model = request.get("model", "")
            if self.path == "/api/chat":
                self._send_json(
                    200,
                    {
                        "model": model,
                        "message": {"role": "assistant", "content": reply_text},
                        "done": True,
                        "prompt_eval_count": 10,
                        "eval_count": 3,
                    },
                )
                return
            self._send_json(
                200,
                {
                    "id": "chatcmpl-smoke",
                    "object": "chat.completion",
                    "created": 0,
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": reply_text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 3,
                        "total_tokens": 13,
                    },
                },
            )

        def log_message(self, *_args):
            pass

    return Handler


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    port, request_log, reply_text = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    # Listen on every interface: the container reaches the host through the
    # Docker bridge gateway, not through loopback.
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(request_log, reply_text))
    server.serve_forever()


if __name__ == "__main__":
    main()
