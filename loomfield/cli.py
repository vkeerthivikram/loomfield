import argparse
import json
from pathlib import Path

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
        p = Project.open(a.folder)
        if a.cmd == "check":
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
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
