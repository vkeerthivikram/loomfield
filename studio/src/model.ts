export type Json =
  | null
  | boolean
  | number
  | string
  | Json[]
  | { [k: string]: Json };
export type Connection = {
  provider: string;
  model: string;
  profile?: string;
  region?: string;
};
export type Tool = {
  kind: string;
  description: string;
  file?: string;
  url?: string;
  method?: string;
  secret?: string;
  argv?: string[];
  binding?: string;
  mode?: string;
};
export type Step = {
  id: string;
  label: string;
  kind: string;
  tool?: string;
  tools?: string[];
  instructions?: string;
  provider?: string;
  model?: string;
  field?: string;
  equals?: Json;
  limit?: number;
  body?: Step[];
  yes?: Step[];
  no?: Step[];
  paths?: Step[][];
};
export type Spec = {
  version: number;
  automatic_backend?: boolean;
  name: string;
  backend: string;
  instructions: string;
  author: Connection;
  model: Connection;
  tools: Record<string, Tool>;
  steps: Step[];
  sample: Json;
};
export type Stored = {
  id: string;
  project: Spec;
  revision: string;
  custom: string[];
  custom_backend: string | null;
};
export type Run = {
  id: string;
  status: string;
  started: number;
  finished?: number;
  backend?: string;
  revision?: string;
  paused?: string[];
  usage?: { input_tokens: number; output_tokens: number };
  result?: Json;
  error?: string;
  events?: { event: string; step?: string; name?: string }[];
};
export const names: Record<string, string> = {
  langchain: "LangChain",
  langgraph: "LangGraph",
  crewai: "CrewAI",
  openai: "OpenAI",
  anthropic: "Anthropic",
  bedrock: "AWS Bedrock",
  claude: "Claude Code",
  copilot: "GitHub Copilot",
  codex: "Codex",
};
const fragment = location.hash.slice(1);
if (fragment) {
  sessionStorage.setItem("loomfield-session", fragment);
  history.replaceState(null, "", location.pathname);
}
export async function api<T>(op: string, data: object = {}): Promise<T> {
  const r = await fetch("/api/" + op, {
    method: "POST",
    headers: {
      Authorization:
        "Bearer " + (sessionStorage.getItem("loomfield-session") || ""),
      "Content-Type": "application/json",
    },
    body: JSON.stringify(data),
  });
  const reply = await r.json();
  if (!r.ok) throw new Error(reply.error || "Operation failed");
  return reply;
}
export function show(value: Json | undefined) {
  return typeof value === "string"
    ? value
    : (JSON.stringify(value, null, 2) ?? "");
}
export function parseValue(s: string): Json {
  try {
    return JSON.parse(s);
  } catch {
    return s;
  }
}
export function makeStep(kind: string, tools: Record<string, Tool>): Step {
  const id = kind + "_" + crypto.randomUUID().slice(0, 8);
  const s: Step = {
    kind,
    id,
    label:
      {
        agent: "New agent",
        tool: "Use a tool",
        assistant: "Delegate a task",
        loop: "Repeat",
        branch: "Decision",
        parallel: "Parallel paths",
      }[kind] || kind,
  };
  if (kind === "agent") s.tools = [];
  if (kind === "assistant") s.provider = "codex";
  if (kind === "tool") s.tool = Object.keys(tools)[0] || "";
  if (kind === "branch") {
    s.field = "status";
    s.equals = "ready";
    s.yes = [makeStep("agent", tools)];
    s.no = [makeStep("agent", tools)];
  }
  if (kind === "loop") {
    s.field = "again";
    s.equals = true;
    s.limit = 3;
    s.body = [makeStep("agent", tools)];
  }
  if (kind === "parallel")
    s.paths = [[makeStep("agent", tools)], [makeStep("agent", tools)]];
  return s;
}
