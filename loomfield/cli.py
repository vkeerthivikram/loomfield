import argparse
import json
import os
import subprocess
from pathlib import Path

from . import lab, operations
from .project import Project


def desktop():
    from .server import serve

    serve(Path.home() / "Documents" / "Loomfield")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build and run portable native agent projects."
    )
    commands = parser.add_subparsers(dest="cmd", required=True)
    studio = commands.add_parser("studio")
    studio.add_argument(
        "--workspace", type=Path, default=Path.home() / "Documents" / "Loomfield"
    )
    studio.add_argument("--port", type=int, default=0)
    studio.add_argument("--no-browser", action="store_true")
    create = commands.add_parser("new")
    create.add_argument("folder")
    create.add_argument("--name", default="New project")
    create.add_argument("--backend", default="langchain")
    create.add_argument("--instructions", default="")
    create.add_argument("--expenses", action="store_true")
    for name in ["check", "run", "export"]:
        p = commands.add_parser(name)
        p.add_argument("folder")
        if name == "export":
            p.add_argument("destination")
        if name == "run":
            p.add_argument("--input", type=Path)
            p.add_argument("--allow", action="append", default=[])
    for name in [
        "doctor",
        "evaluate",
        "migrate",
        "preview",
        "api",
        "schedule",
        "mcp",
        "docker",
        "isolated",
    ]:
        cmd = commands.add_parser(name)
        cmd.add_argument("folder")
        if name in {"migrate", "preview"}:
            cmd.add_argument("target")
        if name in {"migrate", "docker"}:
            cmd.add_argument("destination")
        if name in {"api", "schedule", "mcp", "isolated", "evaluate"}:
            cmd.add_argument("--allow", action="append", default=[])
        if name in {"schedule", "isolated"}:
            cmd.add_argument("--input", type=Path)
        if name == "api":
            cmd.add_argument("--port", type=int, default=8080)
        if name == "schedule":
            cmd.add_argument("--every", type=int, required=True)
            cmd.add_argument("--count", type=int, default=1)
        if name == "evaluate":
            cmd.add_argument("cases", type=Path)
            cmd.add_argument("--target")
            cmd.add_argument(
                "--tools-only",
                action="store_true",
                help="Check sequential expense and formatting tools without running the framework",
            )
    bridge = commands.add_parser(
        "mcp-bridge", help="Expose one trusted stdio MCP tool as a local API tool"
    )
    bridge.add_argument("--port", type=int, default=8081)
    bridge.add_argument("tool")
    bridge.add_argument("command", nargs=argparse.REMAINDER)
    catalog = commands.add_parser("adapters")
    catalog.add_argument("--json", action="store_true")
    a = parser.parse_args(argv)
    try:
        if a.cmd == "studio":
            from .server import serve

            return serve(a.workspace, a.port, not a.no_browser)
        if a.cmd == "adapters":
            from .adapters import adapters

            registry = adapters()
            print(
                json.dumps(
                    [adapter.describe() for adapter in registry.values()], indent=2
                )
                if a.json
                else "\n".join(registry)
            )
            return
        if a.cmd == "new":
            Project.create(a.folder, a.name, a.backend, a.instructions, a.expenses)
            return
        if a.cmd == "mcp-bridge":
            run = operations.mcp_bridge(a.command, a.tool)
            with operations.webhook(
                run, a.port, os.getenv("LOOMFIELD_WEBHOOK_TOKEN", "")
            ) as server:
                print("MCP bridge on 127.0.0.1:" + str(server.server_port), flush=True)
                server.serve_forever()
            return
        p = Project.open(a.folder)
        if a.cmd == "doctor":
            result = lab.readiness(p)
            print(json.dumps(result, indent=2))
            if result["errors"]:
                parser.exit(1)
        elif a.cmd == "evaluate":
            rows = lab.evaluate(
                p,
                json.loads(a.cases.read_text()),
                a.target,
                a.allow,
                tools_only=a.tools_only,
            )
            print(json.dumps(rows, indent=2))
            if not all(row["passed"] for row in rows):
                parser.exit(1)
        elif a.cmd == "preview":
            report = lab.preview(p, a.target)
            print(json.dumps(report, indent=2))
            if report["error"]:
                parser.exit(1)
        elif a.cmd == "migrate":
            print(lab.candidate(p, a.target).export(a.destination))
        elif a.cmd == "docker":
            print(operations.docker_export(p, a.destination))
        elif a.cmd == "isolated":
            value = (
                json.loads(a.input.read_text()) if a.input else p.data.get("sample", {})
            )
            print(json.dumps(operations.isolated(p, value, a.allow)))
        elif a.cmd == "api":
            with operations.webhook(
                operations.reviewed(p, a.allow),
                a.port,
                os.getenv("LOOMFIELD_WEBHOOK_TOKEN", ""),
            ) as server:
                print("Serving on 127.0.0.1:" + str(server.server_port), flush=True)
                server.serve_forever()
        elif a.cmd == "mcp":
            operations.mcp_server(operations.reviewed(p, a.allow)).run(
                transport="stdio"
            )
        elif a.cmd == "schedule":
            value = (
                json.loads(a.input.read_text()) if a.input else p.data.get("sample", {})
            )
            for result in operations.schedule(
                operations.reviewed(p, a.allow), value, a.every, a.count
            ):
                print(json.dumps(result), flush=True)
        elif a.cmd == "check":
            p.check()
            print("Project is valid")
        elif a.cmd == "export":
            print(p.export(a.destination))
        elif a.cmd == "run":
            print(
                json.dumps(
                    p.run(
                        json.loads(a.input.read_text())
                        if a.input
                        else p.data.get("sample", {}),
                        a.allow,
                    ),
                    ensure_ascii=False,
                    indent=2,
                )
            )
    except KeyboardInterrupt:
        parser.exit(130)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
