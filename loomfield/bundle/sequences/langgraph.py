from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph


class State(TypedDict):
    value: Any


def sequence(runtime, steps, value):
    graph = StateGraph(State)
    previous = START

    def node(step):
        def execute(state):
            return {"value": runtime.step(step, state["value"])}

        return execute

    for step in steps:
        graph.add_node(step["id"], node(step))
        graph.add_edge(previous, step["id"])
        previous = step["id"]
    graph.add_edge(previous, END)
    return graph.compile().invoke(
        {"value": value}, {"recursion_limit": len(steps) + 4}
    )["value"]
