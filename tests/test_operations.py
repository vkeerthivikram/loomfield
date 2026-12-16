import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from zipfile import ZipFile

import pytest

from loomfield import Project
from loomfield.bundle import connections
from loomfield.bundle.toolkit import effect, invoke
from loomfield.runner import execute
from loomfield.server import export_zip


@pytest.mark.parametrize("backend", ["langchain", "langgraph", "crewai"])
def test_bounded_loop(backend, tmp_path):
    p = Project.create(tmp_path / "job", backend=backend)
    p.register_tool(
        "tick", "def run(v):\n    return {'again': v['n'] > 1, 'n': v['n'] - 1}\n"
    )
    p.data["steps"] = [
        dict(
            id="loop",
            kind="loop",
            field="again",
            equals=True,
            limit=2,
            body=[dict(id="decrement", kind="tool", tool="tick")],
        )
    ]
    assert p.run({"again": True, "n": 2}) == {"again": False, "n": 0}
    with pytest.raises(ValueError, match="limit"):
        p.run({"again": True, "n": 3})


def test_cancel_native_process(tmp_path):
    p = Project.create(tmp_path / "job", example=True)
    t = {
        "kind": "command",
        "argv": [sys.executable, "-c", "import time; time.sleep(60)"],
    }
    p.data.update(
        tools={"slow": t}, steps=[{"id": "delay", "kind": "tool", "tool": "slow"}]
    )
    stop = threading.Event()
    seen = []

    def event(e):
        seen.append(e)
        if e["event"] == "tool":
            stop.set()

    start = time.monotonic()
    with pytest.raises(ValueError, match="cancelled"):
        execute(
            p.export(tmp_path / "out"), p.data["backend"], {}, [effect(t)], stop, event
        )
    assert seen and time.monotonic() - start < 45


def test_machine_local_file_and_secrets(tmp_path, monkeypatch):
    p = Project.create(tmp_path / "job", example=True)
    output = tmp_path / "result.txt"
    monkeypatch.setenv("LOOMFIELD_FILE_REPORT", str(output))
    tool = {"kind": "file", "mode": "write", "binding": "report"}
    with pytest.raises(ValueError, match="permission"):
        invoke(p.path, tool, "hello", [])
    invoke(p.path, tool, "hello", [effect(tool)])
    assert invoke(p.path, dict(tool, mode="read"), {}, []) == "hello"
    (p.path / "tools").mkdir()
    (p.path / "tools/.env").write_text("TOP_SECRET=example-value")
    archive = ZipFile(BytesIO(export_zip(p)))
    assert not any(name.endswith(".env") for name in archive.namelist())
    assert str(output).encode() not in archive.read("project.json")


def test_documented_api_operation(tmp_path, monkeypatch):
    received = []

    class Operation(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            received.append(
                (
                    self.path,
                    self.headers["Authorization"],
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

    s = ThreadingHTTPServer(("127.0.0.1", 0), Operation)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("STORE_TOKEN", "local-test")
    t = {
        "kind": "http",
        "url": f"http://127.0.0.1:{s.server_port}/orders/{{id}}",
        "method": "POST",
        "secret": "store_token",
    }
    try:
        assert invoke(tmp_path, t, {"id": "a b", "qty": 2}, [effect(t)]) == {"ok": True}
    finally:
        s.shutdown()
        s.server_close()
    assert received == [("/orders/a%20b", "Bearer local-test", {"qty": 2})]


def test_sdk_blocks_stale_source_and_keeps_custom_dependencies(tmp_path):
    p = Project.create(tmp_path / "job", example=True)
    native = p.export(tmp_path / "out")
    stale = Project.open(native)
    (native / "engine.py").write_text(
        (native / "engine.py").read_text() + "\n# local extension\n"
    )
    with pytest.raises(ValueError, match="changed"):
        stale.save()
    (native / "extra.py").write_text("def added():return 3\n")
    with (native / "pyproject.toml").open("a") as f:
        f.write("\n# Project environment customization\n")
    reexport = Project.open(native).export(tmp_path / "new")
    for name in ["engine.py", "extra.py", "pyproject.toml"]:
        assert (reexport / name).read_bytes() == (native / name).read_bytes()


@pytest.mark.parametrize("provider", ["codex", "claude", "copilot"])
def test_official_cli_contract(provider, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-only")
    monkeypatch.setattr(connections.shutil, "which", lambda _: provider)

    def invoke_cli(args, **kwargs):
        assert args[0] == provider
        if provider == "codex":
            assert "read-only" in args
            Path(args[args.index("--output-last-message") + 1]).write_text("ok")
        elif provider == "copilot":
            assert "--deny-tool=*" in args
        else:
            assert args[args.index("--tools") + 1] == ""
        return SimpleNamespace(returncode=0, stdout="ok")

    monkeypatch.setattr(connections.subprocess, "run", invoke_cli)
    assert connections.assistant(provider, "test prompt") == "ok"
