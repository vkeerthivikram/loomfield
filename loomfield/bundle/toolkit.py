"""Tool implementations shared by the builder and standalone exports."""

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, urlencode

if __package__:
    from .connections import json_http, require
else:
    from connections import json_http, require

WORKER = """import json, runpy, sys
module=runpy.run_path(sys.argv[1])
print(json.dumps(module['run'](json.load(sys.stdin)),allow_nan=False))
"""


def python_tool(source, value, engine="portable"):
    if engine == "cpython":
        return cpython_tool(source, value)
    if engine != "portable":
        raise ValueError("Unknown Python tool engine")
    from pydantic_monty import Monty

    bundled = (
        Path(getattr(sys, "_MEIPASS", "."))
        / "bin"
        / ("monty.exe" if os.name == "nt" else "monty")
    )
    binary = str(bundled) if bundled.is_file() else None
    with Monty(binary_path=binary, max_processes=1, request_timeout=15) as pool:
        with pool.checkout(
            limits={"max_feed_duration_secs": 5.0, "max_memory": 32_000_000}
        ) as session:
            return session.feed_run(
                source.decode() + "\nrun(tool_input)",
                inputs={"tool_input": value},
                print_callback=lambda *_: None,
            )


def cpython_tool(source, value):
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        (base / "tool.py").write_bytes(source)
        (base / "worker.py").write_text(WORKER)
        args = None
        if (
            sys.platform.startswith("linux")
            and shutil.which("bwrap")
            and Path("/usr/bin/python3").exists()
        ):
            mounts = []
            for path in ["/usr", "/lib", "/lib64", "/bin"]:
                if Path(path).exists():
                    mounts += ["--ro-bind", path, path]
            args = [
                "bwrap",
                "--unshare-all",
                "--die-with-parent",
                "--new-session",
                "--clearenv",
                *mounts,
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--tmpfs",
                "/tmp",
                "--ro-bind",
                folder,
                "/job",
                "/usr/bin/python3",
                "-I",
                "-S",
                "/job/worker.py",
                "/job/tool.py",
            ]
        if args:
            proc = subprocess.run(
                args,
                input=json.dumps(value),
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode == 0:
                return json.loads(proc.stdout)
            if not proc.stderr.startswith("bwrap:"):
                raise ValueError("Python tool failed: " + proc.stderr[-800:])
        engine = shutil.which("docker") or shutil.which("podman")
        if not engine:
            raise ValueError(
                "Python tools need working Linux user namespaces or a running Docker/Podman engine with python:3.12-alpine."
            )
        args = [
            engine,
            "run",
            "--rm",
            "--pull=never",
            "--network",
            "none",
            "--read-only",
            "--memory",
            "128m",
            "--pids-limit",
            "32",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65534:65534",
            "--mount",
            f"type=bind,source={folder},target=/job,readonly",
            "-i",
            "python:3.12-alpine",
            "python",
            "-I",
            "-S",
            "/job/worker.py",
            "/job/tool.py",
        ]
        # The container's unprivileged user needs traversal rights on the dedicated scratch directory.
        base.chmod(0o755)
        proc = subprocess.run(
            args, input=json.dumps(value), capture_output=True, text=True, timeout=30
        )
        if proc.returncode:
            raise ValueError(
                "Isolated worker failed. Check Docker/Podman and its python:3.12-alpine image. "
                + proc.stderr[-500:]
            )
        return json.loads(proc.stdout)


def effect(tool):
    if tool["kind"] == "file" and tool.get("mode") == "write":
        return "Write file " + require("LOOMFIELD_FILE_" + tool["binding"].upper())
    if tool["kind"] == "command":
        return "Run program " + json.dumps(tool["argv"])
    if tool["kind"] == "http" and tool.get("method", "GET") != "GET":
        return tool.get("method", "GET") + " " + tool["url"]
    return None


def invoke(root, tool, value, allowed):
    kind = tool["kind"]
    action = effect(tool)
    if action and action not in allowed:
        raise ValueError("This run needs permission: " + action)
    if kind == "expenses":
        rows = csv.DictReader(io.StringIO(value["csv"]))
        totals = {}
        if not {"category", "amount", "currency"} <= set(rows.fieldnames or []):
            raise ValueError("CSV needs category, amount and currency columns")
        for index, row in enumerate(rows, 2):
            try:
                category = row["category"].strip()
                currency = row["currency"].strip().upper()
                amount = Decimal(row["amount"])
                if not category or not currency or not amount.is_finite():
                    raise ValueError()
            except (ValueError, AttributeError, InvalidOperation, TypeError) as exc:
                raise ValueError(f"Invalid expense on row {index}") from exc
            amounts = totals.setdefault(currency, {})
            amounts[category] = amounts.get(category, Decimal(0)) + amount
        return {
            cur: {cat: format(amt, "f") for cat, amt in sorted(cats.items())}
            for cur, cats in sorted(totals.items())
        }
    if kind == "format_totals":
        return "\n".join(
            f"{currency} · {category}: {amount}"
            for currency, cats in value.items()
            for category, amount in cats.items()
        )
    if kind == "file":
        path = Path(require("LOOMFIELD_FILE_" + tool["binding"].upper())).expanduser()
        if not path.is_absolute():
            raise ValueError("Choose an absolute local file path for this binding")
        if tool.get("mode", "read") == "read":
            if path.stat().st_size > 4_000_000:
                raise ValueError("File exceeds 4 MB")
            return path.read_text(encoding="utf-8")
        text = (
            value
            if isinstance(value, str)
            else json.dumps(value, indent=2, ensure_ascii=False)
        )
        with tempfile.NamedTemporaryFile(
            dir=path.parent, mode="w", encoding="utf-8", delete=False
        ) as f:
            temp = Path(f.name)
            f.write(text)
        try:
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return {"written": len(text.encode("utf-8"))}
    if kind == "python":
        path = (root / tool["file"]).resolve()
        if not path.is_relative_to((root / "tools").resolve()):
            raise ValueError("Invalid tool path")
        return python_tool(path.read_bytes(), value, tool.get("engine", "portable"))
    if kind == "http":
        method = tool.get("method", "GET")
        url = tool["url"]
        headers = {"Content-Type": "application/json"}
        if tool.get("secret"):
            headers["Authorization"] = "Bearer " + require(tool["secret"].upper())
        if isinstance(value, dict):
            value = dict(value)

            def bind_path(match):
                key = match.group(1)
                if key not in value:
                    raise ValueError("Missing URL path parameter: " + key)
                return quote(str(value.pop(key)), safe="")

            url = re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", bind_path, url)
        if method == "GET" and value:
            url += ("&" if "?" in url else "?") + urlencode(value, doseq=True)
        return json_http(url, None if method == "GET" else value, headers, method)
    if kind == "command":
        # A fixed executable and argument vector are chosen in the project. Input is JSON on stdin.
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                k: v
                for k, v in os.environ.items()
                if k in {"PATH", "SystemRoot", "WINDIR", "LANG", "TMP", "TEMP"}
            }
            proc = subprocess.run(
                tool["argv"],
                input=json.dumps(value),
                text=True,
                capture_output=True,
                timeout=30,
                cwd=tmp,
                env=env,
            )
            if proc.returncode:
                raise ValueError(f"Program exited with status {proc.returncode}")
            try:
                return json.loads(proc.stdout)
            except ValueError:
                return proc.stdout.strip()
    raise ValueError("Unknown tool kind")
