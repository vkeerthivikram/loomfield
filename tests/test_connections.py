import subprocess
import sys
from types import SimpleNamespace

import pytest

from loomfield import Project
from loomfield.adapters import Adapter
from loomfield.bundle import connections
from loomfield.runner import uv_binary
from loomfield.spec import validate


def test_missing_key_is_actionable(monkeypatch):
    monkeypatch.setattr(connections, "secret", lambda key: None)
    with pytest.raises(ValueError, match="Connect OPENAI_API_KEY"):
        connections.complete(
            {"provider": "openai", "model": "fixture"}, "instructions", "input"
        )


def test_anthropic_authoring_contract(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "local-test")

    def request(url, body, headers):
        assert url.endswith("/v1/messages") and headers["x-api-key"] == "local-test"
        assert (
            body["system"] == "instructions"
            and body["messages"][0]["content"] == "input"
        )
        return {"content": [{"type": "text", "text": "draft"}]}

    monkeypatch.setattr(connections, "json_http", request)
    assert (
        connections.complete(
            {"provider": "anthropic", "model": "fixture"}, "instructions", "input"
        )
        == "draft"
    )


def test_bedrock_profile_and_region(monkeypatch):
    import boto3

    def session(**kwargs):
        assert kwargs == {"profile_name": "work", "region_name": "us-east-1"}

        def converse(**args):
            assert args["modelId"] == "fixture" and args["system"] == [
                {"text": "instructions"}
            ]
            return {"output": {"message": {"content": [{"text": "draft"}]}}}

        return SimpleNamespace(
            client=lambda service: SimpleNamespace(converse=converse)
        )

    monkeypatch.setattr(boto3, "Session", session)
    assert (
        connections.complete(
            {
                "provider": "bedrock",
                "model": "fixture",
                "profile": "work",
                "region": "us-east-1",
            },
            "instructions",
            "input",
        )
        == "draft"
    )


def test_plugin_can_supply_own_native_module(tmp_path, monkeypatch):
    import importlib

    module = importlib.import_module("loomfield.adapters")

    class Plugin(Adapter):
        def render(self, project):
            return "def run(value, allowed=()):\n    return value\n"

    environment = tmp_path / "environment"
    environment.mkdir()
    (environment / "pyproject.toml").write_text(
        '[project]\nname="test-adapter-native"\nversion="1.0"\nrequires-python=">=3.11,<3.14"\ndependencies=[]\n[project.optional-dependencies]\ntest_adapter=[]\n'
    )
    subprocess.run(
        [uv_binary(), "lock", "--offline", "--python", sys.executable],
        cwd=environment,
        check=True,
    )
    plugin = Plugin("test_adapter", "", environment=environment)
    entry = SimpleNamespace(load=lambda: lambda: plugin)
    monkeypatch.setattr(module, "entry_points", lambda **kw: [entry])
    project = Project.create(tmp_path / "project", backend="test_adapter")
    dest = project.export(tmp_path / "native")
    assert (dest / "native.py").read_text() == plugin.render(project.data)
    assert Project.open(dest).custom_backend is None
    assert project.run({"example": 42}) == {"example": 42}


def test_invalid_tool_declarations(tmp_path):
    p = Project.create(tmp_path / "p")
    for t in (
        {"kind": "command", "argv": "echo"},
        {"kind": "http", "url": "https://{hostname}/items"},
    ):
        p.data["tools"] = {"operation": t}
        with pytest.raises(ValueError):
            validate(p.data)
