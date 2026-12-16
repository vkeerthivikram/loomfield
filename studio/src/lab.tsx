import { CheckItem, Field } from "./editors";
import { useEffect, useState } from "react";
import { api, Run, Step, Stored, show, parseValue } from "./model";

export type Options = {
  inspect: boolean;
  knowledge: boolean;
  ollama: boolean;
  breakpoints: string[];
};
export const defaults: Options = {
  inspect: false,
  knowledge: false,
  ollama: false,
  breakpoints: [],
};
type Report = {
  tools_only?: boolean;
  errors: string[];
  versions: Record<string, string>;
  diff?: string;
  error?: string;
};
type Props = {
  p: Stored;
  targets: { id: string; label: string; language: string }[];
  input: string;
  run: Run | null;
  busy: boolean;
  options: Options;
  change: (o: Options) => void;
  perform: (fn: () => Promise<void>) => void;
  open: (id: string) => Promise<void>;
};
export function tree(steps: Step[]): Step[] {
  return steps.flatMap((s) => [
    s,
    ...tree([
      ...(s.body || []),
      ...(s.yes || []),
      ...(s.no || []),
      ...(s.paths || []).flat(),
    ]),
  ]);
}

export function Lab({
  p,
  targets,
  input,
  run,
  busy,
  options,
  change,
  perform,
  open,
}: Props) {
  const { id, revision, project } = p,
    ctx = { id, revision };
  const [report, setReport] = useState<Report>(),
    [target, setTarget] = useState(""),
    [notes, setNotes] = useState(""),
    [saved, setSaved] = useState(""),
    [versions, setVersions] = useState<{ revision: string; time: number }[]>(
      [],
    ),
    [templates, setTemplates] = useState<Record<string, string>>({});
  const [cases, setCases] = useState(
      JSON.stringify([{ input: parseValue(input) }], null, 2),
    ),
    [rows, setRows] = useState<
      { case: string; passed: boolean; seconds: number }[]
    >([]);
  const [question, ask] = useState(""),
    [reply, answer] = useState("");
  const [failure, setFailure] = useState("");
  const [toolsOnly, setToolsOnly] = useState(false);
  const canCheckTools = !target && !options.ollama && report?.tools_only;
  const checkTools = canCheckTools && toolsOnly;
  useEffect(() => {
    let live = true;
    Promise.all([
      api<Report>("readiness", { ...ctx, ollama: options.ollama }),
      api<string>("context", ctx),
      api<typeof versions>("versions", ctx),
      api<typeof templates>("templates"),
    ])
      .then(([a, b, c, d]) => {
        if (live) {
          setReport(a);
          setSaved(b);
          setNotes(b);
          setVersions(c);
          setTemplates(d);
        }
      })
      .catch((e) => live && setFailure(e.message));
    return () => {
      live = false;
    };
  }, [id, revision]);
  const fork = (op: string, data: object) =>
    perform(async () => {
      const next = await api<Stored>(op, { ...ctx, ...data });
      await open(next.id);
    });
  return (
    <div className="lab">
      <section className="panel">
        <h2>Start with a template</h2>
        <p>
          Pick a project, review its sample in Test, then run it. Expense review
          works without a model account.
        </p>
        <div className="pills">
          {Object.entries(templates).map(([key, name]) => (
            <button
              key={key}
              disabled={busy}
              onClick={() => fork("template", { key })}
            >
              {name}
            </button>
          ))}
        </div>
      </section>
      <div className="columns">
        <section className="panel stack">
          <h2>Run settings</h2>
          <small>
            Applies to Studio runs in this project until you switch projects.
            Checks cover local configuration only. Provider access is verified on run.
          </small>
          {failure && <p className="error">{failure}</p>}
          {(["ollama", "inspect", "knowledge"] as const).map((k) => (
            <label className="tick" key={k}>
              <input
                type="checkbox"
                checked={options[k]}
                onChange={(e) => {
                  const o = { ...options, [k]: e.target.checked };
                  change(o);
                  if (k === "ollama") {
                    setTarget("");
                    setToolsOnly(false);
                    setRows([]);
                    perform(async () =>
                      setReport(
                        await api("readiness", { ...ctx, ollama: o.ollama }),
                      ),
                    );
                  }
                }}
              />
              {
                {
                  ollama:
                    "Use Ollama on localhost:11434 (set an OpenAI-compatible model ID)",
                  inspect: "Save step inputs and outputs in local run history",
                  knowledge:
                    "Include relevant notes in the input sent to the workflow",
                }[k]
              }
            </label>
          ))}
          <h3>Pause before these steps</h3>
          <small>
            Review and resume once per selected step during a run. Cancel to
            decline. The run timeout still applies.
          </small>
          {tree(project.steps).map((s) => (
            <CheckItem key={s.id} className="tick" item={s.id} selected={options.breakpoints}
              set={(breakpoints) => change({ ...options, breakpoints })}>
              {s.label} · {s.id}
            </CheckItem>
          ))}
          <h3>Project memory</h3>
          <small>
            Local notes stay outside exports. Separate passages with blank
            lines. Enabling knowledge wraps input as {"{input, knowledge}"}.
          </small>
          <textarea
            aria-label="Project memory"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          <input
            aria-label="Append text document"
            type="file"
            accept=".md,.txt"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) {
                const text = await file.text();
                setNotes((n) => [n, text].filter(Boolean).join("\n\n"));
              }
            }}
          />
          <div className="pills">
            <button
              disabled={busy || saved === notes}
              onClick={() =>
                perform(async () =>
                  setSaved(await api("context", { ...ctx, notes })),
                )
              }
            >
              Save notes
            </button>
            {run?.status === "done" && (
              <button
                onClick={() => setNotes(notes + "\n\n" + show(run.result))}
              >
                Append last result
              </button>
            )}
          </div>
          <h3>Earlier saves</h3>
          <small>
            Open a saved revision as a new project. The original stays intact.
          </small>
          {versions.map((v) => (
            <button
              key={v.revision}
              disabled={busy}
              onClick={() => fork("restore", { version: v.revision })}
            >
              {new Date(v.time * 1000).toLocaleString()} ·{" "}
              {v.revision.slice(0, 7)}
            </button>
          ))}
        </section>
        <section className="panel stack">
          <h2>Compatibility</h2>
          <label>
            Compare with
            <select
              disabled={busy}
              value={target}
              onChange={(e) => {
                const t = e.target.value;
                setTarget(t);
                setToolsOnly(false);
                setReport(undefined);
                setRows([]);
                perform(async () =>
                  setReport(
                    await api(t ? "preview" : "readiness", {
                      ...ctx,
                      target: t,
                      ollama: options.ollama,
                    }),
                  ),
                );
              }}
            >
              <option value="">Current framework · {project.backend}</option>
              {targets
                .filter((t) => t.id !== project.backend)
                .map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label} · {t.language}
                  </option>
                ))}
            </select>
          </label>
          {report &&
            (report.error ? (
              <p className="error">{report.error}</p>
            ) : (
              <>
                <small>
                  Workflow compatible ·{" "}
                  {Object.values(report.versions).join(" · ")}
                </small>
                {report.errors.map((x) => (
                  <p className="error" key={x}>
                    {x}
                  </p>
                ))}
                {target && (
                  <>
                    <details>
                      <summary>Generated source differences</summary>
                      <pre>{report.diff}</pre>
                    </details>
                    <button
                      disabled={busy}
                      onClick={() => fork("migrate", { target })}
                    >
                      Create migrated copy
                    </button>
                  </>
                )}
              </>
            ))}
          <h3>Ask about this project</h3>
          <small>
            Sends the project, including its sample, to the configured author.
            If a run is selected, its step names, usage and error text are
            included. Ollama run settings do not change the author.
          </small>
          <textarea
            value={question}
            aria-label="Ask about this project"
            placeholder="Why did this fail? Suggest edge cases…"
            onChange={(e) => ask(e.target.value)}
          />
          <button
            disabled={busy || !question.trim()}
            onClick={() =>
              perform(async () =>
                answer(await api("ask", { ...ctx, question, run: run?.id })),
              )
            }
          >
            Ask author
          </button>
          {reply && <pre>{reply}</pre>}
          <h3>Regression tests</h3>
          {canCheckTools && (
            <label className="tick">
              <input
                type="checkbox"
                disabled={busy}
                checked={toolsOnly}
                onChange={(e) => {
                  setToolsOnly(e.target.checked);
                  setRows([]);
                }}
              />
              Fast tool check (skips the framework)
            </label>
          )}
          <small>
            Each case needs input and expected output. With a comparison target,
            expected is optional. Runs use saved project connections and may
            incur charges on both targets. Ollama and project knowledge follow
            your run settings. Breakpoints and trace capture are off.
          </small>
          {run?.status === "done" && (
            <button
              onClick={() => {
                setRows([]);
                setCases(
                  JSON.stringify(
                    [{ input: parseValue(input), expected: run.result }],
                    null,
                    2,
                  ),
                );
              }}
            >
              Use current input and selected result
            </button>
          )}
          <textarea
            className="cases"
            aria-label="Test cases"
            value={cases}
            onChange={(e) => {
              setCases(e.target.value);
              setRows([]);
            }}
          />
          <input
            type="file"
            aria-label="Load test cases"
            accept=".json"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) {
                setCases(await file.text());
                setRows([]);
              }
            }}
          />
          <div className="pills">
            <a
              className="button"
              href={
                "data:application/json;charset=utf-8," +
                encodeURIComponent(cases)
              }
              download="cases.json"
            >
              Save cases
            </a>
            <button
              className="primary"
              disabled={busy || !report || !!report.error}
              onClick={() =>
                perform(async () => {
                  setRows([]);
                  const data = JSON.parse(cases);
                  const allow = checkTools ? [] : await api<string[]>("effects", ctx);
                  if (
                    allow.length &&
                    !confirm(
                      "Allow these operations for every case and target?\n" +
                        allow.join("\n"),
                    )
                  )
                    return;
                  setRows(
                    await api("evaluate", {
                      ...ctx,
                      target,
                      cases: data,
                      allow,
                      options: { ...options, tools_only: checkTools },
                    }),
                  );
                })
              }
            >
              {target ? "Compare outputs" : checkTools ? "Check tools" : "Run cases"}
            </button>
          </div>
          {rows.map((r, i) => (
            <details key={i}>
              <summary>
                {r.passed ? "Passed" : "Failed"} · {r.case} · {r.seconds}s
              </summary>
              <pre>{JSON.stringify(r, null, 2)}</pre>
            </details>
          ))}
        </section>
      </div>
    </div>
  );
}

