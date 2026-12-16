import argparse
from pathlib import Path

from loomfield.server import serve


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--workspace", type=Path, default=Path.home() / "Documents" / "Loomfield"
    )
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    serve(args.workspace, args.port, not args.no_browser)


if __name__ == "__main__":
    main()
