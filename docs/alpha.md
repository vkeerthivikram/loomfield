# Loomfield 1.0 alpha

## Try the complete local workflow

1. Open **Expense review**. Run the sample once with internet access for dependency setup. No model key is needed. Look for USD 30.00 in Travel and two separate Meals totals.
2. Open **Map**. Drag a step within its path or focus it and use Alt + Up or Down. Restore the original order before running. Select a node to see its configuration and events. Use **Design** to edit nested steps and **Source** to compare the saved map with native code.
3. In **Lab**, enable step input and output recording and pause before Summarize. Run again. Inspect Read expenses in **Test**, then approve or cancel. A breakpoint stops the first visit to its step. Other parallel paths can proceed. Leave the Studio service running. The 15-minute process timeout includes time spent paused. This is a debugging aid, not an access control.
4. Open **Lab** and choose **Use current input and selected result**. Verify the pair before saving the JSON file. Compare the output with LangGraph. Inspect the source diff and create a migrated copy. A custom native override pins the project to its original framework. A failed compatibility check leaves the original alone.
5. Edit and save a project, then open **Earlier saves** in Lab. Selecting a revision creates an independent project. The snapshot covers project exports before Studio saves and accepted drafts. SDK writes bypass this history. It is local and has no automatic pruning.

## Models, notes and diagnostics

Choose a template under **Lab**. For an agent template, configure a runtime in **Connections**. Run checks verify available commands, selected runtime versions and local credentials. A successful check does not verify account permissions, model availability, downloads or connectivity. The first run fetches locked dependencies as needed. No provisioner installs Node.js, npm or Go for you.

For Ollama, start the local server, install a chat model, and enter its exact model ID under the OpenAI runtime. Enable Ollama in Lab. Studio overrides the runtime base URL with http://127.0.0.1:11434/v1 and passes a placeholder key to the child process. Choose a model supporting tool calls if needed. Other tools, assistants, and author requests keep their own connections. These switches reset when you open a project. Standalone exports use machine settings.

Project memory contains editable plain text. Append a document or previous result and click **Save notes**. When enabled, retrieval selects up to four paragraphs by overlapping words, up to 2,000 characters each. Steps receive an object with input and knowledge fields. This changes the input shape, so leave it off for tools expecting a specific schema like the expense CSV. Selected text can reach the configured provider. Notes are stored in the workspace under `.context` outside exports.

**Ask author** sends the project including the sample, question and selected run diagnostics to your chosen author. Omit sensitive data. Use **Describe a change** to review a proposal before applying it. Opt-in inspection can store sensitive intermediate values. Run records in `.runs` include final results and errors even when inspection is off. Prior exports in `.versions` can include earlier prompts, source and samples. Protect the workspace accordingly.

Run details include elapsed time and the project revision. Token totals are available for instrumented adapters when their SDK reports usage. Enter input and output prices per million tokens to estimate cost. This excludes charges such as hosting and tool calls.

## CLI and evaluations

Install the SDK in a Python 3.12 environment. Include the optional MCP dependency for MCP commands.

```sh
python -m pip install ".[mcp]"
loomfield new ledger --expenses
loomfield doctor ledger
loomfield preview ledger langgraph
loomfield migrate ledger langgraph ledger-graph
loomfield evaluate ledger examples/expenses.json --target langgraph
loomfield evaluate ledger examples/expenses.json --tools-only
```

For a quick check of CSV totals and formatting, select **Fast tool check** under Regression tests or pass `--tools-only`. This runs the same built-in tools in memory, without exporting or starting a framework. It accepts only sequential expense and formatting steps on built-in Python targets, without native edits, pending files, Ollama or target comparisons. Omit the flag to verify the actual export and its dependencies.

A dataset contains 1–100 JSON objects with an input and an expected value. With a target, expected is optional. Comparison uses exact JSON equality with sorted object keys. A mismatch or case failure yields a nonzero exit. Each case runs the workflow again. For multi-case evaluations using only built-in expense and formatting tools, each built-in Python target reuses one exported snapshot and process until the evaluation ends. The first case includes startup time. Agents, custom code, external tools, Ollama and other languages retain per-case processes. Costs and external effects can repeat. Review the exact operations before using repeated `--allow` arguments.

## Local integrations

- **API and webhooks** · Set `LOOMFIELD_WEBHOOK_TOKEN` to a private random ASCII token of at least 24 characters. Run `loomfield api ledger --port 8080`. POST up to 1 MB of JSON to /run or /webhook on 127.0.0.1 with a Bearer token. The response contains a result field. Requests execute serially. Keep this development endpoint local.
- **Intervals** · `loomfield schedule ledger --every 60 --count 3` runs immediately and waits 60 seconds after each completion. Count zero repeats until stopped. This foreground command creates no system job.
- **MCP server** · Configure a stdio client to launch `loomfield mcp /absolute/path/to/ledger`. Call run_project with a value object containing the workflow input. These integrations hold a reviewed revision. Restart after editing the project.
- **MCP client** · Set the same local webhook token and run `loomfield mcp-bridge --port 8081 run_project loomfield mcp /absolute/path/to/ledger`. Connect a POST tool to http://127.0.0.1:8081/run with credential reference `loomfield_webhook_token`. Use a JSON object of MCP arguments. Each request starts a fresh stdio process with a 90-second limit. Only launch trusted executables. The bridge forwards structured results or a list of content blocks.
- **Docker** · `loomfield docker ledger ledger-image` writes a build context for a built-in adapter. `loomfield isolated ledger` builds and runs the sample as a non-root user with a read-only filesystem, resource limits, no host mounts and networking disabled at runtime. Building requires network access. Project files, samples and native code can remain in Docker images and cache. Review the source and Docker context first. Changed dependency manifests are rejected. Studio Run and ordinary CLI runs still execute native workflows on the host.

## Plugins and release checks

Install `examples/plugin` with pip in the SDK environment, then restart Studio. **Lab** discovers the Example ledger template. `loomfield adapters --json` lists the example sequence adapter. Python entry points load trusted code. Inspect packages before installing them. Installed plugins are local to that environment. See [the adapter contract](adapters.md).

Build the frontend with npm, then run `python -m build` from the root so that the wheel is built from a fresh source distribution. Verify the wheel in a clean environment. The desktop workflow in `.github/workflows/desktop.yml` covers native installers, example runs and browser acceptance on three systems. Cross-built installers still require native execution and signing before a stable release.
