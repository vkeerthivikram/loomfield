"""Shared diagnostics, non-destructive migration and evaluation."""

import copy
import difflib
import json
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import ExitStack
from decimal import Context, localcontext
from importlib.metadata import entry_points
from pathlib import Path

from .bundle.connections import secret
from .bundle.toolkit import effect, invoke
from .spec import fresh, identifier, required_tools, step_tree, validate
from .targets import uv_binary

STARTERS = {
    "research": (
        "Research brief",
        "Synthesize only the supplied sources. Cite each claim by source and flag missing evidence.",
        {"topic": "Electric transit", "sources": ["City report: ridership grew 5%."]},
    ),
    "document": (
        "Document extraction",
        "Extract parties, dates, amounts and open questions as JSON. Use null for missing fields.",
        {"text": "Acme owes INR 700 by 2 January."},
    ),
    "support": (
        "Support triage",
        "Classify urgency, draft a reply and indicate whether a human must review. Never send a reply.",
        {"ticket": "My order arrived damaged."},
    ),
    "automation": (
        "Task planner",
        "Turn the request into a dependency-ordered checklist with owners and approval gates.",
        {"request": "Organize a team workshop."},
    ),
}


def templates():
    result = {}
    for key, (name, prompt, sample) in STARTERS.items():
        data = fresh(name, instructions=prompt)
        data["sample"] = sample
        result[key] = data
    from .spec import expenses

    result["expenses"] = expenses()
    for entry in entry_points(group="loomfield.templates"):
        key = identifier(entry.name)
        if key in result:
            raise ValueError("Duplicate template: " + key)
        result[key] = validate(entry.load()())
    return result


def readiness(p, ollama=False):
    adapter = p.check()
    errors = []
    versions = {}

    def runtime(command, minimum):
        path = shutil.which(command)
        label = command + " " + ".".join(map(str, minimum)) + "+"
        if path:
            try:
                # npm.cmd is a command script on Windows.
                raw = subprocess.check_output(
                    [path, "version" if command == "go" else "--version"],
                    timeout=5,
                    text=True,
                    stderr=subprocess.STDOUT,
                ).strip()
                versions[command] = raw[:120]
                if tuple(map(int, re.findall(r"\d+", raw)[: len(minimum)])) >= minimum:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
        errors.append("Install " + label + " and restart Studio.")

    if adapter.target.entry == "native.ts":
        runtime("node", (22, 18))
        runtime("npm", (1,))
    elif adapter.target.entry == "native.go":
        runtime("go", (1, 26, 10))
    elif adapter.target.entry == "native.py":
        try:
            versions["uv"] = str(uv_binary())
        except (ImportError, OSError, FileNotFoundError, RuntimeError):
            errors.append("Install Loomfield with its uv dependency.")
    steps = list(step_tree(p.data["steps"]))
    if any(s["kind"] == "agent" for s in steps):
        model = p.data["model"]
        if not model.get("model", "").strip():
            errors.append("Choose a runtime model ID in Connections.")
        key = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}.get(
            model["provider"]
        )
        if ollama:
            if model["provider"] != "openai":
                errors.append(
                    "Choose OpenAI compatibility in Connections to use Ollama."
                )
        elif key and not secret(key):
            errors.append(
                "Connect " + key + " in Connections or configure a local model."
            )
    for s in steps:
        if s["kind"] == "assistant" and not shutil.which(s["provider"]):
            errors.append("Install and sign in to " + s["provider"] + " for " + s["id"])
    for name in required_tools(p.data):
        t = p.data["tools"][name]
        key = (
            "LOOMFIELD_FILE_" + t["binding"].upper()
            if t["kind"] == "file"
            else t.get("secret", "").upper()
        )
        if key and not secret(key):
            errors.append("Set " + key + " for " + name)
    return dict(
        backend=adapter.name,
        versions=versions,
        errors=sorted(set(errors)),
        tools_only=not ollama and _can_check_tools(p),
    )


def candidate(p, target):
    q = copy.deepcopy(p)
    q.data.update(backend=identifier(target), automatic_backend=False)
    q.check()
    return q


def preview(p, target, ollama=False):
    try:
        q = candidate(p, target)
    except ValueError as e:
        return dict(error=str(e), diff="")

    def source(project):
        a = project.check()
        return (
            project.overrides.get(a.target.entry, a.render(project.data).encode())
            .decode()
            .splitlines(True)
        )

    return dict(
        error="",
        diff="".join(
            difflib.unified_diff(source(p), source(q), p.data["backend"], target)
        ),
        **readiness(q, ollama),
    )


def permissions(p):
    actions = {a for t in p.data["tools"].values() if (a := effect(t))}
    if p.overrides:
        actions.add("Execute hand-edited native code on this computer")
    return sorted(actions)


