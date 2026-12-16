"""Loopback studio API. The studio and SDK operate on the same project folders."""

import base64
import io
import json
import mimetypes
import os
import secrets
import shutil
import tempfile
import threading
import uuid
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .adapters import adapters
from .author import draft
from .bundle.connections import secret
from .bundle.toolkit import effect
from .jobs import Jobs
from .project import Project, encode
from .spec import identifier, relpath

STATIC = Path(__file__).parent / "static"


def public(p):
    return {
        "id": p.path.name,
        "project": p.data,
        "revision": p.revision,
        "custom": sorted(p.overrides),
        "custom_backend": p.custom_backend,
    }


def export_zip(p):
    with tempfile.TemporaryDirectory() as tmp:
        folder = p.export(Path(tmp) / "project")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for path in folder.rglob("*"):
                if path.is_file():
                    z.write(path, path.relative_to(folder))
        return buf.getvalue()


def import_zip(root, raw):
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = z.infolist()
            if len(entries) > 512 or sum(i.file_size for i in entries) > 24_000_000:
                raise ValueError("Project archive is too large")
            seen = set()
            for entry in entries:
                if entry.is_dir():
                    continue
                rel = relpath(entry.filename)
                if rel.casefold() in seen:
                    raise ValueError("Duplicate file in project")
                seen.add(rel.casefold())
                if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Linked files are unsupported")
                dest = folder / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(entry))
        p = Project.open(folder)
        p.check()
        # Only transfer the verified portable project and its recognized sources.
        dest = root / ("project_" + uuid.uuid4().hex[:12])
        p.export(dest)
        return Project.open(dest)


class Studio:
    def __init__(self, workspace):
        self.root = Path(workspace).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs = Jobs(self.root / ".runs")
        self.drafts = {}
        self.guard = threading.RLock()
        if not self.projects():
            Project.create(
                self.root / "expense_review", name="Expense review", example=True
            )

    def projects(self):
        rows = []
        for path in sorted(self.root.iterdir()):
            if (
                path.is_symlink()
                or path.name.startswith(".")
                or not (path / "project.json").is_file()
            ):
                continue
            try:
                rows.append(
                    {
                        "id": path.name,
                        "name": json.loads((path / "project.json").read_text())["name"],
                    }
                )
            except (ValueError, OSError, KeyError):
                continue
        return rows

    def fetch(self, key):
        if (
            not isinstance(key, str)
            or not key
            or Path(key).name != key
            or key.startswith(".")
            or "/" in key
            or "\\" in key
        ):
            raise ValueError("Invalid project ID")
        path = self.root / key
        if path.is_symlink():
            raise ValueError("Linked project folders are unsupported")
        return Project.open(path)

    def dispatch(self, op, b):
        if op == "list":
            return {
                "projects": self.projects(),
                "backends": list(adapters()),
                "frameworks": [adapter.describe() for adapter in adapters().values()],
            }
        if op == "create":
            p = Project.create(
                self.root / ("project_" + uuid.uuid4().hex[:12]),
                b["name"],
                b.get("backend", "langchain"),
                b.get("instructions", ""),
                b.get("example", False),
            )
            defaults = self.root / ".model-defaults.json"
            if defaults.exists():
                settings = json.loads(defaults.read_text(encoding="utf-8"))
                p.data["author"] = settings["author"]
                if settings["model"]["provider"] in p.check().target.providers:
                    p.data["model"] = settings["model"]
            if "backend" not in b:
                p.data["automatic_backend"] = True
            p.save()
            return public(p)
        if op == "import":
            return public(
                import_zip(self.root, base64.b64decode(b["archive"], validate=True))
            )
        if op == "credential":
            name = b["name"]
            identifier(name.lower())
            import keyring

            try:
                keyring.set_password("Loomfield", name.upper(), b["value"])
            except Exception as e:
                raise ValueError(
                    "Unlock your OS keychain, or use the named environment variable before launching."
                ) from e
            return {"saved": True}
        if op == "connections":
            return {
                "openai": bool(secret("OPENAI_API_KEY")),
                "anthropic": bool(secret("ANTHROPIC_API_KEY")),
                "cli": {
                    k: bool(shutil.which(k)) for k in ("codex", "copilot", "claude")
                },
            }
        p = self.fetch(b["id"])
        if op == "get":
            return public(p)
        if op == "history":
            return self.jobs.history(p.path.name)
        if op == "status":
            return self.jobs.get(p.path.name, b["run"])
        if op == "cancel":
            self.jobs.cancel(p.path.name, b["run"])
            return {"ok": True}
        if b.get("revision") != p.revision:
            raise ValueError("Project changed on disk. Reopen it before continuing.")
        if op == "save":
            p.data = b["project"]
            p.save()
            return public(p)
        if op == "defaults":
            from .project import atomic

            atomic(
                self.root / ".model-defaults.json",
                encode({k: p.data[k] for k in ("model", "author")}).encode(),
            )
            return {"saved": True}
        if op == "source":
            adapter = p.check()
            filename = b.get("file", adapter.target.entry)
            if filename == adapter.target.entry:
                source = p.overrides.get(filename, b"").decode() or adapter.render(
                    p.data
                )
            elif filename in p.overrides:
                source = p.overrides[filename].decode()
            else:
                raise ValueError("Unknown source module")
            return {
                "source": source,
                "files": sorted(p.overrides),
                "entry": adapter.target.entry,
            }
        if op == "export":
            return {"archive": base64.b64encode(export_zip(p)).decode()}
        if op == "draft":
            if p.custom_backend:
                raise ValueError(
                    "Edit the custom source directly, or start a portable copy before revising its workflow."
                )
            reply = draft(p, b["request"], b.get("system_prompt"))
            if "question" in reply:
                return reply
            key = uuid.uuid4().hex
            with self.guard:
                if len(self.drafts) >= 64:
                    self.drafts.pop(next(iter(self.drafts)))
                self.drafts[key] = (p.path.name, p.revision, reply)
            return {
                "token": key,
                "project": reply["project"],
                "summary": reply["summary"],
                "tools": list(reply["generated"]),
            }
        if op == "accept":
            with self.guard:
                saved = self.drafts.pop(b["token"], None)
            if not saved or saved[:2] != (p.path.name, p.revision):
                raise ValueError("Draft expired or project changed")
            p.apply(saved[2])
            return public(p)
        if op in {"effects", "run"}:
            actions = sorted(
                {action for t in p.data["tools"].values() if (action := effect(t))}
            )
            if p.overrides:
                actions.append("Execute hand-edited native code on this computer")
            if op == "effects":
                return actions
            allowed = b.get("allow", [])
            if not set(actions) <= set(allowed):
                raise ValueError("Review the listed operations before running")
            return {"run": self.jobs.start(p, b["value"], allowed)}
        raise ValueError("Unknown studio operation")


