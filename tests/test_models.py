"""An actual native agent calls a real tool via a deterministic local model server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from loomfield import Project, adapters


@pytest.fixture
def endpoint(monkeypatch):
    calls = []

    class LocalModel(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(request)
            seen_tool = any(m.get("role") == "tool" for m in request["messages"])
            msg = {"role": "assistant", "content": "Travel total is USD 30.00."}
            if request.get("tools") and not seen_tool:
                name = request["tools"][0]["function"]["name"]
                args = json.dumps(
                    {"payload": {"csv": "category,amount,currency\nTravel,30.00,USD"}}
                )
                msg = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": name, "arguments": args},
                        }
                    ],
                }
            elif not seen_tool:
                msg["content"] = "Final Answer: Travel total is USD 30.00."
            data = {
                "id": "chatcmpl-test",
                "model": "gpt-4o-mini",
                "object": "chat.completion",
                "created": 1,
                "choices": [
                    {
                        "index": 0,
                        "message": msg,
                        "finish_reason": "tool_calls"
                        if "tool_calls" in msg
                        else "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 4,
                    "total_tokens": 14,
                },
            }
            raw = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), LocalModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test-local-only")
    try:
        yield calls
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("target", list(adapters()))
def test_native_agent_calls_tool(tmp_path, endpoint, target):
    p = Project.create(tmp_path / "project", "Report", backend=target, example=True)
    p.data["steps"] = [
        {
            "id": "review",
            "label": "Expense reviewer",
            "kind": "agent",
            "tools": ["expense_totals"],
        }
    ]
    result = p.run("Find the total")
    assert "30.00" in result
    assert any(
        m.get("role") == "tool" and "30.00" in str(m.get("content"))
        for req in endpoint
        for m in req["messages"]
    )


def test_usage_and_private_trace(tmp_path, endpoint):
    from loomfield.runner import execute

    p = Project.create(tmp_path / "source", instructions="Summarize")
    reply = execute(p.export(tmp_path / "out"), "langchain", {"text": "private sample"})
    assert any(
        e["event"] == "usage" and e["input_tokens"] == 10 and e["output_tokens"] == 4
        for e in reply["events"]
    )
    assert "private sample" not in json.dumps(reply["events"])
