"""Execute exports with a shared, lock-keyed native environment."""

import json
import os
import signal
import subprocess
import threading
import time
from contextlib import contextmanager

from .adapters import adapters
from .project import digest
from .targets import uv_binary as uv_binary


def stop_tree(proc):
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def execute(dest, backend, value, allowed=(), cancel=None, event=None, *, options=None):
    launch = _launch(dest, backend)
    if event:
        event({"event": "Preparing locked dependencies", "name": backend})
    if launch.prepare:
        _process(
            dest,
            launch.prepare,
            os.environ.copy(),
            None,
            cancel,
            None,
            expect_result=False,
        )
    env = {**os.environ, **launch.environment}
    env.pop("LOOMFIELD_INSPECT", None)
    if options:
        if options.get("inspect"):
            env["LOOMFIELD_INSPECT"] = "1"
        for step in options.get("breakpoints", []):
            from .spec import identifier

            (dest / (".pause-" + identifier(step))).touch()
        if options.get("ollama"):
            if (
                json.loads((dest / "project.json").read_text(encoding="utf8"))["model"][
                    "provider"
                ]
                != "openai"
            ):
                raise ValueError(
                    "Ollama requires an OpenAI-compatible model configuration."
                )
            env.update(
                OPENAI_API_KEY="local",
                OPENAI_BASE_URL="http://127.0.0.1:11434/v1",
            )
    argv = [*launch.command, "--input", "-"]
    for action in allowed:
        argv += ["--allow", action]
    return _process(dest, argv, env, json.dumps(value), cancel, event)


def verify_javascript(destination, backend, tools):
    from .targets import TYPESCRIPT

    verifier = destination / "verify_tools.ts"
    verifier.write_bytes((TYPESCRIPT.bundle / verifier.name).read_bytes())
    launch = TYPESCRIPT.launch(destination, backend, "")
    _process(
        destination,
        launch.prepare,
        os.environ.copy(),
        None,
        None,
        None,
        expect_result=False,
    )
    return _process(
        destination,
        (launch.command[0], verifier.name),
        os.environ.copy(),
        json.dumps(tools),
        None,
        None,
    )["result"]


def _process(dest, argv, env, data, cancel, event, *, expect_result=True):
    events = []
    result = []
    errors = []
    start = time.monotonic()
    proc = subprocess.Popen(
        argv,
        cwd=dest,
        env=env,
        stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )

    def read():
        for line in proc.stdout:
            if line.startswith("LOOMFIELD_EVENT "):
                try:
                    item = json.loads(line[16:])
                except ValueError:
                    continue
                events.append(item)
                if event:
                    event(item)
            elif line.startswith("LOOMFIELD_RESULT "):
                try:
                    result.append(json.loads(line[17:]))
                except ValueError:
                    pass
            else:
                errors.append(line.rstrip()[:1000])
                del errors[:-15]

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        try:
            if data is not None:
                proc.stdin.write(data)
                proc.stdin.close()
        except BrokenPipeError:
            pass
        while proc.poll() is None:
            if cancel and cancel.is_set():
                raise ValueError("Run cancelled")
            if time.monotonic() - start > 900:
                raise ValueError("Run exceeded 15 minutes")
            time.sleep(0.1)
        reader.join()
        if proc.returncode or (expect_result and not result):
            lines = [e for e in errors if e.strip() and not e.startswith("Node.js v")]
            if any("offline" in e.lower() for e in lines):
                raise ValueError(
                    "Dependencies unavailable offline. Connect to the internet and retry Run to populate the cache. "
                    + " ".join(lines[:3])
                )
            if lines:
                raise ValueError("\n".join(lines[-8:])[-2500:])
            raise ValueError("Native run produced no result")
        return {"result": result[-1] if result else None, "events": events}
    finally:
        if proc.poll() is None:
            stop_tree(proc)
            proc.wait()
        reader.join(timeout=1)
        proc.stdout.close()


def _launch(dest, backend):
    target = adapters()[backend].target
    lock_hash = digest(
        b"".join((dest / name).read_bytes() for name in target.dependencies)
    )[:16]
    return target.launch(dest, backend, lock_hash)


@contextmanager
def evaluation_worker(dest, backend):
    """Serve sequential, stateless cases from a single Python export."""
    launch = _launch(dest, backend)
    env = {**os.environ, **launch.environment}
    env.pop("LOOMFIELD_INSPECT", None)
    with subprocess.Popen(
        [*launch.command, "--worker"],
        cwd=dest,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    ) as proc:

        def request(value):
            # Cover both the input write and the read, including framework startup.
            expired = threading.Event()

            def timeout():
                expired.set()
                stop_tree(proc)

            timer = threading.Timer(900, timeout)
            timer.start()
            try:
                print(json.dumps(value), file=proc.stdin, flush=True)
                errors = []
                for line in proc.stdout:
                    if line.startswith("LOOMFIELD_RESULT "):
                        return json.loads(line[17:])
                    if line.startswith("LOOMFIELD_ERROR "):
                        raise ValueError(json.loads(line[16:]))
                    if not line.startswith("LOOMFIELD_EVENT "):
                        errors.append(line.rstrip()[:1000])
                        del errors[:-8]
                raise OSError(
                    "\n".join(errors)[-2500:] or "Worker exited without a result"
                )
            finally:
                timer.cancel()
                timer.join()
                if expired.is_set():
                    raise OSError("Run exceeded 15 minutes")

        try:
            yield request
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                if proc.poll() is None:
                    stop_tree(proc)
