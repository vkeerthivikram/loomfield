"""Local background runs and resumable access to their traces."""

import json
import tempfile
import threading
import time
import uuid
from pathlib import Path

from .project import atomic, encode
from .runner import execute


class Jobs:
    def __init__(self, root):
        self.root = root
        self.active = {}
        self.locations = {}
        self.lock = threading.Lock()

    def start(self, project, value, allow, options=None):
        from .spec import step_tree

        options = options or {}
        ids = {s["id"] for s in step_tree(project.data["steps"])}
        if not set(options.get("breakpoints", [])) <= ids:
            raise ValueError("Unknown breakpoint")
        key = uuid.uuid4().hex
        flag = threading.Event()
        folder = self.root / project.path.name
        record = {
            "id": key,
            "project": project.path.name,
            "status": "running",
            "started": time.time(),
            "events": [],
            "revision": project.revision,
            "backend": project.data["backend"],
            "paused": [],
            "usage": {},
        }
        with self.lock:
            self.active[key] = (record, flag)
        # Freeze the exact project a user launched before returning their run ID.
        tmp = tempfile.TemporaryDirectory()
        try:
            dest = project.export(Path(tmp.name) / "project")
        except BaseException:
            tmp.cleanup()
            with self.lock:
                self.active.pop(key, None)
            raise

        with self.lock:
            self.locations[key] = dest

        def task():
            def event(data):
                with self.lock:
                    if data.get("event") == "paused":
                        record["paused"].append(data["step"])
                    if data.get("event") == "usage":
                        for metric in ("input_tokens", "output_tokens"):
                            record["usage"][metric] = record["usage"].get(
                                metric, 0
                            ) + int(data[metric])
                    record["events"].append(data)

            try:
                reply = execute(
                    dest,
                    project.data["backend"],
                    value,
                    allow,
                    flag,
                    event,
                    options=options,
                )
                update = {"status": "done", "result": reply["result"]}
            except Exception as exc:
                update = {
                    "status": "cancelled" if flag.is_set() else "failed",
                    "error": str(exc),
                }
            finally:
                tmp.cleanup()
            with self.lock:
                self.locations.pop(key, None)
                record.update(**update, finished=time.time(), paused=[])
                atomic(folder / (key + ".json"), encode(record).encode())
                self.active.pop(key, None)

        threading.Thread(target=task, daemon=True).start()
        return key

    def resume(self, project, key, step):
        from .spec import identifier

        with self.lock:
            if key not in self.active:
                raise ValueError("Run is no longer active")
            r = self.active[key][0]
            if r["project"] != project or step not in r["paused"]:
                raise ValueError("This step is not paused")
            (self.locations[key] / (".pause-" + identifier(step))).unlink()
            r["paused"].remove(step)
        return {"ok": True}

    def get(self, project, key):
        if len(key) != 32 or not all(c in "0123456789abcdef" for c in key):
            raise ValueError("Invalid run ID")
        with self.lock:
            if key in self.active and self.active[key][0]["project"] == project:
                return json.loads(json.dumps(self.active[key][0]))
        return json.loads((self.root / project / (key + ".json")).read_text())

    def cancel(self, project, key):
        with self.lock:
            if key in self.active and self.active[key][0]["project"] == project:
                self.active[key][1].set()

    def history(self, project):
        records = []
        for p in sorted(
            (self.root / project).glob("*.json"),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )[:30]:
            data = json.loads(p.read_text())
            records.append({k: data[k] for k in ("id", "status", "started")})
        with self.lock:
            return [
                {k: r[k] for k in ("id", "status", "started")}
                for r, _ in self.active.values()
                if r["project"] == project
            ] + records
