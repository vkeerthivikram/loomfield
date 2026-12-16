"""Shared step semantics. Framework adapters supply native composition and agents."""

import copy
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from connections import assistant, require
from toolkit import invoke


def trace(event, **fields):
    print(
        "LOOMFIELD_EVENT " + json.dumps(dict(event=event, time=time.time(), **fields)),
        file=sys.stderr,
        flush=True,
    )


def lookup(value, field):
    for name in field.split(".") if field else ():
        if not isinstance(value, dict) or name not in value:
            return None
        value = value[name]
    return value


class Runtime:
    def __init__(self, root, project, allowed, sequence, agent):
        self.root = Path(root)
        self.project = project
        self.allowed = set(allowed)
        self.sequence = sequence
        self.agent = agent

    def tool(self, name, value):
        trace("tool", name=name)
        return invoke(self.root, self.project["tools"][name], value, self.allowed)

    def step(self, s, value):
        kind = s["kind"]
        inspect = os.getenv("LOOMFIELD_INSPECT") == "1"
        trace(
            "step_started",
            step=s["id"],
            kind=kind,
            **({"input": value} if inspect else {}),
        )
        marker = self.root / (".pause-" + s["id"])
        if marker.exists():
            trace("paused", step=s["id"])
            while marker.exists():
                time.sleep(0.1)
            trace("resumed", step=s["id"])
        if kind == "tool":
            result = self.tool(s["tool"], value)
        elif kind == "agent":
            result = self.agent(self, s, value)
        elif kind == "assistant":
            result = assistant(
                s["provider"],
                s.get("instructions", self.project["instructions"])
                + "\n"
                + json.dumps(value),
                s.get("model", ""),
            )
        elif kind == "branch":
            result = self.sequence(
                self,
                s["yes"] if lookup(value, s["field"]) == s["equals"] else s["no"],
                value,
            )
        elif kind == "loop":
            result = value
            for _ in range(s["limit"]):
                if lookup(result, s["field"]) != s["equals"]:
                    break
                result = self.sequence(self, s["body"], result)
            if lookup(result, s["field"]) == s["equals"]:
                raise ValueError("Loop reached its configured limit: " + s["id"])
        elif kind == "parallel":
            with ThreadPoolExecutor(max_workers=len(s["paths"])) as pool:
                jobs = [
                    pool.submit(self.sequence, self, path, copy.deepcopy(value))
                    for path in s["paths"]
                ]
                result = [job.result() for job in jobs]
        else:
            raise ValueError("Unknown step type")
        trace("step_finished", step=s["id"], **({"output": result} if inspect else {}))
        return result

    def invoke(self, value):
        return self.sequence(self, self.project["steps"], value)


def native_model(config, backend):
    provider = config["provider"]
    model = config["model"]
    if backend == "crewai":
        from crewai import LLM

        kwargs = {}
        if provider == "openai":
            kwargs["api_key"] = require("OPENAI_API_KEY")
            if os.environ.get("OPENAI_BASE_URL"):
                kwargs["base_url"] = os.environ["OPENAI_BASE_URL"]
        elif provider == "anthropic":
            kwargs["api_key"] = require("ANTHROPIC_API_KEY")
        elif provider == "bedrock":
            if config.get("profile"):
                import boto3

                session = boto3.Session(
                    profile_name=config["profile"],
                    region_name=config.get("region") or None,
                )
                creds = session.get_credentials()
                if not creds:
                    raise ValueError("AWS profile has no credentials")
                frozen = creds.get_frozen_credentials()
                kwargs.update(
                    aws_access_key_id=frozen.access_key,
                    aws_secret_access_key=frozen.secret_key,
                    aws_session_token=frozen.token,
                    region_name=session.region_name,
                )
            if config.get("region"):
                kwargs["aws_region_name"] = config["region"]
        return LLM(model=provider + "/" + model, **kwargs)
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model, api_key=require("OPENAI_API_KEY"))
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model, api_key=require("ANTHROPIC_API_KEY"))
    from langchain_aws import ChatBedrockConverse

    return ChatBedrockConverse(
        model=model,
        credentials_profile_name=config.get("profile"),
        region_name=config.get("region"),
    )


def lc_agent(runtime, step, value):
    from langchain.agents import create_agent
    from langchain_core.tools import StructuredTool

    def wrap(name):
        def call(payload: dict) -> str:
            return json.dumps(runtime.tool(name, payload))

        return StructuredTool.from_function(
            call,
            name=name,
            description=runtime.project["tools"][name].get("description") or name,
        )

    model = native_model(runtime.project["model"], "langchain")
    if (
        step.get("tools")
        and (getattr(model, "profile", None) or {}).get("tool_calling") is False
    ):
        raise ValueError("The selected model does not support tool calls.")
    agent = create_agent(
        model,
        tools=[wrap(n) for n in step.get("tools", [])],
        system_prompt=step.get("instructions", runtime.project["instructions"]),
    )
    reply = agent.invoke(
        {
            "messages": [
                {"role": "user", "content": json.dumps(value, ensure_ascii=False)}
            ]
        },
        {"recursion_limit": 32},
    )
    for msg in reply["messages"]:
        usage = getattr(msg, "usage_metadata", None)
        if usage:
            trace(
                "usage",
                step=step["id"],
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
            )
    return reply["messages"][-1].text


def crew_agent(runtime, step, value):
    from crewai import Agent, Crew, Task
    from crewai.tools import tool

    def wrap(name):
        def call(payload: dict) -> str:
            return json.dumps(runtime.tool(name, payload))

        call.__doc__ = runtime.project["tools"][name].get("description") or name
        return tool(name)(call)

    instructions = (
        step.get("instructions", runtime.project["instructions"])
        or "Answer the user's request."
    )
    agent = Agent(
        role=step.get("label") or step["id"],
        goal=instructions,
        backstory=instructions,
        llm=native_model(runtime.project["model"], "crewai"),
        tools=[wrap(n) for n in step.get("tools", [])],
        allow_delegation=False,
        max_iter=12,
        verbose=False,
    )
    task = Task(
        description="Process this input using your instructions:\n"
        + json.dumps(value, ensure_ascii=False),
        expected_output="The requested result.",
        agent=agent,
    )
    result = Crew(agents=[agent], tasks=[task], verbose=False).kickoff()
    usage = getattr(result, "token_usage", None)
    if usage:
        trace(
            "usage",
            step=step["id"],
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
        )
    return result.raw
