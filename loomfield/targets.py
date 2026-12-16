"""Translate an export into operating-system processes, independently of its framework."""

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

BUNDLE = Path(__file__).parent / "bundle"
PYTHON_SUPPORT = (
    "engine.py",
    "toolkit.py",
    "connections.py",
    "run.py",
    "extra_agents.py",
)


@dataclass(frozen=True)
class Launch:
    command: tuple[str, ...]
    environment: dict[str, str]
    prepare: tuple[str, ...] = ()


@dataclass(frozen=True)
class Target:
    """A language target supplies portable files, a launch plan and standalone commands."""

    language: str
    entry: str
    support: tuple[str, ...]
    dependencies: tuple[str, ...]
    providers: frozenset[str]
    tools: frozenset[str]

    def files(self, environment, source):
        folder = Path(environment) if environment else self.bundle
        result = {name: (self.bundle / name).read_bytes() for name in self.support}
        result.update(
            {name: (folder / name).read_bytes() for name in self.dependencies}
        )
        result[self.entry] = source.encode("utf-8")
        return result

    def launch(self, destination, backend, lock_hash):
        raise NotImplementedError

    def instructions(self, backend):
        raise NotImplementedError


def uv_binary():
    bundled = (
        Path(getattr(sys, "_MEIPASS", "."))
        / "bin"
        / ("uv.exe" if os.name == "nt" else "uv")
    )
    if bundled.is_file():
        return str(bundled)
    import uv

    return uv.find_uv_bin()


class PythonTarget(Target):
    bundle = BUNDLE

    def launch(self, destination, backend, lock_hash):
        cache = Path(
            os.environ.get("LOOMFIELD_CACHE", Path.home() / ".cache" / "loomfield")
        ).resolve()
        cache.mkdir(parents=True, exist_ok=True)
        return Launch(
            (
                uv_binary(),
                "run",
                "--locked",
                "--extra",
                backend,
                "--python",
                "3.12",
                "python",
                "run.py",
            ),
            {
                "UV_PROJECT_ENVIRONMENT": str(cache / f"{backend}-{lock_hash}"),
                "PYTHONUNBUFFERED": "1",
                "CREWAI_DISABLE_TELEMETRY": "true",
                "OTEL_SDK_DISABLED": "true",
            },
        )

    def instructions(self, backend):
        return f"Install Python 3.12 and uv.\n\n    uv run --locked --extra {backend} python run.py"


def local_credentials(destination):
    import json

    from .bundle.connections import secret
    from .spec import required_tools

    project = json.loads((destination / "project.json").read_text(encoding="utf-8"))
    names = {"OPENAI_API_KEY"}
    for name in required_tools(project):
        tool = project["tools"][name]
        if tool.get("secret"):
            names.add(tool["secret"].upper())
        if tool["kind"] == "file":
            names.add("LOOMFIELD_FILE_" + tool["binding"].upper())
    return {name: value for name in names if (value := secret(name))}


class GoTarget(Target):
    bundle = BUNDLE / "go"

    def launch(self, destination, backend, lock_hash):
        go = shutil.which("go")
        if not go:
            raise ValueError("Install Go 1.26.10 or newer to run this Go project.")
        executable = str(
            destination
            / (".loomfield-agent.exe" if os.name == "nt" else ".loomfield-agent")
        )
        return Launch(
            (executable,),
            local_credentials(destination),
            (go, "build", "-mod=readonly", "-o", executable, "."),
        )

    def instructions(self, backend):
        return "Install Go 1.26 or newer.\n\n    go run -mod=readonly ."


class NodeTarget(Target):
    bundle = BUNDLE / "node"

    def launch(self, destination, backend, lock_hash):
        node = shutil.which("node")
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not node or not npm:
            raise ValueError(
                "Install Node.js 22.18 or newer with npm to run this TypeScript project."
            )
        return Launch(
            (node, "run.ts"),
            local_credentials(destination),
            (npm, "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"),
        )

    def instructions(self, backend):
        return "Install Node.js 22.18 or newer with npm.\n\n    npm ci --omit=dev --ignore-scripts\n    node run.ts"


GO = GoTarget(
    "Go",
    "native.go",
    ("main.go", "toolkit.go", "adk_agent.go"),
    ("go.mod", "go.sum"),
    frozenset({"openai"}),
    frozenset({"expenses", "format_totals", "http"}),
)

DATA_TOOLS = frozenset({"expenses", "format_totals", "http", "file", "command"})
PYTHON = PythonTarget(
    "Python",
    "native.py",
    PYTHON_SUPPORT,
    ("pyproject.toml", "uv.lock"),
    frozenset({"openai", "anthropic", "bedrock"}),
    DATA_TOOLS | {"python"},
)
TYPESCRIPT = NodeTarget(
    "TypeScript / JavaScript",
    "native.ts",
    ("run.ts", "runtime.ts", "toolkit.ts", "types.ts"),
    ("package.json", "package-lock.json"),
    frozenset({"openai"}),
    DATA_TOOLS | {"javascript"},
)