export function Trace({
  steps,
  run,
  resume,
}: {
  steps: Step[];
  run: Run;
  resume: (s: string) => void;
}) {
  const [price, setPrice] = useState(""),
    [out, setOut] = useState("");
  const usage = run.usage;
  return (
    <div className="trace">
      {run.finished && (
        <small>
          {(run.finished - run.started).toFixed(2)} s · {run.backend} ·{" "}
          {run.revision?.slice(0, 7)}
        </small>
      )}
      {run.paused?.map((s) => (
        <button className="primary" key={s} onClick={() => resume(s)}>
          Approve and resume · {s}
        </button>
      ))}
      {tree(steps).map((s) => {
        const events = run.events?.filter((e) => e.step === s.id) || [],
          state = events.at(-1)?.event;
        return (
          <details
            key={s.id}
            className={
              state === "step_finished" ? "complete" : state ? "current" : ""
            }
          >
            <summary>
              {s.label || s.id} · {state?.replaceAll("_", " ") || "waiting"}
            </summary>
            <pre>{JSON.stringify(events, null, 2)}</pre>
          </details>
        );
      })}
      {usage?.input_tokens !== undefined && (
        <>
          <p>
            {usage.input_tokens} input · {usage.output_tokens} output tokens
          </p>
          <Field label="USD per million input tokens" type="number" min="0" value={price} set={setPrice} />
          <Field label="USD per million output tokens" type="number" min="0" value={out} set={setOut} />
          {price && out && (
            <p>
              Estimated cost $
              {(
                (usage.input_tokens * Number(price) +
                  usage.output_tokens * Number(out)) /
                1e6
              ).toFixed(6)}
            </p>
          )}
        </>
      )}
    </div>
  );
}

