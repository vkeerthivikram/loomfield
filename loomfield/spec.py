"""Validation shared by project creation, editing, import, and export."""

import re
from pathlib import PurePosixPath

IDENT = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
KINDS = {"tool", "agent", "assistant", "branch", "loop", "parallel"}
TOOL_KINDS = {
    "expenses",
    "format_totals",
    "python",
    "javascript",
    "http",
    "command",
    "file",
}
PROVIDERS = {"openai", "anthropic", "bedrock", "codex", "copilot", "claude"}


def relpath(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError("Expected a relative project path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(x in {"", ".", ".."} for x in value.split("/")):
        raise ValueError(f"Unsafe project path: {value}")
    return value


def identifier(value):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise ValueError(f"Invalid identifier: {value!r}")
    return value


def validate(d):
    if (
        d.get("version") != 1
        or not isinstance(d.get("name"), str)
        or not d["name"].strip()
    ):
        raise ValueError("A version 1 project needs a name")
    if not isinstance(d.get("instructions"), str):
        raise ValueError("Instructions must be text")
    identifier(d["backend"])
    for field in ("author", "model"):
        p = d[field]
        if set(p) - {"provider", "model", "profile", "region"}:
            raise ValueError(
                "Model settings accept provider, model ID, AWS profile and region. Store credentials separately."
            )
        if p.get("provider") not in PROVIDERS or not isinstance(
            p.get("model", ""), str
        ):
            raise ValueError("Choose a supported connection")
    if d["model"]["provider"] not in {"openai", "anthropic", "bedrock"}:
        raise ValueError("Assign coding assistants to a delegated step")
    for name, t in d["tools"].items():
        identifier(name)
        if t.get("kind") not in TOOL_KINDS:
            raise ValueError("Unknown tool kind")
        if t["kind"] in {"python", "javascript"} and not (
            relpath(t["file"]).startswith("tools/")
            and t["file"].endswith(".py" if t["kind"] == "python" else ".js")
        ):
            raise ValueError(
                "Python and JavaScript tools belong in tools/ with their native file extension"
            )
        if t["kind"] == "http":
            from urllib.parse import urlsplit

            u = urlsplit(t["url"])
            if u.query:
                raise ValueError(
                    "Keep query parameters and credentials out of operation URLs. Supply parameters as tool inputs."
                )
            if (
                u.scheme not in {"http", "https"}
                or not u.hostname
                or "{" in u.netloc
                or "}" in u.netloc
                or u.username
                or u.password
                or u.fragment
            ):
                raise ValueError(
                    "Use an HTTP(S) operation URL without embedded credentials"
                )
            if t.get("method", "GET") not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                raise ValueError("Unsupported HTTP method")
            if t.get("secret"):
                identifier(t["secret"])
        if t["kind"] == "file":
            identifier(t["binding"])
            if t.get("mode", "read") not in {"read", "write"}:
                raise ValueError("File mode must be read or write")
        if t["kind"] == "command":
            if (
                not isinstance(t.get("argv"), list)
                or not t["argv"]
                or not all(isinstance(v, str) and "\0" not in v for v in t["argv"])
            ):
                raise ValueError("Command requires an argument list")
    ids = set()

    def visit(steps, depth=0):
        if depth > 12 or not isinstance(steps, list) or not steps:
            raise ValueError("Each workflow path needs steps (maximum nesting 12)")
        for s in steps:
            i = identifier(s["id"])
            if i in ids or len(ids) >= 256:
                raise ValueError("Use unique step IDs and at most 256 steps")
            ids.add(i)
            k = s.get("kind")
            if k not in KINDS:
                raise ValueError(f"Unknown step type: {k}")
            if k == "tool" and s.get("tool") not in d["tools"]:
                raise ValueError("Step references a missing tool")
            if k == "agent" and any(t not in d["tools"] for t in s.get("tools", [])):
                raise ValueError("Agent references a missing tool")
            if k == "assistant" and s.get("provider") not in {
                "codex",
                "copilot",
                "claude",
            }:
                raise ValueError("Select a coding assistant")
            if k in {"loop", "branch"}:
                if not isinstance(s.get("field"), str) or "equals" not in s:
                    raise ValueError("Condition needs a field and comparison value")
            if k == "loop":
                if type(s.get("limit")) is not int or not 1 <= s["limit"] <= 100:
                    raise ValueError("Choose a loop limit from 1 to 100")
                visit(s["body"], depth + 1)
            if k == "branch":
                visit(s["yes"], depth + 1)
                visit(s["no"], depth + 1)
            if k == "parallel":
                if not 2 <= len(s["paths"]) <= 16:
                    raise ValueError("Choose 2–16 parallel paths")
                for path in s["paths"]:
                    visit(path, depth + 1)

    visit(d["steps"])
    return d


def step_tree(steps):
    """Yield every workflow step, including branches and nested sequences."""
    for step in steps:
        yield step
        for field in ("yes", "no", "body"):
            if field in step:
                yield from step_tree(step[field])
        for path in step.get("paths", []):
            yield from step_tree(path)


def required_tools(project):
    return {
        name
        for step in step_tree(project["steps"])
        for name in (
            [step["tool"]] if step["kind"] == "tool" else step.get("tools", [])
        )
    }


def fresh(name, backend="langchain", instructions=""):
    model = {"provider": "openai", "model": "gpt-4o-mini"}
    return dict(
        version=1,
        name=name,
        instructions=instructions,
        backend=backend,
        author=dict(model),
        model=model,
        tools={},
        steps=[dict(id="answer", kind="agent", label="Answer", tools=[])],
        sample={"question": "What can you help me with?"},
    )


def expenses():
    d = fresh(
        "Expense review",
        instructions="Summarize expenses by category and keep currencies separate.",
    )
    d.update(
        tools={
            "expense_totals": {
                "kind": "expenses",
                "description": "Sum an expense CSV by currency and category.",
            },
            "summary": {
                "kind": "format_totals",
                "description": "Format category totals for review.",
            },
        },
        steps=[
            {
                "id": "read_expenses",
                "label": "Read expenses",
                "kind": "tool",
                "tool": "expense_totals",
            },
            {
                "id": "summarize",
                "label": "Summarize",
                "kind": "tool",
                "tool": "summary",
            },
        ],
        sample={
            "csv": "category,amount,currency\nTravel,24.50,USD\nMeals,15.00,USD\nTravel,5.50,USD\nMeals,250.00,INR"
        },
    )
    return d
