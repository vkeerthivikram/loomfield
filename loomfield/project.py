"""Disk representation, lossless reopening, and standalone export."""

import ast
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .adapters import adapters
from .spec import expenses, fresh, identifier, relpath, validate
from .targets import BUNDLE, PYTHON

SOURCE_SUFFIXES = {".py", ".js", ".mjs", ".ts", ".mts", ".go", ".cs", ".java", ".rs"}
PROJECT_FILES = {
    "project.json",
    "export.json",
    "sample.json",
    "pyproject.toml",
    "uv.lock",
    "package.json",
    "package-lock.json",
}


def native_files(root):
    files = {path.name for path in root.iterdir() if path.suffix in SOURCE_SUFFIXES}
    manifest = root / "export.json"
    if manifest.is_file():
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
        for name in metadata["hashes"]:
            if "/" in relpath(name):
                raise ValueError("Exported framework files must be at the project root")
            files.add(name)
    return files


def encode(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".save-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def portable_asset(rel):
    return not any(
        p.startswith(".") or p == "__pycache__" for p in rel.parts
    ) and rel.suffix.lower() not in {".pyc", ".pem", ".p12", ".key"}


def tree_revision(root):
    if not (root / "project.json").exists():
        return None
    h = hashlib.sha256()
    files = [root / name for name in sorted(PROJECT_FILES | native_files(root))]
    for directory in ("tools", "fixtures", "src"):
        path = root / directory
        if path.exists():
            files.extend(
                sorted(
                    f
                    for f in path.rglob("*")
                    if f.is_file() and portable_asset(f.relative_to(root))
                )
            )
    for f in files:
        if f.is_symlink():
            raise ValueError("Linked project files are unsupported")
        if f.is_file():
            h.update(
                str(f.relative_to(root)).encode()
                + b"\0"
                + hashlib.sha256(f.read_bytes()).digest()
            )
    return h.hexdigest()


def split_native(source, entry="native.py"):
    if entry.endswith(".ts"):
        before, marker, tail = source.partition("const PROJECT: Project = ")
        if not marker:
            raise ValueError("Unrecognized TypeScript project definition")
        fields, length = json.JSONDecoder().raw_decode(tail)
        return fields, before + marker + "..." + tail[length:]
    if entry.endswith(".go"):
        before, marker, tail = source.partition("const projectJSON = ")
        if not marker:
            raise ValueError("Unrecognized Go project definition")
        data, length = json.JSONDecoder().raw_decode(tail)
        return json.loads(data), before + marker + "..." + tail[length:]
    if not entry.endswith(".py"):
        raise ValueError("Project format requires a framework-specific editor")
    tree = ast.parse(source)
    entries = [
        n
        for n in tree.body
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id == "PROJECT"
    ]
    if len(entries) != 1:
        raise ValueError("Unrecognized project definition")
    n = entries[0]
    lines = source.splitlines(keepends=True)
    return ast.literal_eval(n.value), "".join(
        lines[: n.lineno - 1] + ["PROJECT = ...\n"] + lines[n.end_lineno :]
    )


@contextmanager
def project_lock(root):
    # OS advisory locks release on process exit, including crashes.
    with (root / ".loomfield.lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt

            if not f.tell():
                f.write(b"0")
                f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


class Project:
    def __init__(self, path, data, revision=None):
        self.path = Path(path).resolve()
        self.data = data
        self.revision = revision
        self.pending = {}
        self.overrides = {}
        self.custom_backend = None

    @classmethod
    def create(
        cls,
        path,
        name="Untitled project",
        backend="langchain",
        instructions="",
        example=False,
    ):
        p = cls(path, expenses() if example else fresh(name, backend, instructions))
        if example:
            p.data["name"] = name
            p.data["backend"] = backend
        p.save()
        return p

    @classmethod
    def open(cls, path):
        root = Path(path).resolve()
        raw = (root / "project.json").read_bytes()
        p = cls(root, validate(json.loads(raw)), tree_revision(root))
        metadata = root / "export.json"
        if not metadata.exists():
            return p
        m = json.loads(metadata.read_text(encoding="utf-8"))
        # Read code as data. Only a deliberate run executes the export.
        entry = m.get("entry", PYTHON.entry)
        legacy_dependencies = PYTHON.dependencies if "entry" not in m else ()
        generated = set(m["hashes"]) | set(legacy_dependencies)
        for name in sorted(generated | native_files(root)):
            relpath(name)
            actual = (root / name).read_bytes()
            expected = m["hashes"].get(name)
            if expected is None and name in {"pyproject.toml", "uv.lock"}:
                expected = digest((BUNDLE / name).read_bytes())
            if digest(actual) != expected or name in m.get("custom", []):
                if name == entry and name not in m.get("custom", []):
                    try:
                        fields, structure = split_native(actual.decode(), entry)
                        if digest(structure.encode()) == m["structure"]:
                            previous = m.get("fields", {})
                            changed = {
                                k: fields[k]
                                for k in (
                                    "name",
                                    "instructions",
                                    "tools",
                                    "steps",
                                    "model",
                                )
                                if k not in previous or fields[k] != previous[k]
                            }
                            if any(
                                k in previous
                                and p.data[k] != previous[k]
                                and p.data[k] != v
                                for k, v in changed.items()
                            ):
                                raise ValueError("Divergent project and native edits")
                            candidate = {**p.data, **changed}
                            validate(candidate)
                            p.data = candidate
                            continue
                    except (KeyError, ValueError, SyntaxError, UnicodeError, TypeError):
                        pass
                p.overrides[name] = actual
                p.custom_backend = m["backend"]
        return p

    def add_agent(self, name, instructions, tools=()):
        """Append an agent that receives the output of the preceding step."""
        identifier(name)
        self.data["steps"].append(
            {
                "kind": "agent",
                "id": name,
                "label": name.replace("_", " ").title(),
                "instructions": instructions,
                "tools": list(tools),
            }
        )
        return self

    def register_api(self, name, url, method="GET", description="", credential=None):
        identifier(name)
        entry = {
            "kind": "http",
            "url": url,
            "method": method.upper(),
            "description": description,
        }
        if credential:
            entry["secret"] = credential
        self.data["tools"][name] = entry
        return self

    def propose(self, request, system_prompt=None):
        from .author import draft

        return draft(self, request, system_prompt)

    def apply(self, proposal):
        self.data = proposal["project"]
        for name, tool in proposal.get("generated", {}).items():
            self.register_tool(
                name,
                tool["source"],
                self.data["tools"][name].get("description", ""),
                tool["fixtures"],
                language=self.data["tools"][name]["kind"],
            )
        return self.save()

    def register_tool(
        self, name, source, description="", fixture=None, *, language="python"
    ):
        identifier(name)
        if language not in {"python", "javascript"}:
            raise ValueError("Choose Python or JavaScript for the tool source")
        extension = "py" if language == "python" else "js"
        rel = f"tools/{name}.{extension}"
        if language == "python":
            ast.parse(source)
        self.data["tools"][name] = {
            "kind": language,
            "file": rel,
            "description": description,
        }
        self.pending[rel] = source.encode()
        if fixture is not None:
            self.pending[f"fixtures/{name}.json"] = encode(fixture).encode()
        return self

    def check(self):
        validate(self.data)
        registry = adapters()
        backend = self.data["backend"]
        if backend not in registry:
            raise ValueError(f"Install the adapter for {backend}")
        if self.custom_backend and self.custom_backend != backend:
            raise ValueError(f"Custom native code requires {self.custom_backend}.")

        registry[backend].validate(self.data)
        for t in self.data["tools"].values():
            if (
                t["kind"] in {"python", "javascript"}
                and t["file"] not in self.pending
                and not (self.path / t["file"]).is_file()
            ):
                raise ValueError("Missing tool source: " + t["file"])
        return registry[backend]

    def save(self):
        self.check()
        self.path.mkdir(parents=True, exist_ok=True)
        with project_lock(self.path):
            manifest = self.path / "project.json"
            current = tree_revision(self.path)
            if current != self.revision:
                raise ValueError("Project changed on disk. Reopen before saving.")
            for rel, content in self.pending.items():
                atomic(self.path / relpath(rel), content)
            if (self.path / "export.json").exists():
                self._native(self.path)
            raw = encode(self.data).encode()
            atomic(manifest, raw)
            self.revision = tree_revision(self.path)
            self.pending.clear()
        return self

    def _native(self, dest):
        adapter = self.check()
        files = adapter.files(self.data)
        entry = adapter.target.entry
        src = files[entry]
        previous = dest / "export.json"
        if previous.is_file():
            metadata = json.loads(previous.read_text(encoding="utf-8"))
            for name in native_files(dest) - files.keys() - self.overrides.keys():
                old = dest / name
                if (
                    name in metadata["hashes"]
                    and old.is_file()
                    and digest(old.read_bytes()) == metadata["hashes"][name]
                ):
                    old.unlink()
        files.update(self.overrides)
        for name, content in files.items():
            atomic(dest / name, content)
        try:
            fields, structure = split_native(src.decode(), entry)
        except (SyntaxError, ValueError):
            fields, structure = {}, src.decode()
        meta = {
            "backend": adapter.name,
            "entry": entry,
            "hashes": {k: digest(v) for k, v in files.items()},
            "structure": digest(structure.encode()),
            "fields": fields,
            "custom": sorted(self.overrides),
        }
        atomic(dest / "export.json", encode(meta).encode())
        atomic(dest / "sample.json", encode(self.data.get("sample", {})).encode())
        instructions = adapter.target.instructions(adapter.name)
        readme = f"# {self.data['name']}\n\n{instructions}\n\nUse --input path.json for your data. Set the model provider credentials on this machine. Run --help for write permissions. Open this directory with Loomfield to keep editing.\n"
        atomic(dest / "README.md", readme.encode())

    def export(self, destination):
        with project_lock(self.path):
            if self.revision != tree_revision(self.path):
                raise ValueError("Project changed on disk. Reopen before exporting.")
            return self._export_snapshot(destination)

    def _export_snapshot(self, destination):
        destination = Path(destination).resolve()
        if destination.exists():
            raise ValueError("Choose a new export directory.")
        if destination.is_relative_to(self.path):
            raise ValueError("Choose a directory outside the source project.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(dir=destination.parent))
        try:
            for directory in ("tools", "fixtures", "src"):
                src = self.path / directory
                if src.exists():
                    for file in src.rglob("*"):
                        rel = file.relative_to(self.path)
                        if not portable_asset(rel):
                            continue
                        if file.is_symlink():
                            raise ValueError("Project files must be regular files")
                        if file.is_file():
                            atomic(
                                stage / file.relative_to(self.path), file.read_bytes()
                            )
            for rel, content in self.pending.items():
                atomic(stage / relpath(rel), content)
            self._native(stage)
            atomic(stage / "project.json", encode(self.data).encode())
            stage.rename(destination)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return destination

    def run(self, value, allowed=(), *, ollama=False):
        from .runner import execute

        with tempfile.TemporaryDirectory() as tmp:
            dest = self.export(Path(tmp) / "project")
            return execute(
                dest, self.data["backend"], value, allowed, options={"ollama": ollama}
            )["result"]
