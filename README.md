# Loomfield Studio

**1.0 alpha** · [Studio walkthrough, evaluation examples, MCP and deployment commands](docs/alpha.md)

Loomfield is a local meta-framework for building and exporting agents. The desktop studio and Python SDK edit the same project folder. Choose a framework and implementation language when you start a project, or change the target of a compatible project later.

## Open the studio

Open the desktop distribution for your machine. The Linux package adds **Loomfield Studio** to the applications menu. The Windows setup adds a Start menu shortcut. On macOS, unzip the app for your processor, move it to Applications, and open it. These development distributions are unsigned. First launch or the first run of a framework needs internet access to provision the Python environment and pinned dependencies. Node.js 22.18+ with npm or Go 1.26.10+ is required when running that language’s target locally.

For a developer installation, use Python 3.12. From this source directory run:

```sh
python -m pip install .
loomfield studio
```

The desktop launcher and CLI open a private loopback URL in your browser. Its access token belongs to that local session. The default workspace is **Documents/Loomfield**. Use `loomfield studio --workspace /path/to/projects` to open a different one. **Connections → Quit studio** closes the local service.

## Try a project

1. Open **Expense review** and click **Run**. The included sample needs no model account. It totals expenses in their original currencies. The expected result includes USD 30.00 for Travel, USD 15.00 for Meals, and INR 250.00 for Meals.
2. Open **Test**, select a CSV with `category,amount,currency` columns, and run again. Inspect the trace to see the steps and tool calls.
3. To build your own, open **Connections** and choose the project author and runtime model. Click **New project**, describe the job, and optionally supply an exact system prompt. Review the proposed tools and steps before applying the draft. **Describe a change** revises an existing project.
4. Click a step to edit its instructions, move it, or change its tools. **Add step** supports agents, delegated coding assistants, tools, conditions, bounded loops, and parallel paths. Parallel results preserve path order. A loop reports an error if its condition is still true at its limit.
5. **Export** downloads a native project ZIP. Unzip it and follow its README to run it elsewhere. Zip the contents at the archive root or inside one enclosing folder and use **Import project** to reopen an edited export. You can also point the SDK directly at the unzipped folder.

## Frameworks and languages

| Target language | Built-in frameworks | Models for agent steps |
| --- | --- | --- |
| Python | LangChain, LangGraph, CrewAI | OpenAI-compatible endpoints, Anthropic, AWS Bedrock |
| Python | OpenAI Agents SDK, Google ADK, Pydantic AI, Agno, Microsoft AutoGen, LlamaIndex | OpenAI-compatible endpoints |
| TypeScript / JavaScript | LangChain, LangGraph, OpenAI Agents SDK, Vercel AI SDK | OpenAI-compatible endpoints |
| Go | Google ADK | OpenAI-compatible endpoints |

Run `loomfield adapters --json` for IDs, supported steps, tool kinds, and model providers. For example, `loomfield new my-project --backend langgraph_ts` selects the TypeScript target. The studio shows framework choices grouped by language.

Each target supports agents, direct tools, decisions, bounded loops, and parallel paths. Python targets also support delegated coding-assistant steps. Python code tools run on Python targets, and JavaScript code tools run on TypeScript targets. HTTP tools travel across all three languages. The Go target supports HTTP and built-in expense tools. A framework can provide additional capabilities through its native source.

## Connections

| Use | Configuration |
|---|---|
| OpenAI-compatible model and author | Set `OPENAI_API_KEY` in the OS keychain through Connections or in the launcher environment. `OPENAI_BASE_URL` can point to a compatible endpoint. Choose the actual model ID. |
| Anthropic model and author | Use `ANTHROPIC_API_KEY` and a supported model ID. |
| Amazon Bedrock | Choose the AWS profile, region, and model or inference-profile ID. The profile must have access to the selected model and operation. |
| Codex, GitHub Copilot, Claude Code | Install the corresponding official CLI. Codex and Copilot use their supported local sign-in. Claude Code uses an Anthropic API key or configured Bedrock access. Select an assistant for authoring or a delegated workflow step. |
| HTTP and file tools | Use named bearer credentials for API tools. A file tool resolves its binding from `LOOMFIELD_FILE_<NAME>` on the executing machine. Store an absolute path there. A write run lists the actual destination for review. |

Connections saves model choices for the active project and as defaults for new projects. Each machine supplies its own credentials. Source, prompts, and samples are part of an export. Use credential references for sensitive values.

