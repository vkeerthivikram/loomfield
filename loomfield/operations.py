"""Explicit, foreground deployments of a reviewed project."""

import json
import os
import secrets
import subprocess
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .lab import permissions
from .project import atomic, encode
from .spec import identifier


def reviewed(p, allowed):
    p.check()
    missing = set(permissions(p)) - set(allowed)
    if missing:
        raise ValueError("Review and pass --allow for: " + ", ".join(sorted(missing)))

    def run(value):
        # Project.export checks this object's revision under lock on each invocation.
        return p.run(value, allowed)

    return run


def webhook(run, port, token):
    if len(token) < 24 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError(
            "Set LOOMFIELD_WEBHOOK_TOKEN to a random token of at least 24 ASCII characters."
        )

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, *args):
            pass

        def reply(self, status, data):
            body = encode(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if self.path not in ("/run", "/webhook"):
                return self.reply(404, {"error": "Unknown endpoint"})
            auth = self.headers.get("Authorization", "").encode()
            if not secrets.compare_digest(auth, ("Bearer " + token).encode()):
                return self.reply(401, {"error": "Invalid credential"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 1_000_000:
                    raise ValueError
                value = json.loads(self.rfile.read(size))
            except (ValueError, UnicodeError):
                return self.reply(400, {"error": "Supply a JSON body up to 1 MB."})
            try:
                result = run(value)
            except Exception:
                return self.reply(
                    500, {"error": "Workflow failed. Check the project locally."}
                )
            self.reply(200, {"result": result})

    return HTTPServer(("127.0.0.1", port), Handler)


def mcp_server(run):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as e:
        raise ValueError("Install loomfield[mcp] first.") from e
    server = FastMCP("Loomfield")

    @server.tool()
    def run_project(value: dict) -> dict:
        """Execute the reviewed Loomfield workflow on a JSON object."""
        return {"result": run(value)}

    return server


def schedule(run, value, interval, count):
    if interval < 1 or count < 0:
        raise ValueError("Set a positive interval in seconds and nonnegative count.")
    i = 0
    while not count or i < count:
        if i:
            time.sleep(interval)
        yield run(value)
        i += 1


def recipe(adapter):
    name = identifier(adapter.name)
    from .framework_catalog import builtins

    if name not in {a.name for a in builtins()}:
        raise ValueError("Container builds require a built-in target.")
    entry = adapter.target.entry
    if entry == "native.py":
        base = "python:3.12-slim"
        setup = f"""COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.13.16 && uv sync --locked --no-install-project --extra {name}
COPY . .
"""
        cmd = ["/app/.venv/bin/python", "run.py"]
    elif entry == "native.ts":
        base = "node:24-slim"
        setup = """COPY package*.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY . .
"""
        cmd = ["node", "run.ts"]
    elif entry == "native.go":
        base = "golang:1.26.10"
        setup = """COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN go build -mod=readonly -o /usr/local/bin/workflow .
"""
        cmd = ["/usr/local/bin/workflow"]
    else:
        raise ValueError("No Docker recipe for this language.")
    return f'FROM {base}\nWORKDIR /app\n{setup}RUN chmod -R a+rX /app\nENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1\nUSER 65532:65532\nENTRYPOINT {json.dumps(cmd)}\nCMD ["--input", "-"]\n'


def docker_export(p, dest):
    adapter = p.check()
    files = adapter.files(p.data)
    if any(k in p.overrides for k in adapter.target.dependencies):
        raise ValueError(
            "Review changed dependency manifests outside the container builder."
        )
    path = p.export(dest)
    for name in adapter.target.dependencies:
        if (path / name).read_bytes() != files[name]:
            raise ValueError("Dependency manifest changed.")
    atomic(path / "Dockerfile", recipe(adapter).encode())
    atomic(
        path / ".dockerignore", b".git\n.env*\n.venv\nnode_modules\n.loomfield.lock\n"
    )
    return path


def isolated(p, value, allowed):
    from .runner import _process

    with tempfile.TemporaryDirectory() as tmp:
        root = docker_export(p, Path(tmp) / "project")
        imagefile = Path(tmp) / "image"
        subprocess.run(
            ["docker", "build", "--iidfile", str(imagefile), "."],
            cwd=root,
            check=True,
            timeout=900,
        )
        image = imagefile.read_text().strip()
        argv = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network=none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=128",
            "--memory=1g",
            "--cpus=2",
            image,
            "--input",
            "-",
        ]
        for action in allowed:
            argv += ["--allow", action]
        return _process(root, argv, os.environ.copy(), json.dumps(value), None, None)[
            "result"
        ]


def mcp_bridge(command, tool):
    """The operator supplies the command, never an imported project."""
    import asyncio

    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise ValueError("Install loomfield[mcp] first.") from exc
    if not command:
        raise ValueError("Supply a trusted MCP server executable and arguments.")
    config = StdioServerParameters(command=command[0], args=command[1:])

    async def call(value):
        async with asyncio.timeout(90):
            async with stdio_client(config) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    reply = await session.call_tool(tool, value)
                    if reply.isError:
                        raise ValueError("MCP tool failed.")
                    if reply.structuredContent is not None:
                        return reply.structuredContent
                    return [item.model_dump(mode="json") for item in reply.content]

    def invoke(value):
        if not isinstance(value, dict):
            raise ValueError("MCP arguments must be a JSON object.")
        return asyncio.run(call(value))

    return invoke
