import { Agent, OpenAIProvider, Runner, tool } from "@openai/agents";
import type { Agent as Binding, Json } from "./types.ts";

export const agent: Binding = async (project, step, input, call) => {
  const tools = (step.tools ?? []).map((name) =>
    tool({
      name,
      description: project.tools[name].description ?? name,
      strict: false,
      parameters: {
        type: "object" as const,
        additionalProperties: true as const,
        properties: { payload: { type: "object", additionalProperties: true } },
        required: ["payload"],
      },
      async execute(args: unknown) {
        return await call(name, (args as { payload: Json }).payload);
      },
    }),
  );
  const provider = new OpenAIProvider({
    useResponses: false,
    baseURL: process.env.OPENAI_BASE_URL,
  });
  const model = await provider.getModel(project.model.model);
  const engine = new Agent({
    name: step.label || step.id,
    model,
    tools,
    instructions: step.instructions ?? project.instructions,
  });
  const result = await new Runner({ tracingDisabled: true }).run(
    engine,
    JSON.stringify(input),
    { maxTurns: 12 },
  );
  return (result.finalOutput ?? null) as Json;
};
