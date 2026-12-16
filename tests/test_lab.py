import asyncio
import io
import json
import threading
import time
import zipfile
from contextlib import closing
from http.client import HTTPConnection

import pytest

from loomfield import Project, lab, operations
from loomfield.server import Studio, export_zip, import_zip


@pytest.fixture
def studio(tmp_path):
    return Studio(tmp_path)


def test_folder_zip(studio):
    raw = export_zip(studio.fetch("expense_review"))
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(buf, "w") as z:
        for name in source.namelist():
            z.writestr("edition/" + name, source.read(name))
    assert (
        import_zip(studio.root, buf.getvalue()).data
        == studio.fetch("expense_review").data
    )
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("other/project.json", "{}")
    with pytest.raises(ValueError, match="one project"):
        import_zip(studio.root, buf.getvalue())


def test_report_and_notes(studio, monkeypatch):
    monkeypatch.setattr(lab, "secret", lambda k: None)
    assert not lab.readiness(studio.fetch("expense_review"))["errors"]
    p = studio.dispatch("template", {"key": "document"})
    assert studio.dispatch("readiness", p)["errors"]
    assert not studio.dispatch("readiness", dict(p, ollama=True))["errors"]
    notes = "Launch policy\n\nTravel rules"
    studio.dispatch("context", dict(p, notes=notes))
    assert studio.dispatch("context", p) == notes
    assert lab.augment("travel", notes)["knowledge"][0] == "Travel rules"
    assert notes not in str(studio.fetch(p["id"]).data)
    monkeypatch.setattr(lab.shutil, "which", lambda c: "/dummy")
    monkeypatch.setattr(lab.subprocess, "check_output", lambda *a, **kw: "v20.1.2")
    assert (
        "22.18"
        in lab.preview(studio.fetch("expense_review"), "langchain_ts")["errors"][0]
    )


def test_restore_and_migrate(studio):
    p = studio.dispatch("get", {"id": "expense_review"})
    p["project"]["instructions"] = "Revised"
    saved = studio.dispatch("save", p)
    assert studio.dispatch("versions", saved)[0]["revision"] == p["revision"]
    restored = studio.dispatch("restore", dict(saved, version=p["revision"]))
    assert restored["project"]["instructions"] != "Revised"
    target = dict(saved, target="langgraph_ts")
    assert "runtime.ts" in studio.dispatch("preview", target)["diff"]
    assert studio.dispatch("migrate", target)["project"]["backend"] == "langgraph_ts"
    assert studio.fetch("expense_review").data == saved["project"]
    with pytest.raises(ValueError, match="changed"):
        studio.dispatch("migrate", dict(p, target="langgraph"))


def wait(studio, ctx, predicate):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        row = studio.dispatch("status", ctx)
        if predicate(row):
            return row
        assert row["status"] == "running", row
        time.sleep(0.1)
    pytest.fail("Timeout")


@pytest.mark.parametrize("backend", ["langchain", "langchain_ts", "google_adk_go"])
def test_pause(studio, backend):
    p = studio.dispatch("get", {"id": "expense_review"})
    p["project"]["backend"] = backend
    p = studio.dispatch("save", p)
    p.update(
        studio.dispatch(
            "run",
            dict(
                p,
                value=p["project"]["sample"],
                options={"inspect": True, "breakpoints": ["summarize"]},
            ),
        )
    )
    try:
        row = wait(studio, p, lambda r: r["paused"])
        assert any("output" in e for e in row["events"])
        with pytest.raises(ValueError):
            studio.jobs.resume("wrong", p["run"], "summarize")
        studio.dispatch("resume", dict(p, step="summarize"))
        assert "30.00" in wait(studio, p, lambda r: r["status"] == "done")["result"]
    finally:
        studio.dispatch("cancel", p)


def test_compare_and_regress(studio):
    p = studio.fetch("expense_review")
    case = {"input": p.data["sample"]}
    assert lab.evaluate(p, [case], "langgraph")[0]["passed"]
    assert not lab.evaluate(p, [dict(case, expected="wrong")])[0]["passed"]
    with pytest.raises(ValueError):
        lab.evaluate(p, [case])
    p.data["tools"]["write"] = {"kind": "command", "argv": ["echo", "test"]}
    with pytest.raises(ValueError, match="Review"):
        lab.evaluate(p, [case], "langgraph")


def test_webhook_and_schedule(monkeypatch):
    token = "x" * 32
    with operations.webhook(lambda value: value, 0, token) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for auth, status in [("", 401), (token, 200)]:
                with closing(HTTPConnection(*server.server_address, timeout=5)) as conn:
                    conn.request(
                        "POST",
                        "/webhook",
                        '{"value":1}',
                        {"Authorization": "Bearer " + auth},
                    )
                    r = conn.getresponse()
                    assert r.status == status
                    if status == 200:
                        assert json.loads(r.read()) == {"result": {"value": 1}}
        finally:
            server.shutdown()
            thread.join()
    delays = []
    monkeypatch.setattr(time, "sleep", delays.append)
    assert list(operations.schedule(str, 7, 5, 2)) == ["7", "7"]
    assert delays == [5]


