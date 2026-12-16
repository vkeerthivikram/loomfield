export type Json =
  null | boolean | number | string | Json[] | { [key: string]: Json };
export type Tool = {
  kind: string;
  description?: string;
  file?: string;
  binding?: string;
  mode?: string;
  url?: string;
  method?: string;
  secret?: string;
  argv?: string[];
};
type Base = { id: string; label?: string };
export type AgentStep = Base & {
  kind: "agent";
  instructions?: string;
  tools?: string[];
};
export type Step =
  | AgentStep
  | (Base & { kind: "tool"; tool: string })
  | (Base & {
      kind: "branch";
      field: string;
      equals: Json;
      yes: Step[];
      no: Step[];
    })
  | (Base & {
      kind: "loop";
      field: string;
      equals: Json;
      limit: number;
      body: Step[];
    })
  | (Base & { kind: "parallel"; paths: Step[][] });
export type Project = {
  name: string;
  instructions: string;
  tools: Record<string, Tool>;
  steps: Step[];
  model: { provider: string; model: string };
};
export type ToolCall = (name: string, value: Json) => Promise<Json>;
export type Agent = (
  project: Project,
  step: AgentStep,
  input: Json,
  call: ToolCall,
) => Promise<Json>;
export type Evaluate = (step: Step, input: Json) => Promise<Json>;
export type Sequence = (
  steps: Step[],
  input: Json,
  evaluate: Evaluate,
) => Promise<Json>;
