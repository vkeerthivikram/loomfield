"""Built-in framework targets and their declared runtime capabilities."""

from dataclasses import replace

from .adapters import Adapter, GoAdapter, NodeAdapter
from .spec import KINDS
from .targets import BUNDLE, PYTHON

PORTABLE_STEPS = frozenset(KINDS - {"assistant"})


def sequence_source(name):
    return (BUNDLE / "sequences" / (name + ".py")).read_text(encoding="utf-8")


def builtins():
    openai_python = replace(PYTHON, providers=frozenset({"openai"}))
    extra_python = {
        "environment": BUNDLE / "locks" / "extra",
        "target": openai_python,
        "agent_module": "extra_agents",
    }
    node = {"features": PORTABLE_STEPS}
    serial = sequence_source("serial")
    return [
        Adapter("langchain", sequence_source("langchain"), label="LangChain"),
        Adapter("langgraph", sequence_source("langgraph"), label="LangGraph"),
        Adapter("crewai", sequence_source("crewai"), "crew_agent", label="CrewAI"),
        Adapter(
            "openai_agents",
            serial,
            "openai_agent",
            label="OpenAI Agents SDK",
            **extra_python,
        ),
        Adapter(
            "pydantic_ai", serial, "pydantic_agent", label="Pydantic AI", **extra_python
        ),
        Adapter(
            "google_adk", serial, "google_adk_agent", label="Google ADK", **extra_python
        ),
        Adapter("agno", serial, "agno_agent", label="Agno", **extra_python),
        Adapter(
            "autogen",
            serial,
            "autogen_agent",
            label="Microsoft AutoGen",
            **extra_python,
        ),
        Adapter(
            "llamaindex", serial, "llamaindex_agent", label="LlamaIndex", **extra_python
        ),
        GoAdapter("google_adk_go", label="Google ADK", **node),
        NodeAdapter(
            "langchain_ts",
            label="LangChain",
            node_agent="langchain_agent.ts",
            node_sequence="langchain_sequence.ts",
            **node,
        ),
        NodeAdapter(
            "langgraph_ts",
            label="LangGraph",
            node_agent="langchain_agent.ts",
            node_sequence="langgraph_sequence.ts",
            **node,
        ),
        NodeAdapter(
            "openai_agents_ts",
            label="OpenAI Agents SDK",
            node_agent="openai_agent.ts",
            **node,
        ),
        NodeAdapter(
            "vercel_ai_sdk", label="Vercel AI SDK", node_agent="vercel_agent.ts", **node
        ),
    ]
