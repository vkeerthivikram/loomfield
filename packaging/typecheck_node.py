"""Type-check generated TypeScript projects and all native Node bindings."""

import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from loomfield import adapters
from loomfield.spec import expenses
from loomfield.targets import TYPESCRIPT


def main():
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Install Node.js with npm")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        node_adapters = [
            adapter for adapter in adapters().values() if adapter.target is TYPESCRIPT
        ]
        for adapter in node_adapters:
            for filename, contents in adapter.files(expenses()).items():
                if filename == adapter.target.entry:
                    (root / f"native_{adapter.name}.ts").write_bytes(contents)
                (root / filename).write_bytes(contents)
        shutil.copyfile(TYPESCRIPT.bundle / "verify_tools.ts", root / "verify_tools.ts")
        subprocess.run(
            [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
            cwd=root,
            check=True,
        )
        subprocess.run(
            [
                "node",
                "node_modules/typescript/bin/tsc",
                "--noEmit",
                "--target",
                "ES2023",
                "--module",
                "NodeNext",
                "--moduleResolution",
                "NodeNext",
                "--allowImportingTsExtensions",
                "--strict",
                "--skipLibCheck",
                *sorted(path.name for path in root.glob("*.ts")),
            ],
            cwd=root,
            check=True,
        )


if __name__ == "__main__":
    main()
