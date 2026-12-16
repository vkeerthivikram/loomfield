"""Framework adapter contract and plugin discovery."""

import json
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from pprint import pformat

from .spec import KINDS, identifier, required_tools, step_tree
from .targets import GO, PYTHON, TYPESCRIPT, Target


def project_fields(project):
    return {
        key: project[key] for key in ("name", "instructions", "steps", "tools", "model")
    }


@dataclass(frozen=True)
class Adapter:
    """The default adapter renders a Python project. Other languages override render."""

    name: str
    sequence_source: str
    agent_function: str = "lc_agent"
    features: frozenset[str] = frozenset(KINDS)
    environment: Path | None = None
    label: str = ""
    target: Target = PYTHON
    agent_module: str = "engine"

    def describe(self):
        return {
            "id": self.name,
            "label": self.label or self.name,
            "language": self.target.language,
            "entry": self.target.entry,
            "providers": sorted(self.target.providers),
            "features": sorted(self.features),
            "tools": sorted(self.target.tools),
        }

    def validate(self, project):
        name = f"{self.label or self.name} ({self.target.language})"
        provider = project["model"]["provider"]
        for step in step_tree(project["steps"]):
            if step["kind"] not in self.features:
                raise ValueError(f"{name} cannot run {step['id']} ({step['kind']}).")
            if step["kind"] == "agent" and provider not in self.target.providers:
                providers = ", ".join(sorted(self.target.providers))
                raise ValueError(f"{name} requires a model from {providers}.")
        for tool in required_tools(project):
            kind = project["tools"][tool]["kind"]
            if kind not in self.target.tools:
                raise ValueError(f"Tool {tool} uses {kind}, which {name} cannot run.")

    def files(self, project):
        return self.target.files(self.environment, self.render(project))

    def render(self, project):
        fields = pformat(project_fields(project), sort_dicts=False, width=94)
        return (
            '"""Native project. Edit PROJECT to round-trip recognized changes."""\n'
            "from pathlib import Path\nfrom engine import Runtime\n"
            f"from {self.agent_module} import {self.agent_function}\n\n"
            f"PROJECT = {fields}\n\n{self.sequence_source}\n"
            "def run(value, allowed=()):\n"
            f"    return Runtime(Path(__file__).parent, PROJECT, allowed, sequence, {self.agent_function}).invoke(value)\n"
        )


@dataclass(frozen=True)
class NodeAdapter(Adapter):
    sequence_source: str = ""
    target: Target = TYPESCRIPT
    node_agent: str = ""
    node_sequence: str = ""

    def files(self, project):
        files = super().files(project)
        for filename in (self.node_agent, self.node_sequence):
            if filename:
                files[filename] = (TYPESCRIPT.bundle / filename).read_bytes()
        return files

    def render(self, project):
        imports = [
            'import { runProject } from "./runtime.ts";',
            'import type { Json, Project } from "./types.ts";',
            f'import {{ agent }} from "./{self.node_agent}";',
        ]
        args = "PROJECT, value, allowed, agent"
        if self.node_sequence:
            imports.append(f'import {{ sequence }} from "./{self.node_sequence}";')
            args += ", sequence"
        fields = json.dumps(project_fields(project), ensure_ascii=False, indent=2)
        return "\n".join(imports) + (
            f"\n\nconst PROJECT: Project = {fields};\n\n"
            "export function run(value: Json, allowed: string[] = []) {\n"
            f"  return runProject({args});\n}}\n"
        )


@dataclass(frozen=True)
class GoAdapter(Adapter):
    sequence_source: str = ""
    target: Target = GO

    def render(self, project):
        definition = json.dumps(project_fields(project), ensure_ascii=False)
        return (
            "package main\n\nconst projectJSON = "
            + json.dumps(definition, ensure_ascii=False)
            + "\n"
        )


def adapters():
    from .framework_catalog import builtins

    registry = {entry.name: entry for entry in builtins()}
    for entry in entry_points(group="loomfield.adapters"):
        adapter = entry.load()()
        identifier(adapter.name)
        if adapter.name in registry:
            raise ValueError("Duplicate adapter: " + adapter.name)
        if not adapter.environment:
            raise ValueError("Adapter must provide a locked environment")
        registry[adapter.name] = adapter
    return registry
