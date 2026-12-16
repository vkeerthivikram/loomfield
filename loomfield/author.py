"""Generate a project draft and validate generated tools before saving."""

import json
import re
import tempfile
from pathlib import Path

from .adapters import adapters
from .bundle.connections import complete
from .bundle.toolkit import python_tool
from .project import Project
from .runner import verify_javascript
from .spec import identifier, validate

FORMAT = """You design portable agent projects. Return exactly one JSON object with
project (the complete version 1 project), generated (an object keyed by tool ID),
and summary (plain text). Only use the schema and operation vocabulary below.
Project fields: name, version=1, instructions, model, author, backend, tools, steps, sample.
Tool records: expenses or format_totals; http with url, method, optional secret (a lowercase connection name);
python with file tools/ID.py; javascript with file tools/ID.js; file with binding (named local file) and mode read or write; command with argv (a fixed argument array).
Every tool needs a kind and description. Each new code tool MUST have a generated
entry containing source (a top-level run(value) function with JSON input/output and no host imports) and
fixtures (a nonempty list of {input,expected}). Do not invent credentials or routes.
If required service details are missing, return {"question":"specific missing detail"}.
Every step has a unique snake_case id, label and kind. Step kind tool requires tool (ID);
agent has instructions and tools (list of IDs); assistant has provider codex, claude or copilot;
branch has field (dotted input key), equals, yes and no (step lists);
loop has field, equals, limit, body (step list), repeats while equal; parallel has paths
(list of step lists), returns outputs in path order. Each step transforms the previous output.
Amounts must preserve currencies. Use actual user-provided API documentation.
Keep existing connection settings. Never include tokens, passwords or unrequested tools.
Choose the simplest workflow that meets the request."""


def draft(project, request, system_prompt=None):
    if not request.strip():
        raise ValueError("Describe the job or change first")
    target = adapters()[project.data["backend"]]
    raw = complete(
        project.data["author"],
        FORMAT
        + "\nUse only these tool types: "
        + ", ".join(sorted(target.target.tools))
        + ". Use only these step types: "
        + ", ".join(sorted(target.features))
        + ".",
        json.dumps(
            {
                "current": project.data,
                "request": request,
                "exact_system_prompt": system_prompt,
            },
            ensure_ascii=False,
        ),
    ).strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    obj = json.loads(raw)
    if obj.get("question"):
        return {"question": obj["question"]}
    candidate = obj["project"]
    candidate.update({k: project.data[k] for k in ("author", "model", "backend")})
    if system_prompt is not None:
        candidate["instructions"] = system_prompt
    validate(candidate)
    temp = Project(project.path, candidate, project.revision)
    generated = obj.get("generated", {})
    javascript = {}
    for name, t in generated.items():
        identifier(name)
        if name not in candidate["tools"] or candidate["tools"][name]["kind"] not in {
            "python",
            "javascript",
        }:
            raise ValueError("Generated code needs a corresponding tool declaration")
        if not isinstance(t.get("fixtures"), list) or not t["fixtures"]:
            raise ValueError("Generated tools require at least one fixture")
        language = candidate["tools"][name]["kind"]
        if language not in target.target.tools:
            raise ValueError(f"{target.label} does not support {language} tools")
        temp.register_tool(
            name,
            t["source"],
            candidate["tools"][name].get("description", ""),
            t["fixtures"],
            language=language,
        )
        if language == "javascript":
            javascript[name] = t
            continue
        for case in t["fixtures"]:
            if python_tool(t["source"].encode(), case["input"]) != case["expected"]:
                raise ValueError("Generated tool failed its fixture: " + name)
    if project.data.get("automatic_backend"):
        kinds = [s["kind"] for s in candidate["steps"]]
        candidate["backend"] = (
            "langgraph"
            if any(k in {"branch", "loop", "parallel"} for k in kinds)
            else "crewai"
            if kinds.count("agent") > 1
            else "langchain"
        )
        candidate["automatic_backend"] = True
    temp.check()
    if javascript:
        with tempfile.TemporaryDirectory() as folder:
            verify_javascript(
                temp.export(Path(folder) / "project"), candidate["backend"], javascript
            )
    return {
        "project": candidate,
        "summary": str(obj.get("summary", "Review the proposed project.")),
        "generated": generated,
    }
