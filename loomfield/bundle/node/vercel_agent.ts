import { createOpenAI } from "@ai-sdk/openai";
import { generateText, stepCountIs, tool } from "ai";
import { z } from "zod";
import type { Agent } from "./types.ts";

export const agent: Agent = async (project, step, input, call) => {
  const model = createOpenAI({ baseURL: process.env.OPENAI_BASE_URL });
  const tools = Object.fromEntries(
    (step.tools ?? []).map((name) => [
      name,
      tool({
        description: project.tools[name].description ?? name,
        inputSchema: z.object({ payload: z.record(z.string(), z.json()) }),
        execute: ({ payload }) => call(name, payload),
      }),
    ]),
  );
  const result = await generateText({
    model: model.chat(project.model.model),
    system: step.instructions ?? project.instructions,
    prompt: JSON.stringify(input),
    tools,
    stopWhen: stepCountIs(12),
  });
  const usage = result.totalUsage;
  if (usage.inputTokens !== undefined && usage.outputTokens !== undefined)
    console.error("LOOMFIELD_EVENT "+JSON.stringify({event:"usage", step:step.id, input_tokens:usage.inputTokens, output_tokens:usage.outputTokens}));
  return result.text;
};
