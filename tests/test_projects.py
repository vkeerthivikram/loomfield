import json
import sys
import zipfile
from io import BytesIO

import pytest

from loomfield import Project, adapters
from loomfield.bundle.toolkit import effect, invoke
from loomfield.server import Studio, export_zip, import_zip
from loomfield.spec import validate

EXPECTED = "INR · Meals: 250.00\nUSD · Meals: 15.00\nUSD · Travel: 30.00"


@pytest.fixture
def p(tmp_path):
    return Project.create(tmp_path / "source", name="Travel ledger", example=True)


@pytest.mark.parametrize("backend", list(adapters()))
def test_native_export_studio_roundtrip(p, backend, tmp_path):
    p.data["backend"] = backend
    assert p.run(p.data["sample"]) == EXPECTED
    dest = p.export(tmp_path / "out")
    native = dest / adapters()[backend].target.entry
    assert "loomfield import" not in native.read_text()
    back = Project.open(dest)
    assert back.data == p.data
    new = import_zip(tmp_path, export_zip(back))
    assert new.data == p.data


@pytest.mark.parametrize("backend", ["langchain", "langgraph", "crewai"])
def test_nested_graphs(p, backend):
    p.data["backend"] = backend

    def totals(i):
        return {"id": "calc_" + i, "kind": "tool", "tool": "expense_totals"}

    p.data["steps"] = [
        {
            "id": "choose",
            "kind": "branch",
            "field": "enabled",
            "equals": True,
            "yes": [
                {
                    "id": "both",
                    "kind": "parallel",
                    "paths": [[totals("left")], [totals("right")]],
                }
            ],
            "no": [totals("other")],
        }
    ]
    out = p.run({**p.data["sample"], "enabled": True})
    assert len(out) == 2 and out[0] == out[1] and out[0]["USD"]["Travel"] == "30.00"


@pytest.mark.parametrize("backend", ["langchain", "langgraph", "crewai"])
def test_failure_is_observable(p, backend):
    p.data["backend"] = backend
    with pytest.raises(ValueError):
        p.run({"csv": "badheader\n7"})


def test_native_edits(p, tmp_path):
    dest = p.export(tmp_path / "out")
    native = dest / "native.py"
    native.write_text(
        native.read_text().replace(
            "Summarize expenses by category", "Roll up expenses by category"
        )
    )
    reopened = Project.open(dest)
    assert reopened.data["instructions"].startswith("Roll up")
    assert not reopened.overrides
    native.write_text(native.read_text() + "\n# Keep my custom code\n")
    reopened = Project.open(dest)
    assert reopened.custom_backend == "langchain"
    new = reopened.export(tmp_path / "again")
    assert (new / "native.py").read_bytes() == native.read_bytes()
    assert Project.open(new).custom_backend == "langchain"
    reopened.data["backend"] = "crewai"
    with pytest.raises(ValueError, match="requires langchain"):
        reopened.check()


@pytest.mark.isolated_tool
def test_sdk_handoff_and_stale_save(p):
    old = Project.open(p.path)
    p.register_tool(
        "currency",
        "def run(v):\n    return v['amount'] * v['rate']\n",
        "Convert at the provided rate.",
        [{"input": {"amount": 3, "rate": 2}, "expected": 6}],
    )
    p.data["steps"] = [{"id": "convert", "kind": "tool", "tool": "currency"}]
    p.save()
    assert Project.open(p.path).run({"amount": 3, "rate": 2}) == 6
    with pytest.raises(ValueError, match="changed"):
        old.save()


def test_paths_permissions_and_loop(p, tmp_path):
    tool = {"kind": "command", "argv": [sys.executable, "-c", "print(42)"]}
    with pytest.raises(ValueError, match="permission"):
        invoke(tmp_path, tool, {}, [])
    assert invoke(tmp_path, tool, {}, [effect(tool)]) == 42
    p.data["steps"] = [
        {
            "id": "cycle",
            "kind": "loop",
            "field": "keep",
            "equals": True,
            "limit": 0,
            "body": [{"id": "x", "kind": "agent"}],
        }
    ]
    with pytest.raises(ValueError, match="loop limit"):
        validate(p.data)
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../outside", "no")
    with pytest.raises(ValueError):
        import_zip(tmp_path, buf.getvalue())
    assert not (tmp_path / "outside").exists()


@pytest.mark.isolated_tool
def test_author_fixtures_and_exact_prompt(p, monkeypatch):
    from loomfield.author import draft

    cfg = p.data.copy()
    cfg["tools"] = {
        "double": {
            "kind": "python",
            "file": "tools/double.py",
            "description": "Double a number",
        }
    }
    cfg["steps"] = [{"id": "double_value", "kind": "tool", "tool": "double"}]
    gen = {
        "source": "def run(v): return v*2",
        "fixtures": [{"input": 3, "expected": 6}],
    }
    monkeypatch.setattr(
        "loomfield.author.complete",
        lambda *a: json.dumps(
            {"project": cfg, "generated": {"double": gen}, "summary": "Double a number"}
        ),
    )
    assert (
        draft(p, "double the input", "Exact text")["project"]["instructions"]
        == "Exact text"
    )
    gen["fixtures"][0]["expected"] = 7
    with pytest.raises(ValueError, match="fixture"):
        draft(p, "double")


def test_studio_refuses_unapproved_writes(tmp_path):
    app = Studio(tmp_path)
    got = app.dispatch("get", {"id": "expense_review"})
    got["project"]["tools"]["notify"] = {
        "kind": "http",
        "method": "POST",
        "url": "https://example.org/messages",
    }
    got = app.dispatch("save", got)
    assert app.dispatch("effects", got) == ["POST https://example.org/messages"]
    with pytest.raises(ValueError, match="Review"):
        app.dispatch("run", {**got, "value": {}})


def test_plugin_contract(p):
    for name, adapter in adapters().items():
        assert {"agent", "tool", "parallel", "branch", "loop"} <= adapter.features
        if adapter.target.language == "Python":
            compile(adapter.render(p.data), name, "exec")
