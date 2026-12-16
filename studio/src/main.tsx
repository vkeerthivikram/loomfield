import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  api,
  Connection,
  Json,
  names,
  parseValue,
  Run,
  show,
  Spec,
  Stored,
  Tool,
} from "./model";
import { Workflow, ConnectionEditor } from "./editors";
import { tree, Canvas, Lab, Trace, defaults } from "./lab";
import "./style.css";

type Draft = {
  question?: string;
  token?: string;
  project?: Spec;
  summary?: string;
  tools?: string[];
};
type ProjectRow = { id: string; name: string };
type Framework = {
  id: string;
  label: string;
  language: string;
  entry: string;
  features: string[];
  providers: string[];
};
function FrameworkOptions({ frameworks }: { frameworks: Framework[] }) {
  const languages = Array.from(
    new Set(frameworks.map(({ language }) => language)),
  );
  return languages.map((language) => (
    <optgroup key={language} label={language}>
      {frameworks
        .filter((target) => target.language === language)
        .map((target) => (
          <option key={target.id} value={target.id}>
            {target.label} · {target.language}
          </option>
        ))}
    </optgroup>
  ));
}
const DialogErrors = React.createContext("");
function Dialog({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="project-head">
        <h2>{title}</h2>
        <button onClick={close} aria-label="Close dialog">
          ×
        </button>
      </div>
      <DialogErrors.Consumer>
        {(msg) =>
          msg && (
            <p role="alert" className="error">
              {msg}
            </p>
          )
        }
      </DialogErrors.Consumer>
      {children}
    </dialog>
  );
}
function App() {
  const [list, setList] = useState<ProjectRow[]>([]),
    [frameworks, setFrameworks] = useState<Framework[]>([]),
    [saved, setSaved] = useState<Stored | null>(null),
    [doc, setDoc] = useState<Spec | null>(null);
  const [tab, setTab] = useState("Design"),
    [modal, setDialog] = useState(""),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false);
  const [change, setChange] = useState(""),
    [draft, setDraft] = useState<Draft | null>(null),
    [input, setInput] = useState(""),
    [source, setSource] = useState(""),
    [sourceFile, setSourceFile] = useState("native.py"),
    [run, setRun] = useState<Run | null>(null),
    [history, setHistory] = useState<Run[]>([]),
    [allow, setAllowed] = useState<string[]>([]);
  const [newName, setProjectName] = useState(""),
    [job, setJob] = useState(""),
    [exact, setExactPrompt] = useState(""),
    [template, setTemplate] = useState("blank"),
    [chosenFramework, setChosenFramework] = useState("");
  const [secretName, setSecretName] = useState("OPENAI_API_KEY"),
    [secretValue, setSecretValue] = useState(""),
    [connections, setConnections] = useState<Record<string, unknown>>({});
  const [toolName, setToolName] = useState(""),
    [toolUrl, setToolUrl] = useState(""),
    [method, setMethod] = useState("GET"),
    [toolSecret, setToolSecret] = useState(""),
    [toolDesc, setToolDescription] = useState("");
  const [options, changeOptions] = useState(defaults);
  const fileRef = useRef<HTMLInputElement>(null);
  function receive(p: Stored) {
    setSaved(p);
    setDoc(p.project);
    setInput(show(p.project.sample));
  }
  const activeFramework = frameworks.find(
    (target) => target.id === doc?.backend,
  );
  const dirty = JSON.stringify(doc) !== JSON.stringify(saved?.project);
  function context(p: Stored) {
    return { id: p.id, revision: p.revision };
  }
  async function refresh() {
    const data = await api<{ projects: ProjectRow[]; frameworks: Framework[] }>(
      "list",
    );
    setList(data.projects);
    setFrameworks(data.frameworks);
    return data.projects;
  }
  async function open(id: string) {
    const p = await api<Stored>("get", { id });
    receive(p);
    setDraft(null);
    setChange("");
    setRun(null);
    changeOptions(defaults);
    setTab("Design");
    setHistory([]);
    setMessage("");
    setError("");
  }
  useEffect(() => {
    refresh()
      .then(async (rows) => {
        if (rows.length) await open(rows[0].id);
      })
      .catch((e) => setError(e.message));
  }, []);
  async function perform(f: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await f();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    if (!saved || !doc) throw Error("Open a project first");
    if (!dirty) return saved;
    const p = await api<Stored>("save", { ...context(saved), project: doc });
    setSaved(p);
    setDoc(p.project);
    await refresh();
    return p;
  }
  function update(p: Partial<Spec>) {
    if (doc) setDoc({ ...doc, ...p });
    if (p.steps) {
      const ids = new Set(tree(p.steps).map((s) => s.id));
      changeOptions((old) => ({
        ...old,
        breakpoints: old.breakpoints.filter((id) => ids.has(id)),
      }));
    }
    setDraft(null);
  }
  async function selectProject(id: string) {
    await save();
    await open(id);
  }
  async function chooseTab(name: string) {
    const p = await save();
    setTab(name);
    if (name === "Source") {
      const response = await api<{ source: string; entry: string }>(
        "source",
        context(p),
      );
      setSourceFile(response.entry);
      setSource(response.source);
    }
    if (name === "Test") setHistory(await api<Run[]>("history", { id: p.id }));
  }
  async function build(p: Stored, request: string, prompt?: string) {
    const reply = await api<Draft>("draft", {
      ...context(p),
      request,
      system_prompt: prompt,
    });
    setDraft(reply);
    if (reply.question) {
      setMessage(reply.question);
      return;
    }
    setDialog("draft");
  }
  async function create() {
    const p = await api<Stored>("create", {
      name: newName.trim() || "New project",
      instructions: exact,
      example: template === "expenses",
      ...(chosenFramework ? { backend: chosenFramework } : {}),
    });
    await refresh();
    await open(p.id);
    setDialog("");
    setChange(job);
    if (job.trim()) await build(p, job, exact || undefined);
  }
  async function exportProject() {
    const p = await save();
    const data = await api<{ archive: string }>("export", context(p));
    const file = Uint8Array.from(atob(data.archive), (c) => c.charCodeAt(0));
    const url = URL.createObjectURL(
      new Blob([file], { type: "application/zip" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = p.project.name + ".zip";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    setMessage("Exported " + p.project.name + ".");
  }
  async function importFile(file: File) {
    if (file.size > 24e6) throw Error("Choose an export smaller than 24 MB.");
    await save();
    const data = await new Promise<string>((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result).split(",")[1]);
      r.onerror = reject;
      r.readAsDataURL(file);
    });
    const p = await api<Stored>("import", { archive: data });
    await refresh();
    await open(p.id);
  }
  async function start(p: Stored, permitted: string[]) {
    const response = await api<{ run: string }>("run", {
      ...context(p),
      allow: permitted,
      options,
      value: parseValue(input),
    });
    setRun({
      id: response.run,
      status: "running",
      started: Date.now() / 1000,
      events: [],
    });
    setTab("Test");
    setDialog("");
  }
  async function launch() {
    const p = await save();
    const check = await api<{ errors: string[] }>("readiness", {
      ...context(p),
      ollama: options.ollama,
    });
    if (check.errors.length) throw Error(check.errors.join(" "));
    const effects = await api<string[]>("effects", context(p));
    setAllowed(effects);
    if (effects.length) {
      setDialog("permission");
      return;
    }
    await start(p, []);
  }
  useEffect(() => {
    if (!saved || !run || run.status !== "running") return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const r = await api<Run>("status", { id: saved.id, run: run.id });
        if (!alive) return;
        setRun(r);
        if (r.status === "running") timer = setTimeout(poll, 550);
        else setHistory(await api<Run[]>("history", { id: saved.id }));
      } catch (e) {
        if (alive) {
          setError((e as Error).message);
          timer = setTimeout(poll, 1800);
        }
      }
    };
    timer = setTimeout(poll, 350);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [run?.id, run?.status, saved?.id]);
  async function connect() {
    setConnections(await api("connections"));
    setDialog("connections");
  }
  const close = () => {
    if (!busy) {
      setDialog("");
      setError("");
      setSecretValue("");
    }
  };
  return (
    <DialogErrors.Provider value={error}>
      <header>
        <div className="wordmark">Loomfield</div>
        <button onClick={() => perform(connect)} disabled={busy}>
          Connections
        </button>
      </header>
      <div className="shell">
        <aside>
          <h2>Projects</h2>
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              setProjectName("");
              setJob("");
              setExactPrompt("");
              setTemplate("blank");
              setChosenFramework("");
              setDialog("new");
            }}
          >
            New project
          </button>
          <nav className="project-nav" aria-label="Projects">
            {list.map((p) => (
              <button
                key={p.id}
                disabled={busy}
                className={p.id === saved?.id ? "selected" : ""}
                onClick={() => perform(() => selectProject(p.id))}
              >
                <span aria-hidden="true">▱</span>
                {p.name}
              </button>
            ))}
          </nav>
          <button
            className="quiet import"
            onClick={() => fileRef.current?.click()}
          >
            Import project
          </button>
          <input
            type="file"
            accept=".zip"
            hidden
            ref={fileRef}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) perform(() => importFile(f));
              e.target.value = "";
            }}
          />
        </aside>
        <main>
          {error && (
            <div role="alert" className="error">
              {error}
            </div>
          )}
          {message && (
            <div role="status" className="notice">
              {message}
            </div>
          )}
          {doc && saved ? (
            <>
              <div className="project-head">
                <div>
                  <h1>{doc.name}</h1>
                  <select
                    className="backend"
                    aria-label="Framework"
                    value={doc.backend}
                    disabled={!!saved.custom_backend || busy}
                    onChange={(e) =>
                      update({
                        backend: e.target.value,
                        automatic_backend: false,
                      })
                    }
                  >
                    <FrameworkOptions frameworks={frameworks} />
                  </select>
                </div>
                <div className="actions">
                  {dirty && (
                    <button
                      onClick={() =>
                        perform(async () => {
                          await save();
                          setMessage("Project saved.");
                        })
                      }
                      disabled={busy}
                    >
                      Save changes
                    </button>
                  )}
                  <button
                    onClick={() => perform(exportProject)}
                    disabled={busy}
                  >
                    ↑ Export
                  </button>
                  {run?.paused?.length && tab !== "Test" ? (
                    <button className="primary" onClick={() => setTab("Test")}>
                      Review paused run
                    </button>
                  ) : null}
                  <button
                    className="primary"
                    onClick={() => perform(launch)}
                    disabled={busy || run?.status === "running"}
                  >
                    ▷ Run
                  </button>
                </div>
              </div>
              <nav className="tabs" aria-label="Editor">
                {["Design", "Map", "Test", "Source", "Lab"].map((n) => (
                  <button
                    key={n}
                    aria-current={tab === n}
                    disabled={busy}
                    onClick={() => perform(() => chooseTab(n))}
                  >
                    {n}
                  </button>
                ))}
              </nav>
              {busy && (
                <div className="status" role="status">
                  Working…
                </div>
              )}
              {tab === "Map" && (
                <Canvas
                  steps={doc.steps}
                  run={run}
                  onChange={
                    saved.custom_backend
                      ? undefined
                      : (steps) => update({ steps })
                  }
                />
              )}
              {tab === "Lab" && (
                <Lab
                  key={saved.revision}
                  p={saved}
                  targets={frameworks}
                  input={input}
                  run={run}
                  options={options}
                  change={changeOptions}
                  busy={busy}
                  perform={perform}
                  open={async (id) => {
                    await refresh();
                    await open(id);
                  }}
                />
              )}
              {tab === "Design" && (
                <>
                  <div className="columns">
                    <section className="panel">
                      <h2>
                        <label
                          htmlFor="instructions"
                          style={{ font: "inherit" }}
                        >
                          Instructions
                        </label>
                      </h2>
                      <textarea
                        id="instructions"
                        className="instr"
                        value={doc.instructions}
                        onChange={(e) =>
                          update({ instructions: e.target.value })
                        }
                        placeholder="What should your agents accomplish?"
                      />
                      <h3>
                        Tools <i className="muted">(optional)</i>
                      </h3>
                      {Object.entries(doc.tools).map(([n, t]) => (
                        <div className="toolrow" key={n}>
                          {n}
                          <small>{t.description}</small>
                        </div>
                      ))}
                      <button
                        className="quiet"
                        onClick={() => {
                          setToolName("");
                          setToolUrl("");
                          setToolDescription("");
                          setToolSecret("");
                          setDialog("tool");
                        }}
                      >
                        ＋ Connect an API tool
                      </button>
                    </section>
                    <section className="panel">
                      <h2>Workflow</h2>
                      <p className="muted">
                        Drag to reorder or select a step to edit. Open Lab for
                        templates, breakpoints and comparisons.
                      </p>
                      {saved.custom.length > 0 ? (
                        <div className="notice">
                          Custom native code · {saved.custom.join(", ")}. Open
                          Source to inspect the workflow.
                        </div>
                      ) : (
                        <Workflow
                          steps={doc.steps}
                          supportedSteps={activeFramework?.features}
                          tools={doc.tools}
                          onChange={(steps) => update({ steps })}
                        />
                      )}
                    </section>
                  </div>
                  <section className="panel change">
                    <label htmlFor="change">Describe a change</label>
                    <div className="row">
                      <input
                        className="grow"
                        id="change"
                        placeholder="Add an agent, create a tool, or revise a step…"
                        value={change}
                        onChange={(e) => setChange(e.target.value)}
                      />
                      <button
                        className="primary"
                        disabled={!change.trim() || busy}
                        onClick={() =>
                          perform(async () => build(await save(), change))
                        }
                      >
                        Preview
                      </button>
                    </div>
                  </section>
                </>
              )}
              {tab === "Test" && (
                <div className="columns">
                  <section className="panel stack">
                    <h2>Test input</h2>
                    <label>
                      Sample input
                      <textarea
                        className="testinput"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                      />
                    </label>
                    <label>
                      Use a local CSV or JSON file
                      <input
                        type="file"
                        accept=".csv,.json,.txt"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f)
                            perform(async () => {
                              const text = await f.text();
                              setInput(
                                f.name.endsWith(".csv")
                                  ? JSON.stringify({ csv: text }, null, 2)
                                  : text,
                              );
                            });
                        }}
                      />
                    </label>
                    <div>
                      <button
                        disabled={busy}
                        onClick={() =>
                          perform(async () => {
                            const p = await api<Stored>("save", {
                              ...context(saved),
                              project: { ...doc, sample: parseValue(input) },
                            });
                            receive(p);
                            setMessage("Sample saved.");
                          })
                        }
                      >
                        Save as project sample
                      </button>
                    </div>
                    <h3>Run history</h3>
                    {history.length ? (
                      <ul className="history">
                        {history.map((r) => (
                          <li key={r.id}>
                            <button
                              className="quiet"
                              onClick={() =>
                                perform(async () =>
                                  setRun(
                                    await api<Run>("status", {
                                      id: saved.id,
                                      run: r.id,
                                    }),
                                  ),
                                )
                              }
                            >
                              {new Date(r.started * 1000).toLocaleString()} ·{" "}
                              {r.status}
                            </button>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <small>Completed runs appear here.</small>
                    )}
                  </section>
                  <section className="panel">
                    <h2>Result</h2>
                    {run ? (
                      <>
                        <p className="chip">{run.status}</p>
                        {run.status === "running" && (
                          <button
                            onClick={() =>
                              perform(() =>
                                api("cancel", { id: saved.id, run: run.id }),
                              )
                            }
                          >
                            Cancel run
                          </button>
                        )}
                        {run.error && <p className="error">{run.error}</p>}
                        {run.status === "done" && <pre>{show(run.result)}</pre>}
                        <Trace
                          steps={doc.steps}
                          run={run}
                          resume={(step) =>
                            perform(async () => {
                              await api("resume", {
                                id: saved.id,
                                run: run.id,
                                step,
                              });
                              setRun(
                                await api<Run>("status", {
                                  id: saved.id,
                                  run: run.id,
                                }),
                              );
                            })
                          }
                        />
                        {!!run.events?.length && (
                          <details>
                            <summary>Run trace ({run.events.length})</summary>
                            <pre>
                              {run.events
                                .map(
                                  (e) => (e.step || e.name) + " · " + e.event,
                                )
                                .join("\n")}
                            </pre>
                          </details>
                        )}
                      </>
                    ) : (
                      <p className="muted">
                        Run the project to see its result and tool calls.
                      </p>
                    )}
                  </section>
                </div>
              )}
              {tab === "Source" && (
                <section className="panel">
                  <h2>{activeFramework?.label ?? doc.backend} source</h2>
                  <p className="muted">
                    Export to edit the native source. Import the ZIP to continue
                    in the studio.
                  </p>
                  {saved.custom.length > 0 && (
                    <label>
                      Source file
                      <select
                        value={sourceFile}
                        onChange={(e) => {
                          const file = e.target.value;
                          perform(async () => {
                            const data = await api<{ source: string }>(
                              "source",
                              { ...context(saved), file },
                            );
                            setSourceFile(file);
                            setSource(data.source);
                          });
                        }}
                      >
                        {Array.from(
                          new Set([
                            activeFramework?.entry ?? "native.py",
                            ...saved.custom,
                          ]),
                        ).map((f) => (
                          <option key={f}>{f}</option>
                        ))}
                      </select>
                    </label>
                  )}
                  <div className="columns">
                    <pre>{source}</pre>
                    <Canvas steps={doc.steps} run={run} />
                  </div>
                  <details>
                    <summary>Project definition</summary>
                    <pre>{JSON.stringify(doc, null, 2)}</pre>
                  </details>
                </section>
              )}
            </>
          ) : (
            <p className="muted">Opening your workspace…</p>
          )}
        </main>
      </div>
      {modal === "new" && (
        <Dialog title="New project" close={close}>
          <form
            className="fields"
            onSubmit={(e) => {
              e.preventDefault();
              perform(create);
            }}
          >
            <label>
              Project name
              <input
                required
                autoFocus
                value={newName}
                onChange={(e) => setProjectName(e.target.value)}
              />
            </label>
            <label>
              Framework
              <select
                value={chosenFramework}
                onChange={(event) => setChosenFramework(event.target.value)}
              >
                <option value="">Choose automatically</option>
                <FrameworkOptions frameworks={frameworks} />
              </select>
            </label>
            <label>
              Start with
              <select
                value={template}
                onChange={(e) => setTemplate(e.target.value)}
              >
                <option value="blank">A new agent</option>
                <option value="expenses">Expense review example</option>
              </select>
            </label>
            <label>
              Describe the job
              <textarea
                value={job}
                onChange={(e) => setJob(e.target.value)}
                placeholder="What would you like to build?"
              />
            </label>
            <details>
              <summary>Supply an exact system prompt</summary>
              <textarea
                aria-label="Exact system prompt"
                value={exact}
                onChange={(e) => setExactPrompt(e.target.value)}
              />
            </details>
            <button disabled={busy} className="primary">
              Create project
            </button>
          </form>
        </Dialog>
      )}
      {modal === "draft" && draft && (
        <Dialog title="Review proposed changes" close={close}>
          <p>{draft.summary}</p>
          {draft.project && (
            <small>
              Framework ·{" "}
              {frameworks.find((target) => target.id === draft.project?.backend)
                ?.label ?? draft.project.backend}
              {draft.project.automatic_backend
                ? {
                    langgraph:
                      " · the workflow has a decision, loop, or parallel path.",
                    crewai: " · the workflow coordinates multiple agents.",
                    langchain:
                      " · the workflow uses a single agent or a sequence of tools.",
                  }[draft.project.backend] || ""
                : ""}
            </small>
          )}
          <p>
            Workflow ·{" "}
            {draft.project?.steps.map((s) => s.label || s.id).join(" → ")}
          </p>
          <details>
            <summary>Compare current and proposed configuration</summary>
            <pre>{JSON.stringify(doc, null, 2)}</pre>
            <pre>{JSON.stringify(draft.project, null, 2)}</pre>
          </details>
          <div className="row end">
            <button onClick={close}>Keep editing</button>
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                perform(async () => {
                  receive(
                    await api<Stored>("accept", {
                      ...context(saved!),
                      token: draft.token,
                    }),
                  );
                  setDraft(null);
                  setChange("");
                  setDialog("");
                  await refresh();
                })
              }
            >
              Apply changes
            </button>
          </div>
        </Dialog>
      )}
      {modal === "permission" && (
        <Dialog title="Review this run" close={close}>
          <p>
            This run can perform the following operations on your machine or
            connected services.
          </p>
          <ul>
            {allow.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
          <div className="row end">
            <button onClick={close}>Cancel</button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => perform(async () => start(await save(), allow))}
            >
              Allow this run
            </button>
          </div>
        </Dialog>
      )}
      {modal === "tool" && doc && (
        <Dialog title="Connect an API tool" close={close}>
          <form
            className="fields"
            onSubmit={(e) => {
              e.preventDefault();
              if (doc.tools[toolName]) {
                setError("Choose an unused tool name.");
                return;
              }
              const t: Tool = {
                kind: "http",
                url: toolUrl,
                method,
                description: toolDesc,
              };
              if (toolSecret) t.secret = toolSecret;
              update({ tools: { ...doc.tools, [toolName]: t } });
              setDialog("");
            }}
          >
            <label>
              Tool ID
              <input
                required
                pattern="[a-z][a-z0-9_]{0,63}"
                value={toolName}
                onChange={(e) => setToolName(e.target.value)}
              />
            </label>
            <label>
              Description
              <input
                required
                value={toolDesc}
                onChange={(e) => setToolDescription(e.target.value)}
              />
            </label>
            <label>
              Operation URL
              <input
                required
                type="url"
                placeholder="https://…"
                value={toolUrl}
                onChange={(e) => setToolUrl(e.target.value)}
              />
            </label>
            <label>
              Method
              <select
                value={method}
                onChange={(e) => setMethod(e.target.value)}
              >
                {["GET", "POST", "PUT", "PATCH", "DELETE"].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <label>
              Bearer credential name (optional)
              <input
                value={toolSecret}
                onChange={(e) => setToolSecret(e.target.value.toLowerCase())}
              />
            </label>
            <button className="primary">Add tool</button>
          </form>
        </Dialog>
      )}
      {modal === "connections" && doc && (
        <Dialog title="Connections" close={close}>
          <h3>Project author</h3>
          <ConnectionEditor
            author
            value={doc.author}
            onChange={(author: Connection) => update({ author })}
          />
          <h3>Runtime model</h3>
          <ConnectionEditor
            value={doc.model}
            runtimeProviders={activeFramework?.providers}
            onChange={(model) => update({ model })}
          />
          <details>
            <summary>Local credentials</summary>
            <div className="fields">
              <p className="muted">
                OpenAI {connections.openai ? "connected" : "unconfigured"} ·
                Anthropic {connections.anthropic ? "connected" : "unconfigured"}
                . AWS uses your local profile. Coding assistants use their
                official CLI.
              </p>
              <label>
                Credential name
                <input
                  value={secretName}
                  onChange={(e) => setSecretName(e.target.value)}
                />
              </label>
              <label>
                Secret
                <input
                  type="password"
                  autoComplete="off"
                  value={secretValue}
                  onChange={(e) => setSecretValue(e.target.value)}
                />
              </label>
              <button
                disabled={!secretValue || busy}
                onClick={() =>
                  perform(async () => {
                    await api("credential", {
                      name: secretName,
                      value: secretValue,
                    });
                    setSecretValue("");
                    setConnections(await api("connections"));
                    setMessage("Saved to your local keychain.");
                  })
                }
              >
                Store in keychain
              </button>
            </div>
          </details>
          <div className="row end">
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                perform(async () => {
                  const project = await save();
                  await api("defaults", context(project));
                  setDialog("");
                  setMessage("Connections saved for this and future projects.");
                })
              }
            >
              Save connections
            </button>
            <button
              disabled={busy}
              onClick={() =>
                perform(async () => {
                  await save();
                  await api("quit");
                  setDialog("");
                  setMessage("Studio closed. You can close this tab.");
                })
              }
            >
              Quit studio
            </button>
          </div>
        </Dialog>
      )}
    </DialogErrors.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
