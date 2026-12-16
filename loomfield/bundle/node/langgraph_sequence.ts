import { Annotation, END, START, StateGraph } from "@langchain/langgraph";
import type { Json, Sequence } from "./types.ts";

export const sequence: Sequence = async (steps, input, evaluate) => {
  const state = Annotation.Root({ value: Annotation<Json>() });
  const nodes = Object.fromEntries(
    steps.map((step) => [
      "step_" + step.id,
      async (value: typeof state.State) => ({
        value: await evaluate(step, value.value),
      }),
    ]),
  );
  const graph = new StateGraph(state).addNode(nodes);
  let previous = START as string;
  for (const step of steps) {
    const next = "step_" + step.id;
    graph.addEdge(previous, next);
    previous = next;
  }
  graph.addEdge(previous, END);
  return (
    await graph
      .compile()
      .invoke({ value: input }, { recursionLimit: steps.length + 4 })
  ).value;
};
