import React, { useState } from "react";
import {
  Connection,
  Step,
  Tool,
  makeStep,
  names,
  parseValue,
  show,
} from "./model";
type FieldProps = {
  label: string;
  value: string | undefined;
  set: (value: string) => void;
};

export function Field({ label, value, set, ...props }: FieldProps & React.ComponentProps<"input">) {
  return (
    <label>
      {label}
      <input {...props} value={value} onChange={(e) => set(e.target.value)} />
    </label>
  );
}

export function Choice({ label, value, set, children }: React.PropsWithChildren<FieldProps>) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => set(e.target.value)}>
        {children}
      </select>
    </label>
  );
}

export function CheckItem({ item, selected, set, children, className }: React.PropsWithChildren<{
  item: string;
  selected: string[];
  set: (items: string[]) => void;
  className: string;
}>) {
  return (
    <label className={className}>
      <input
        type="checkbox"
        checked={selected.includes(item)}
        onChange={(e) => set(e.target.checked
          ? [...selected, item]
          : selected.filter((v) => v !== item))}
      />
      {children}
    </label>
  );
}

export function ConnectionEditor({
  value,
  author,
  runtimeProviders,
  onChange,
}: {
  value: Connection;
  author?: boolean;
  runtimeProviders?: string[];
  onChange: (c: Connection) => void;
}) {
  const providers = author
    ? ["openai", "anthropic", "bedrock", "codex", "copilot", "claude"]
    : (runtimeProviders ?? ["openai", "anthropic", "bedrock"]);
  return (
    <div className="fields">
      <Choice label="Provider" value={value.provider}
        set={(provider) => onChange({ provider, model: "" })}>
          {!providers.includes(value.provider) && (
            <option value={value.provider} disabled>
              {names[value.provider]} (unsupported here)
            </option>
          )}
          {providers.map((p) => (
            <option key={p} value={p}>
              {names[p]}
            </option>
          ))}
      </Choice>
      <Field label="Model ID" value={value.model}
        placeholder={providers.indexOf(value.provider) > 2 ? "CLI default" : "Enter a model ID"}
        set={(model) => onChange({ ...value, model })} />
      {value.provider === "bedrock" && (
        <>
          <Field label="AWS profile" value={value.profile || ""}
            set={(profile) => onChange({ ...value, profile })} />
          <Field label="AWS region" value={value.region || ""}
            set={(region) => onChange({ ...value, region })} />
        </>
      )}
    </div>
  );
}
export function Workflow({
  steps,
  tools,
  supportedSteps,
  onChange,
}: {
  steps: Step[];
  tools: Record<string, Tool>;
  supportedSteps?: string[];
  onChange: (v: Step[]) => void;
}) {
  const [active, setActive] = useState("");
  const drag = React.useRef<number | null>(null);
  const [adding, add] = useState(false);
  function put(i: number, s: Step) {
    onChange(steps.map((v, j) => (j === i ? s : v)));
  }
  function move(from: number, to: number) {
    const next = [...steps];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    onChange(next);
  }
  return (
    <div className="flow">
      {steps.map((s, i) => (
        <React.Fragment key={s.id}>
          {i > 0 && (
            <div className="arrow" aria-hidden="true">
              ↓
            </div>
          )}
          <button
            draggable
            onDragStart={(e) => {
              drag.current = i;
              e.dataTransfer.setData("text/plain", s.id);
            }}
            onDragEnd={() => {
              drag.current = null;
            }}
            onDragOver={(e) => {
              if (drag.current !== null) e.preventDefault();
            }}
            onDrop={(e) => {
              e.preventDefault();
              const from = drag.current;
              if (from === null) return;
              drag.current = null;
              move(from, i);
            }}
            className={"node " + (active === s.id ? "active" : "")}
            onClick={() => setActive(active === s.id ? "" : s.id)}
          >
            <span className="node-icon" aria-hidden="true">
              {s.kind === "tool"
                ? "▤"
                : s.kind === "agent"
                  ? "◎"
                  : s.kind === "parallel"
                    ? "⑂"
                    : "◇"}
            </span>
            <span>{s.label || s.id}</span>
            <small>{s.kind}</small>
          </button>
          {active === s.id && (
            <div className="node-editor fields">
              <Field label="Step name" value={s.label}
                set={(label) => put(i, { ...s, label })} />
              {s.kind === "tool" && (
                <Choice label="Tool" value={s.tool} set={(tool) => put(i, { ...s, tool })}>
                  {Object.keys(tools).map((t) => <option key={t}>{t}</option>)}
                </Choice>
              )}
              {["agent", "assistant"].includes(s.kind) && (
                <label>
                  Step instructions
                  <textarea
                    placeholder="Use project instructions"
                    value={s.instructions || ""}
                    onChange={(e) => {
                      const copy = { ...s };
                      if (e.target.value) copy.instructions = e.target.value;
                      else delete copy.instructions;
                      put(i, copy);
                    }}
                  />
                </label>
              )}
              {s.kind === "agent" &&
                Object.keys(tools).map((n) => (
                  <CheckItem key={n} className="check" item={n} selected={s.tools ?? []}
                    set={(tools) => put(i, { ...s, tools })}>
                    {n}
                  </CheckItem>
                ))}
              {s.kind === "assistant" && (
                <Choice label="Assistant" value={s.provider}
                  set={(provider) => put(i, { ...s, provider })}>
                  {["codex", "copilot", "claude"].map((k) => (
                    <option key={k} value={k}>{names[k]}</option>
                  ))}
                </Choice>
              )}
              {["branch", "loop"].includes(s.kind) && (
                <>
                  <Field label="Input field" value={s.field}
                    set={(field) => put(i, { ...s, field })} />
                  <Field label="Equals" value={show(s.equals)}
                    set={(v) => put(i, { ...s, equals: parseValue(v) })} />
                </>
              )}
              {s.kind === "loop" && (
                <label>
                  Maximum iterations
                  <input
                    type="number"
                    min="1"
                    max="100"
                    value={s.limit}
                    onChange={(e) =>
                      put(i, { ...s, limit: e.target.valueAsNumber })
                    }
                  />
                </label>
              )}
              {(["yes", "no", "body"] as const).map(
                (key) =>
                  s[key] && (
                    <fieldset key={key}>
                      <legend>
                        {
                          {
                            yes: "When true",
                            no: "Otherwise",
                            body: "Repeat these steps",
                          }[key]
                        }
                      </legend>
                      <Workflow
                        steps={s[key]!}
                        supportedSteps={supportedSteps}
                        tools={tools}
                        onChange={(v) => put(i, { ...s, [key]: v })}
                      />
                    </fieldset>
                  ),
              )}
              {s.paths?.map((path, j) => (
                <fieldset key={j}>
                  <legend>Path {j + 1}</legend>
                  <Workflow
                    steps={path}
                    supportedSteps={supportedSteps}
                    tools={tools}
                    onChange={(v) =>
                      put(i, {
                        ...s,
                        paths: s.paths!.map((p, k) => (k === j ? v : p)),
                      })
                    }
                  />
                </fieldset>
              ))}
              {s.paths && (
                <button
                  onClick={() =>
                    put(i, {
                      ...s,
                      paths: [...s.paths!, [makeStep("agent", tools)]],
                    })
                  }
                >
                  Add parallel path
                </button>
              )}
              <div className="row">
                <button disabled={!i} onClick={() => move(i, i - 1)}>
                  Move up
                </button>
                <button
                  disabled={i === steps.length - 1}
                  onClick={() => move(i, i + 1)}
                >
                  Move down
                </button>
                <button
                  disabled={steps.length === 1}
                  onClick={() => onChange(steps.filter((_, j) => j !== i))}
                >
                  Remove
                </button>
              </div>
            </div>
          )}
        </React.Fragment>
      ))}
      <div className="add-step">
        {adding ? (
          <select
            aria-label="Step type"
            autoFocus
            defaultValue=""
            onChange={(e) => {
              if (e.target.value) {
                const s = makeStep(e.target.value, tools);
                onChange([...steps, s]);
                setActive(s.id);
              }
              add(false);
            }}
          >
            <option value="">Choose step type</option>
            {["agent", "tool", "assistant", "branch", "loop", "parallel"]
              .filter(
                (kind) => !supportedSteps || supportedSteps.includes(kind),
              )
              .map((k) => (
                <option
                  key={k}
                  disabled={k === "tool" && !Object.keys(tools).length}
                  value={k}
                >
                  {k}
                </option>
              ))}
          </select>
        ) : (
          <button className="quiet" onClick={() => add(true)}>
            ＋ Add step
          </button>
        )}
      </div>
    </div>
  );
}
