import { existsSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import { isDeepStrictEqual } from "node:util";
import { invoke } from "./toolkit.ts";
import type { Agent, Json, Project, Sequence, Step } from "./types.ts";

function trace(event: string, fields: object) {
  console.error(
    "LOOMFIELD_EVENT " +
      JSON.stringify({ event, time: Date.now() / 1000, ...fields }),
  );
}

function field(value: Json, key: string): Json {
  for (const part of key ? key.split(".") : []) {
    if (
      !value ||
      typeof value !== "object" ||
      Array.isArray(value) ||
      !Object.hasOwn(value, part)
    )
      return null;
    value = value[part];
  }
  return value;
}

export const sequential: Sequence = async (steps, input, evaluate) => {
  for (const step of steps) input = await evaluate(step, input);
  return input;
};

export async function runProject(
  project: Project,
  input: Json,
  allowed: string[],
  agent: Agent,
  sequence = sequential,
) {
  const permissions = new Set(allowed);
  const call = async (name: string, value: Json) => {
    trace("tool", { name });
    return invoke(project.tools[name], value, permissions);
  };
  const evaluate = async (step: Step, value: Json): Promise<Json> => {
    const inspect = process.env.LOOMFIELD_INSPECT === "1";
    trace("step_started", { step: step.id, kind: step.kind, ...(inspect ? { input:value } : {}) });
    const marker = ".pause-" + step.id;
    if (existsSync(marker)) {
      trace("paused",{step:step.id});
      while (existsSync(marker)) await delay(100);
      trace("resumed",{step:step.id});
    }
    const next = (steps: Step[], data: Json) => sequence(steps, data, evaluate);
    let result: Json;
    switch (step.kind) {
      case "tool":
        result = await call(step.tool, value);
        break;
      case "agent":
        result = await agent(project, step, value, call);
        break;
      case "branch":
        result = await next(
          isDeepStrictEqual(field(value, step.field), step.equals)
            ? step.yes
            : step.no,
          value,
        );
        break;
      case "loop":
        result = value;
        for (
          let index = 0;
          index < step.limit &&
          isDeepStrictEqual(field(result, step.field), step.equals);
          index++
        ) {
          result = await next(step.body, result);
        }
        if (isDeepStrictEqual(field(result, step.field), step.equals))
          throw new Error("Loop reached its configured limit: " + step.id);
        break;
      case "parallel":
        result = await Promise.all(
          step.paths.map((path) => next(path, structuredClone(value))),
        );
        break;
      default:
        throw new Error("Unsupported workflow step.");
    }
    trace("step_finished", { step: step.id, ...(inspect ? {output:result} : {}) });
    return result;
  };
  return sequence(project.steps, input, evaluate);
}
