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
      <label>
        Provider
        <select
          value={value.provider}
          onChange={(e) => onChange({ provider: e.target.value, model: "" })}
        >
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
        </select>
      </label>
      <label>
        Model ID
        <input
          value={value.model}
          placeholder={
            providers.indexOf(value.provider) > 2
              ? "CLI default"
              : "Enter a model ID"
          }
          onChange={(e) => onChange({ ...value, model: e.target.value })}
        />
      </label>
      {value.provider === "bedrock" && (
        <>
          <label>
            AWS profile
            <input
              value={value.profile || ""}
              onChange={(e) => onChange({ ...value, profile: e.target.value })}
            />
          </label>
          <label>
            AWS region
            <input
              value={value.region || ""}
              onChange={(e) => onChange({ ...value, region: e.target.value })}
            />
          </label>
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
  function move(i: number, offset: number) {
    const copy = [...steps];
    [copy[i], copy[i + offset]] = [copy[i + offset], copy[i]];
    onChange(copy);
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
              const next = [...steps];
              const [item] = next.splice(from, 1);
              next.splice(i, 0, item);
              drag.current = null;
              onChange(next);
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
              <label>
                Step name
                <input
                  value={s.label}
                  onChange={(e) => put(i, { ...s, label: e.target.value })}
                />
              </label>
              {s.kind === "tool" && (
                <label>
                  Tool
                  <select
                    value={s.tool}
                    onChange={(e) => put(i, { ...s, tool: e.target.value })}
                  >
                    {Object.keys(tools).map((t) => (
                      <option key={t}>{t}</option>
                    ))}
                  </select>
                </label>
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
                  <label key={n} className="check">
                    <input
                      type="checkbox"
                      checked={s.tools?.includes(n) || false}
                      onChange={(e) =>
                        put(i, {
                          ...s,
                          tools: e.target.checked
                            ? [...(s.tools || []), n]
                            : (s.tools || []).filter((v) => v !== n),
                        })
                      }
                    />
                    {n}
                  </label>
                ))}
              {s.kind === "assistant" && (
                <label>
                  Assistant
                  <select
                    value={s.provider}
                    onChange={(e) => put(i, { ...s, provider: e.target.value })}
                  >
                    {["codex", "copilot", "claude"].map((k) => (
                      <option key={k} value={k}>
                        {names[k]}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {["branch", "loop"].includes(s.kind) && (
                <>
                  <label>
                    Input field
                    <input
                      value={s.field}
                      onChange={(e) => put(i, { ...s, field: e.target.value })}
                    />
                  </label>
                  <label>
                    Equals
                    <input
                      value={show(s.equals)}
                      onChange={(e) =>
                        put(i, { ...s, equals: parseValue(e.target.value) })
                      }
                    />
                  </label>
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
                <button disabled={!i} onClick={() => move(i, -1)}>
                  Move up
                </button>
                <button
                  disabled={i === steps.length - 1}
                  onClick={() => move(i, 1)}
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
