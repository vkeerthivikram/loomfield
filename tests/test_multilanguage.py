import json
import shutil

import pytest

from loomfield import Project, adapters
from loomfield.server import Studio


def test_catalog_exposes_framework_language_and_native_entry(tmp_path):
    result = Studio(tmp_path).dispatch("list", {})
    catalog = {target["id"]: target for target in result["frameworks"]}
    assert catalog["langgraph_ts"]["language"] == "TypeScript / JavaScript"
    assert catalog["google_adk_go"]["entry"] == "native.go"
    assert set(catalog) == set(result["backends"])


@pytest.mark.parametrize("backend", ["langchain_ts", "google_adk_go"])
def test_recognized_and_custom_edits_round_trip(backend, tmp_path):
    project = Project.create(tmp_path / "p", backend=backend, example=True)
    dest = project.export(tmp_path / "native")
    native = dest / adapters()[backend].target.entry
    native.write_text(
        native.read_text().replace("Summarize expenses", "Review expenses"),
        encoding="utf-8",
    )
    reopened = Project.open(dest)
    assert reopened.data["instructions"].startswith("Review expenses")
    assert reopened.custom_backend is None
    native.write_text(
        native.read_text() + "\n// local customization\n", encoding="utf-8"
    )
    reopened = Project.open(dest)
    assert reopened.custom_backend == backend
    exported = reopened.export(tmp_path / "copy")
    assert (exported / native.name).read_bytes() == native.read_bytes()


def test_new_project_uses_only_compatible_saved_model_defaults(tmp_path):
    app = Studio(tmp_path)
    defaults = {
        "model": {"provider": "bedrock", "model": "saved"},
        "author": {"provider": "codex"},
    }
    (tmp_path / ".model-defaults.json").write_text(json.dumps(defaults))
    created = app.dispatch("create", {"backend": "google_adk_go", "name": "Report"})
    assert created["project"]["model"]["provider"] == "openai"
    assert created["project"]["author"] == defaults["author"]


def test_export_can_change_languages_and_reopen(tmp_path):
    project = Project.create(tmp_path / "p", example=True)
    path = project.export(tmp_path / "native")
    ts = Project.open(path)
    ts.data["backend"] = "langchain_ts"
    ts.save()
    assert not (path / "native.py").exists()
    assert (path / "native.ts").is_file()
    assert Project.open(path).custom_backend is None
    studio = Studio(tmp_path)
    revision = Project.open(path).revision
    result = studio.dispatch("source", {"id": "native", "revision": revision})
    assert result["entry"] == "native.ts"


def test_backend_rejects_unavailable_tools_and_models(tmp_path):
    project = Project.create(tmp_path / "p", backend="google_adk_go")
    project.data["model"]["provider"] = "bedrock"
    with pytest.raises(ValueError, match=r"Go.*requires a model"):
        project.check()
    project.data["model"]["provider"] = "openai"
    project.register_tool("local", "def run(v): return v")
    project.data["steps"][0]["tools"] = ["local"]
    with pytest.raises(ValueError, match="Tool local uses python"):
        project.check()


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required")
def test_generated_javascript_is_verified_and_runnable(tmp_path, monkeypatch):
    from loomfield.author import draft

    project = Project.create(tmp_path / "p", backend="vercel_ai_sdk")
    proposed = {
        **project.data,
        "tools": {
            "double": {
                "kind": "javascript",
                "file": "tools/double.js",
                "description": "Double",
            }
        },
        "steps": [{"id": "convert", "kind": "tool", "tool": "double"}],
    }
    word = {
        "project": proposed,
        "generated": {
            "double": {
                "source": "function run(v) { return v * 2; }",
                "fixtures": [{"input": 4, "expected": 8}],
            }
        },
    }
    monkeypatch.setattr("loomfield.author.complete", lambda *args: json.dumps(word))
    project.apply(draft(project, "Double the input."))
    assert Project.open(project.path).run(21) == 42
    word["generated"]["double"]["fixtures"][0]["expected"] = 9
    with pytest.raises(ValueError, match="failed its fixture"):
        draft(project, "Double the input.")
    word["generated"]["double"]["source"] = "function run(v) { return typeof process; }"
    word["generated"]["double"]["fixtures"][0]["expected"] = "undefined"
    assert draft(project, "Check isolation.")["generated"]
