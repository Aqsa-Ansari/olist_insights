"""A minimal local OpenAI-compatible server.

It lets the tests run CrewAI's REAL OpenAI client and native function calling (the path used in production),
which the in-process scripted LLM cannot exercise.  `handler(role, messages, tool_names)` returns either
a string (final content) or ("tool_name", {args}).
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROLES = ("Senior Data Analyst", "Result Validator", "Presenter", "Router")


class FakeOpenAI:
    def __init__(self, handler):
        self.handler = handler
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                messages = body["messages"]
                system = next((str(m.get("content")) for m in messages if m["role"] in ("system", "developer")), "")
                role = next((r for r in ROLES if f"You are {r}." in system), "unknown")
                tools = [t["function"]["name"] for t in body.get("tools") or []]
                out = outer.handler(role, messages, tools)
                if isinstance(out, tuple):
                    message = {"role": "assistant", "content": None, "tool_calls": [{
                        "id": f"call_{len(outer.requests)}", "type": "function",
                        "function": {"name": out[0], "arguments": json.dumps(out[1])}}]}
                    finish = "tool_calls"
                else:
                    message, finish = {"role": "assistant", "content": out}, "stop"
                data = json.dumps({
                    "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