// Render the actual nested sequence. Reordering is scoped to one path so a
// parallel lane can never silently lose its last step.
export function Canvas({
  steps,
  run,
  onChange,
}: {
  steps: Step[];
  run: Run | null;
  onChange?: (steps: Step[]) => void;
}) {
  const [focus, select] = useState(""),
    [zoom, scale] = useState(1);
  const selected = tree(steps).find((s) => s.id === focus);
  function path(
    items: Step[],
    replace: (next: Step[]) => void,
    group: string,
  ): React.ReactNode {
    function move(i: number, j: number) {
      if (i === j || i < 0 || j < 0 || i >= items.length || j >= items.length)
        return;
      const next = [...items];
      const [step] = next.splice(i, 1);
      next.splice(j, 0, step);
      replace(next);
    }
    return (
      <div className="lane">
        {items.map((s, i) => {
          const lanes: {
            name: string;
            items: Step[];
            put: (next: Step[]) => Step;
          }[] = [];
          if (s.yes && s.no)
            lanes.push(
              { name: "Yes", items: s.yes, put: (yes) => ({ ...s, yes }) },
              { name: "No", items: s.no, put: (no) => ({ ...s, no }) },
            );
          if (s.body)
            lanes.push({
              name: "Repeat · up to " + s.limit,
              items: s.body,
              put: (body) => ({ ...s, body }),
            });
          s.paths?.forEach((items, n) =>
            lanes.push({
              name: "Path " + (n + 1),
              items,
              put: (next) => ({
                ...s,
                paths: s.paths!.map((p, k) => (k === n ? next : p)),
              }),
            }),
          );
          const last = run?.events?.filter((e) => e.step === s.id).at(-1);
          return (
            <div className="vertex" key={s.id}>
              <div className="link" aria-hidden="true">
                ↓
              </div>
              <button
                className={"tile " + (last?.event || "")}
                aria-pressed={s.id === focus}
                draggable={!!onChange}
                onClick={() => select(s.id)}
                onDragStart={(e) =>
                  e.dataTransfer.setData("application/x-loomfield", s.id)
                }
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  move(
                    items.findIndex(
                      (x) =>
                        x.id ===
                        e.dataTransfer.getData("application/x-loomfield"),
                    ),
                    i,
                  );
                }}
                onKeyDown={(e) => {
                  if (
                    onChange &&
                    e.altKey &&
                    ["ArrowUp", "ArrowDown"].includes(e.key)
                  ) {
                    e.preventDefault();
                    move(i, i + (e.key === "ArrowUp" ? -1 : 1));
                  }
                }}
              >
                <small>
                  {s.kind} · {last?.event.replaceAll("_", " ") || group}
                </small>
                {s.label || s.id}
              </button>
              {lanes.length > 0 && (
                <div className="fork">
                  {lanes.map((l) => (
                    <div className="branch" key={l.name}>
                      <small>{l.name}</small>
                      {path(
                        l.items,
                        (next) =>
                          replace(
                            items.map((x) => (x === s ? l.put(next) : x)),
                          ),
                        l.name,
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    );
  }
  return (
    <section className="panel">
      <div className="project-head">
        <h2>Workflow map</h2>
        <div className="pills">
          <button
            aria-label="Zoom out"
            onClick={() => scale(Math.max(0.5, zoom - 0.1))}
          >
            −
          </button>
          <button onClick={() => scale(1)}>{Math.round(zoom * 100)}%</button>
          <button
            aria-label="Zoom in"
            onClick={() => scale(Math.min(2, zoom + 0.1))}
          >
            +
          </button>
        </div>
      </div>
      <p className="muted">
        {onChange ? "Drag steps within a path or use Alt + ↑ / ↓. " : ""}Select
        a step to inspect its configuration and trace.
      </p>
      <div className="map">
        <div className="sheet" style={{ zoom }}>
          <b>Input</b>
          {path(steps, (next) => onChange?.(next), "main")}
          <div className="link">↓</div>
          <b>Output</b>
        </div>
      </div>
      {selected && (
        <div className="columns">
          <pre>{JSON.stringify(selected, null, 2)}</pre>
          <pre>
            {JSON.stringify(
              run?.events?.filter((e) => e.step === focus) || [],
              null,
              2,
            )}
          </pre>
        </div>
      )}
    </section>
  );
}
