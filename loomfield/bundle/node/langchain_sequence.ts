import { RunnableLambda, RunnableSequence } from "@langchain/core/runnables";
import type { Json, Sequence } from "./types.ts";

export const sequence: Sequence = async (steps, input, evaluate) => {
  const nodes = steps.map((step) =>
    RunnableLambda.from<Json, Json>((value) => evaluate(step, value)),
  );
  if (nodes.length === 1) return nodes[0].invoke(input);
  return new RunnableSequence<Json, Json>({
    first: nodes[0],
    middle: nodes.slice(1, -1),
    last: nodes.at(-1)!,
  }).invoke(input);
};
