import { createAgent, tool } from "langchain";
import { ChatOpenAI } from "@langchain/openai";
import { z } from "zod";
import type { Agent } from "./types.ts";

export const agent: Agent = async (project, step, input, call) => {
  const apiKey = process.env.OPENAI_API_KEY;
  if (!apiKey)
    throw new Error("Connect OPENAI_API_KEY or set it in your environment.");
  const model = new ChatOpenAI({
    model: project.model.model,
    apiKey,
    configuration: { baseURL: process.env.OPENAI_BASE_URL },
  });
  const tools = (step.tools ?? []).map((name) =>
    tool(async ({ payload }) => JSON.stringify(await call(name, payload)), {
      name,
      description: project.tools[name].description ?? name,
      schema: z.object({ payload: z.record(z.string(), z.json()) }),
    }),
  );
  const engine = createAgent({
    model,
    tools,
    systemPrompt: step.instructions ?? project.instructions,
  });
  const result = await engine.invoke(
    { messages: [{ role: "user", content: JSON.stringify(input) }] },
    { recursionLimit: 32 },
  );
  return result.messages.at(-1)?.text ?? "";
};