## Use the SDK

```python
from pathlib import Path
from loomfield import Project

# Reopen the same project the executive created in the studio.
workspace = Path.home() / "Documents" / "Loomfield"
project = Project.open(workspace / "expense_review")
project.register_tool(
    "convert_currency",
    "def run(value):\n    return round(value['amount'] * value['rate'], 2)\n",
    description="Convert an amount at a supplied exchange rate.",
    fixture=[{"input": {"amount": 10, "rate": 1.25}, "expected": 12.5}],
)
project.save()
```

Reopen the project from the studio sidebar. The tool now appears in Design. Add it to an agent or choose it as a workflow step. Tool code has a single `run(value)` entry point with JSON input and output.

```python
from loomfield import Project

p = Project.create("order-review", name="Order review",
                   instructions="Look up an order and summarize its status.")
p.register_api("order_lookup", "https://store.example/orders/{order_id}",
               description="Find an order by order_id.", credential="store_token")
p.data["steps"][0]["tools"] = ["order_lookup"]
p.data["backend"] = "crewai"
p.save()
p.export("order-review-native")
```

Replace the example URL with a real operation. URL placeholders consume matching input fields. GET sends remaining fields as query parameters. Other methods send a JSON body. Use `p.propose(request, system_prompt=...)` to draft with an authoring connection and `p.apply(proposal)` after review. A proposal can return a clarification question if the requested service details are missing.

## Native exports and code edits

Exports contain the project definition, native code, tools, fixtures, locked language dependencies, and sample input. The builder runs the same export it gives you. Copy the folder to another compatible machine, configure its connections, then run the command for its backend, for example:

```sh
uv run --locked --extra langgraph python run.py --input sample.json
```

TypeScript exports use `npm ci --omit=dev --ignore-scripts` followed by `node run.ts`. Go exports use `go run -mod=readonly .`. The exported README gives the command for the selected target.

The program emits its JSON result on the `LOOMFIELD_RESULT` line and structured step events on stderr. Full SDK/desktop installs are optional for native execution. For commands and write operations, supply the exact `--allow` string shown by the runtime. The studio shows equivalent permissions before running.

Edits to the generated project data in `native.py`, `native.ts`, or `native.go` reopen as editable project fields. Unrecognized native changes become a backend-specific custom workflow. Edited support modules, custom source files, and locked environment changes travel with it. Put additional modules in `src/` or `tools/` and fixtures in `fixtures/`. Switch backends through a portable project. The studio reports when a custom workflow requires its original backend.

Generated JavaScript tools define `function run(value)` and run in QuickJS with bounded time and memory. The sandbox receives JSON and exposes no Node APIs. Use `Project.register_tool(..., language="javascript")` to add a handwritten JavaScript tool. Generated Python tools run in the bundled Monty sandbox with bounded time and memory, JSON inputs, and no host functions or filesystem mounts. A tool that requires full CPython can explicitly select `"engine": "cpython"`. That mode requires working Linux user namespaces with Bubblewrap or a running Docker/Podman engine with the `python:3.12-alpine` image. API and file access use dedicated tool types. Host-command tools use a fixed argument list, receive JSON on stdin, and require approval for the run. A command executes with the current user's privileges. Inspect custom native exports before running them.

## Extend and verify

Register a Python entry point in the `loomfield.adapters` group. It returns an `Adapter` with a unique ID, supported step kinds, a language `Target`, and a directory with locked dependencies. See the [adapter guide](docs/adapters.md) for the runtime protocol and examples.

The React/TypeScript frontend lives in `studio/`. Run `npm ci` and `npm run build` there to refresh the assets bundled with the SDK. From the repository root, run `ruff check loomfield tests packaging`, `ruff format --check loomfield tests packaging`, `python packaging/typecheck_node.py`, and `python -m pytest` after installing the project, pytest, and Ruff. The full test suite requires Python 3.12, Node.js with npm, and Go. Native model tests use a local OpenAI-compatible fixture server and exercise real framework tool calls. Provider credentials are unnecessary for the test suite.

The desktop workflow builds and smoke-tests native launchers on Linux, macOS, and Windows. `packaging/portable.py` also creates a Windows setup and drag-to-install macOS apps from an SDK wheel and official platform-specific uv binaries. Distribution signing requires the publisher's signing credentials.
