"""Start the packaged app and run the seed project through its local API."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen


def smoke(dist):
    app = dist / "Loomfield" / ("Loomfield.exe" if os.name == "nt" else "Loomfield")
    if platform.system() == "Darwin":
        app = dist / "Loomfield.app" / "Contents" / "MacOS" / "Loomfield"
    with tempfile.TemporaryDirectory() as folder:
        # A launch file also works for packaged GUI executables with no terminal streams.
        marker = Path(folder) / "session"
        proc = subprocess.Popen(
            [str(app.resolve()), "--workspace", folder, "--no-browser"],
            env={**os.environ, "LOOMFIELD_LAUNCH_FILE": str(marker)},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(200):
                if marker.exists() and marker.read_text().strip():
                    break
                if proc.poll() is not None:
                    raise RuntimeError("Launcher exited")
                time.sleep(0.15)
            origin, token = marker.read_text().strip().split("/#")

            def call(op, body):
                req = Request(
                    origin + "/api/" + op,
                    json.dumps(body).encode(),
                    {
                        "Authorization": "Bearer " + token,
                        "Content-Type": "application/json",
                    },
                )
                with urlopen(req, timeout=30) as r:
                    return json.load(r)

            p = call("get", {"id": "expense_review"})
            key = call("run", {**p, "value": p["project"]["sample"]})["run"]
            for _ in range(600):
                r = call("status", {"id": p["id"], "run": key})
                if r["status"] != "running":
                    break
                time.sleep(1)
            assert r.get("result", "").endswith("USD · Travel: 30.00"), r
            print("Packaged studio returned verified expense totals.")
        finally:
            proc.terminate()
            proc.wait(20)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--dist", type=Path, required=True)
    args = p.parse_args()
    smoke(args.dist)
