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
        self.lock = threading.Lock()

    def start(self, project, value, allow):
        key = uuid.uuid4().hex
        flag = threading.Event()
        folder = self.root / project.path.name
        record = {
            "id": key,
            "project": project.path.name,
            "status": "running",
            "started": time.time(),
            "events": [],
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

        def task():
            def event(data):
                with self.lock:
                    record["events"].append(data)

            try:
                reply = execute(
                    dest, project.data["backend"], value, allow, flag, event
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
                record.update(**update, finished=time.time())
                atomic(folder / (key + ".json"), encode(record).encode())
                self.active.pop(key, None)

        threading.Thread(target=task, daemon=True).start()
        return key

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