def evaluate(
    p, cases, target=None, allowed=(), *, ollama=False, notes=None, tools_only=False
):
    if not isinstance(cases, list) or not 1 <= len(cases) <= 100:
        raise ValueError("Provide 1–100 test cases.")
    if tools_only:
        # Validate and execute the same snapshot, even if the SDK caller edits p.
        p = copy.deepcopy(p)
        validate(p.data)
        if target or ollama or not _can_check_tools(p):
            raise ValueError(
                "Tools-only checks require a built-in Python workflow with only "
                "sequential expense and formatting tools, no comparison or Ollama."
            )
    other = candidate(p, target) if target else None
    if not set(permissions(p)) <= set(allowed):
        raise ValueError("Review required operations before evaluating.")
    for case in cases:
        if (
            not isinstance(case, dict)
            or "input" not in case
            or ("expected" not in case and not other)
        ):
            raise ValueError(
                "Each case needs input and an expected output unless comparing targets."
            )
    if tools_only:
        return _evaluate_cases(cases, _tool_runner(p), None, notes)
    with ExitStack() as stack:
        run = _case_runner(stack, p, len(cases), allowed, ollama)
        compare = (
            _case_runner(stack, other, len(cases), allowed, ollama) if other else None
        )
        return _evaluate_cases(cases, run, compare, notes)


def _reusable(p):
    from .framework_catalog import builtins
    from .targets import PythonTarget

    return (
        not p.overrides
        and not p.custom_backend
        and not p.pending
        and all(
            t["kind"] in {"expenses", "format_totals"} for t in p.data["tools"].values()
        )
        and all(
            s["kind"] in {"tool", "branch", "loop", "parallel"}
            for s in step_tree(p.data["steps"])
        )
        and any(
            a.name == p.data["backend"] and isinstance(a.target, PythonTarget)
            for a in builtins()
        )
    )


def _can_check_tools(p):
    return all(s["kind"] == "tool" for s in p.data["steps"]) and _reusable(p)


def _tool_runner(p):
    """Check pure tools without exporting or claiming to exercise the framework."""
    from .project import project_lock, tree_revision

    with project_lock(p.path):
        if p.revision != tree_revision(p.path):
            raise ValueError("Project changed on disk. Reopen before evaluating.")
    tools = [p.data["tools"][step["tool"]] for step in p.data["steps"]]

    def run(value):
        try:
            # Match the worker's JSON boundary and independent decimal context.
            value = json.loads(json.dumps(value))
            with localcontext(Context()):
                for tool in tools:
                    value = invoke(p.path, tool, value, ())
            return value
        except Exception as exc:
            raise ValueError(f"{type(exc).__name__}: {exc}"[-2500:]) from exc

    return run


def _case_runner(stack, project, count, allowed, ollama):
    from .runner import evaluation_worker

    def isolated(value):
        return project.run(value, allowed, ollama=ollama)

    if count < 2 or ollama or not _reusable(project):
        return isolated

    worker = None

    def run(value):
        nonlocal worker
        # Start lazily so export failures remain case errors and unused targets stay idle.
        if worker is None:
            root = stack.enter_context(tempfile.TemporaryDirectory())
            dest = project.export(Path(root) / "project")
            worker = stack.enter_context(
                evaluation_worker(dest, project.data["backend"])
            )
        try:
            return worker(value)
        except OSError:
            # Never retry a failed case. Isolate subsequent runs after a broken pipe.
            worker = isolated
            raise

    return run


def _evaluate_cases(cases, run, compare, notes):
    rows = []
    for i, case in enumerate(cases):
        start = time.monotonic()
        row = {"case": case.get("name", i + 1), "passed": False}
        try:
            value = (
                augment(case["input"], notes) if notes is not None else case["input"]
            )
            actual = run(value)
            row["actual"] = actual
            if compare:
                row["candidate"] = compare(value)

            def same(a, b):
                return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)

            row["passed"] = (
                "expected" not in case or same(actual, case["expected"])
            ) and (not compare or same(actual, row["candidate"]))
            if "expected" in case:
                row["expected"] = case["expected"]
        except (ValueError, OSError) as exc:
            row["error"] = str(exc)
        row["seconds"] = round(time.monotonic() - start, 3)
        rows.append(row)
    return rows


def augment(value, notes):
    """Select short, relevant paragraphs from explicitly enabled project notes."""
    terms = set(re.findall(r"\w+", json.dumps(value, ensure_ascii=False).casefold()))

    def score(paragraph):
        return len(terms.intersection(re.findall(r"\w+", paragraph.casefold())))

    paragraphs = [x.strip() for x in notes.split("\n\n") if x.strip()]
    if not paragraphs:
        raise ValueError("Add project notes before enabling knowledge.")
    return {
        "input": value,
        "knowledge": [
            x[:2000] for x in sorted(paragraphs, key=score, reverse=True)[:4]
        ],
    }