def serve(workspace, port=0, open_browser=True):
    studio = Studio(workspace)
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, data, content="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlsplit(self.path).path
            dest = (STATIC / (path.strip("/") or "index.html")).resolve()
            if not dest.is_relative_to(STATIC.resolve()) or not dest.is_file():
                return self.reply(404, b"Missing resource", "text/plain")
            self.reply(
                200,
                dest.read_bytes(),
                mimetypes.guess_type(dest)[0] or "application/octet-stream",
            )

        def do_POST(self):
            if not self.path.startswith("/api/"):
                return self.reply(404, b"{}")
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin", origin) != origin
                or not secrets.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + token
                )
            ):
                return self.reply(
                    403, b'{"error":"Open the studio from its launcher."}'
                )
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 34_000_000:
                    raise ValueError("Request exceeds size limit")
                body = json.loads(self.rfile.read(size))
                if self.path == "/api/quit":
                    if studio.jobs.active:
                        raise ValueError(
                            "Finish or cancel active runs before quitting."
                        )
                    threading.Thread(target=server.shutdown, daemon=True).start()
                    data = {"closed": True}
                else:
                    data = studio.dispatch(self.path[5:], body)
                self.reply(200, encode(data).encode())
            except Exception as exc:
                self.reply(
                    400,
                    encode({"error": str(exc)[:1200] or "Operation failed"}).encode(),
                )

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    host = f"127.0.0.1:{server.server_port}"
    origin = "http://" + host
    url = origin + "/#" + token
    if sys_stdout := getattr(__import__("sys"), "stdout", None):
        print(url, file=sys_stdout, flush=True)
    if path := os.environ.get("LOOMFIELD_LAUNCH_FILE"):
        from .project import atomic

        atomic(Path(path), url.encode())
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        server.server_close()