def test_mcp(tmp_path):
    pytest.importorskip("mcp")
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    p = Project.create(tmp_path / "mcp", example=True)

    async def check():
        config = StdioServerParameters(
            command=sys.executable, args=["-m", "loomfield.cli", "mcp", str(p.path)]
        )
        async with stdio_client(config) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = await client.list_tools()
                assert [tool.name for tool in tools.tools] == ["run_project"]
                response = await client.call_tool(
                    "run_project", {"value": p.data["sample"]}
                )
                assert not response.isError
                assert (
                    "USD · Travel: 30.00"
                    in json.loads(response.content[0].text)["result"]
                )

    asyncio.run(check())
    bridge = operations.mcp_bridge(
        [sys.executable, "-m", "loomfield.cli", "mcp", str(p.path)], "run_project"
    )
    assert (
        "USD · Travel: 30.00"
        in json.loads(bridge({"value": p.data["sample"]})[0]["text"])["result"]
    )


@pytest.mark.parametrize(
    "target,cmd",
    [
        ("langchain", "run.py"),
        ("langchain_ts", "run.ts"),
        ("google_adk_go", "/usr/local/bin/workflow"),
    ],
)
def test_docker_context(tmp_path, target, cmd):
    p = Project.create(tmp_path / "p", example=True, backend=target)
    root = operations.docker_export(p, tmp_path / "dest")
    recipe = (root / "Dockerfile").read_text()
    assert cmd in recipe and "USER 65532" in recipe
    assert Project.open(root).data == p.data


def test_batch_studio_comparison(studio, monkeypatch):
    from loomfield import runner

    exports = []
    launch = runner._launch

    def track(dest, backend):
        exports.append((dest, backend))
        return launch(dest, backend)

    monkeypatch.setattr(runner, "_launch", track)
    project = studio.dispatch("get", {"id": "expense_review"})
    cases = [
        {
            "input": {"csv": "category,amount,currency\nCafé,2,EUR"},
            "expected": "EUR · Café: 2",
        },
        {"input": {"csv": "invalid"}},
        {
            "input": {"csv": "category,amount,currency\nFood,5,USD"},
            "expected": "USD · Food: 5",
        },
    ]
    rows = studio.dispatch("evaluate", dict(project, cases=cases, target="langgraph"))
    assert [row["passed"] for row in rows] == [True, False, True]
    assert "CSV needs" in rows[1]["error"]
    assert [backend for _, backend in exports] == ["langchain", "langgraph"]
    assert all(not dest.exists() for dest, _ in exports)


def test_tools_only_matches_worker(studio, monkeypatch):
    from loomfield import runner

    project = studio.dispatch("get", {"id": "expense_review"})
    assert studio.dispatch("readiness", project)["tools_only"]
    cases = [
        {"input": {}, "expected": ""},
        {"input": {"csv": "invalid"}, "expected": ""},
        {
            "input": {"csv": "category,amount,currency\nCafé,2.50,eur"},
            "expected": "EUR · Café: 2.50",
        },
        {"input": {"csv": "category,amount,currency\nFood,1,USD"}, "expected": "wrong"},
    ]
    request = dict(project, cases=cases)
    native = studio.dispatch("evaluate", request)
    monkeypatch.setattr(runner, "_launch", lambda *args: pytest.fail("launched"))
    quick = studio.dispatch("evaluate", dict(request, options={"tools_only": True}))
    assert [r["passed"] for r in quick] == [False, False, True, False]
    for row, reference in zip(quick, native):
        del row["seconds"], reference["seconds"]
        assert row == reference


def test_tools_only_rejects_unsupported_runs(studio):
    p = studio.fetch("expense_review")
    cases = [{"input": {}, "expected": ""}]
    for opts in ({"target": "langgraph"}, {"ollama": True}):
        with pytest.raises(ValueError, match="Tools-only"):
            lab.evaluate(p, cases, tools_only=True, **opts)
    p.overrides["native.py"] = b"# edited"
    with pytest.raises(ValueError, match="Tools-only"):
        lab.evaluate(p, cases, tools_only=True)
    p.overrides.clear()
    p.data["tools"]["expense_totals"] = {"kind": "command", "argv": ["echo"]}
    with pytest.raises(ValueError, match="Tools-only"):
        lab.evaluate(p, cases, tools_only=True)
    p = studio.fetch("expense_review")
    (p.path / "sample.json").write_text("{}")
    with pytest.raises(ValueError, match="changed on disk"):
        lab.evaluate(p, cases, tools_only=True)


def test_batch_eligibility(studio):
    p = studio.fetch("expense_review")
    assert lab._reusable(p)
    assert not lab._reusable(lab.candidate(p, "langchain_ts"))
    p.overrides["native.py"] = b"# edited"
    assert not lab._reusable(p)
    p.overrides.clear()
    p.data["tools"]["custom"] = {"kind": "python"}
    assert not lab._reusable(p)
    del p.data["tools"]["custom"]
    p.data["steps"] = [{"kind": "parallel", "paths": [[{"kind": "agent"}]]}]
    assert not lab._reusable(p)


def test_worker_exit_isolates_next_case(studio, monkeypatch):
    from contextlib import contextmanager

    from loomfield import runner

    @contextmanager
    def broken(dest, backend):
        def fail(value):
            raise BrokenPipeError("lost worker")

        yield fail

    monkeypatch.setattr(runner, "evaluation_worker", broken)
    p = studio.fetch("expense_review")
    case = {
        "input": {"csv": "category,amount,currency\nFood,1,USD"},
        "expected": "USD · Food: 1",
    }
    rows = lab.evaluate(p, [case, case])
    assert rows[0]["error"] == "lost worker"
    assert rows[1]["passed"]
