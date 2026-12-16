"""Built-in framework targets and their declared runtime capabilities."""

from dataclasses import replace

from .adapters import Adapter, GoAdapter, NodeAdapter
from .spec import KINDS
from .targets import BUNDLE, PYTHON

PORTABLE_STEPS = frozenset(KINDS - {"assistant"})


def sequence_source(name):
    return (BUNDLE / "sequences" / (name + ".py")).read_text(encoding="utf-8")


def builtins():
    serial = sequence_source("serial")
    openai_python = replace(PYTHON, providers=frozenset({"openai"}))

    def python_agent(name, function, label):
        return Adapter(
            name,
            serial,
            function,
            label=label,
            target=openai_python,
            environment=BUNDLE / "locks" / "extra",
            agent_module="extra_agents",
        )

    def node(name, label, agent, sequence=""):
        return NodeAdapter(
            name,
            label=label,
            features=PORTABLE_STEPS,
            node_agent=agent,
            node_sequence=sequence,
        )

    chain = "langchain_agent.ts"
    return [
        Adapter("langchain", sequence_source("langchain"), label="LangChain"),
        Adapter("langgraph", sequence_source("langgraph"), label="LangGraph"),
        Adapter("crewai", sequence_source("crewai"), "crew_agent", label="CrewAI"),
        python_agent("openai_agents", "openai_agent", "OpenAI Agents SDK"),
        python_agent("pydantic_ai", "pydantic_agent", "Pydantic AI"),
        python_agent("google_adk", "google_adk_agent", "Google ADK"),
        python_agent("agno", "agno_agent", "Agno"),
        python_agent("autogen", "autogen_agent", "Microsoft AutoGen"),
        python_agent("llamaindex", "llamaindex_agent", "LlamaIndex"),
        GoAdapter("google_adk_go", label="Google ADK", features=PORTABLE_STEPS),
        node("langchain_ts", "LangChain", chain, "langchain_sequence.ts"),
        node("langgraph_ts", "LangGraph", chain, "langgraph_sequence.ts"),
        node("openai_agents_ts", "OpenAI Agents SDK", "openai_agent.ts"),
        node("vercel_ai_sdk", "Vercel AI SDK", "vercel_agent.ts"),
    ]
