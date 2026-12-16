# Framework adapters

A project records the workflow and tool references in `project.json`. The selected adapter validates the workflow against its declared capabilities, creates native source, and supplies a language target. The studio, CLI, and SDK all use this path.

| Area | Location |
| --- | --- |
| Project validation, storage, export and reimport | `loomfield/spec.py`, `loomfield/project.py` |
| Adapter contract and built-in registry | `loomfield/adapters.py`, `loomfield/framework_catalog.py` |
| Language targets and process supervision | `loomfield/targets.py`, `loomfield/runner.py` |
| Standalone sources and dependency manifests | `loomfield/bundle/` |
| Model fixture and multi-language integration tests | `tests/test_models.py`, `tests/test_multilanguage.py` |

## Adding a framework

Register an installer entry point in the `loomfield.adapters` group. Its factory returns an adapter with a unique ID and a display label. The studio discovers it automatically. A complete example for a Python package looks like this.

```toml
[project.entry-points."loomfield.adapters"]
example_framework = "my_package.adapter:make_adapter"
```

```python
from pathlib import Path

from loomfield import Adapter

def make_adapter():
    folder = Path(__file__).parent
    return Adapter(
        name="example_framework",
        label="Example framework",
        sequence_source=(folder / "sequence.py").read_text(encoding="utf-8"),
        environment=folder / "native_environment",
    )
```

The standard Python adapter accepts a function `sequence(runtime, steps, value)` and calls `runtime.step` for each step. To bind a different agent library, subclass `Adapter` and provide your native agent wrapper through `files()` and your implementation through `render()`. See the built-in Agent SDK or TypeScript adapters for examples. Supply a dependency lock with a Python extra matching the adapter ID. Declare the actual types of step, tool, and provider your adapter supports.

## Adding a language

Subclass `Target` and supply its language label, native entry file, support files, dependency files, supported tools, and model providers. Implement `launch(destination, backend, lock_hash)`. It returns a `Launch` with the executable argument vector and per-process environment, and an optional setup command. Implement `instructions(backend)` to explain how to run the exported project outside the SDK. Set that target on an adapter that emits the language's native source.

The runner optionally executes setup, then starts the native command with `--input -` and any approved `--allow` arguments. Send a JSON input on stdin, emit one line starting with `LOOMFIELD_RESULT ` followed by JSON, and exit nonzero on failure. Trace lines use `LOOMFIELD_EVENT ` followed by a JSON object. Pass credentials as machine-local environment variables and place reproducible dependency files in the export.

Plugins are installed Python packages. Their factory and renderer run inside the SDK. Projects that use a plugin can carry its generated source and dependencies to another machine and run without the plugin installed. Reopening the source in the studio requires that adapter to regenerate it.

## Checks for a new adapter

Run a deterministic workflow, execute a native agent against the local tool-calling model fixture, and check an export in an environment that contains only its native dependencies. Include an import round trip and a capability-error test. Framework support is declared per target, so plugins can adopt the portable workflow contract incrementally.
