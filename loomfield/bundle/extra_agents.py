"""Additional Python framework bindings. Providers are imported on first use."""

import asyncio
import json
import os

from connections import require


def prompt(runtime, step):
    return step.get("instructions", runtime.project["instructions"])


def tool_function(runtime, name):
    def execute(payload: dict) -> str:
        return json.dumps(runtime.tool(name, payload), ensure_ascii=False)

    execute.__name__ = name
    execute.__doc__ = runtime.project["tools"][name].get("description") or name
    return execute


def openai_agent(runtime, step, value):
    from agents import (
        Agent,
        OpenAIChatCompletionsModel,
        RunConfig,
        Runner,
        function_tool,
    )
    from openai import AsyncOpenAI

    async_client = AsyncOpenAI(api_key=require("OPENAI_API_KEY"))
    agent = Agent(
        name=step.get("label") or step["id"],
        instructions=prompt(runtime, step),
        model=OpenAIChatCompletionsModel(
            model=runtime.project["model"]["model"], openai_client=async_client
        ),
        tools=[
            function_tool(tool_function(runtime, name), strict_mode=False)
            for name in step.get("tools", [])
        ],
    )
    result = Runner.run_sync(
        agent,
        json.dumps(value, ensure_ascii=False),
        max_turns=12,
        run_config=RunConfig(tracing_disabled=True),
    )
    usage = result.context_wrapper.usage
    from engine import trace

    trace(
        "usage",
        step=step["id"],
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )
    return result.final_output


def pydantic_agent(runtime, step, value):
    from pydantic_ai import Agent, UsageLimits
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    provider = OpenAIProvider(
        api_key=require("OPENAI_API_KEY"), base_url=os.environ.get("OPENAI_BASE_URL")
    )
    agent = Agent(
        OpenAIChatModel(runtime.project["model"]["model"], provider=provider),
        instructions=prompt(runtime, step),
    )
    for name in step.get("tools", []):
        agent.tool_plain(tool_function(runtime, name))
    result = agent.run_sync(
        json.dumps(value, ensure_ascii=False),
        usage_limits=UsageLimits(request_limit=12),
    )
    usage = result.usage() if callable(result.usage) else result.usage
    from engine import trace

    trace(
        "usage",
        step=step["id"],
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )
    return result.output


def google_adk_agent(runtime, step, value):
    from google.adk.agents import Agent
    from google.adk.agents.run_config import RunConfig
    from google.adk.models.lite_llm import LiteLlm
    from google.adk.runners import InMemoryRunner

    model = LiteLlm(
        model="openai/" + runtime.project["model"]["model"],
        api_key=require("OPENAI_API_KEY"),
        api_base=os.environ.get("OPENAI_BASE_URL"),
    )
    agent = Agent(
        name=step["id"],
        instruction=prompt(runtime, step) or "Process the input.",
        model=model,
        tools=[tool_function(runtime, name) for name in step.get("tools", [])],
    )
    runner = InMemoryRunner(agent=agent)
    from google.genai import types

    async def execute():
        session = await runner.session_service.create_session(
            app_name=runner.app_name, user_id="local"
        )
        results = []
        try:
            async for event in runner.run_async(
                user_id="local",
                session_id=session.id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part(text=json.dumps(value, ensure_ascii=False))],
                ),
                run_config=RunConfig(max_llm_calls=12),
            ):
                if event.error_message:
                    raise ValueError(event.error_message)
                if event.is_final_response() and event.content:
                    results.extend(
                        part.text
                        for part in event.content.parts or []
                        if part.text and not part.thought
                    )
        finally:
            await runner.close()
        return "\n".join(results)

    return asyncio.run(execute())


def agno_agent(runtime, step, value):
    from agno.agent import Agent
    from agno.models.openai import OpenAIChat

    model = OpenAIChat(
        id=runtime.project["model"]["model"],
        api_key=require("OPENAI_API_KEY"),
        base_url=os.environ.get("OPENAI_BASE_URL"),
    )
    agent = Agent(
        model=model,
        instructions=prompt(runtime, step),
        telemetry=False,
        tools=[tool_function(runtime, name) for name in step.get("tools", [])],
        tool_call_limit=12,
    )
    return agent.run(json.dumps(value, ensure_ascii=False)).content


def autogen_agent(runtime, step, value):
    from autogen_agentchat.agents import AssistantAgent
    from autogen_ext.models.openai import OpenAIChatCompletionClient

    async def execute():
        model = OpenAIChatCompletionClient(
            model=runtime.project["model"]["model"],
            api_key=require("OPENAI_API_KEY"),
            base_url=os.environ.get("OPENAI_BASE_URL"),
        )
        try:
            agent = AssistantAgent(
                step["id"],
                model_client=model,
                system_message=prompt(runtime, step),
                tools=[tool_function(runtime, name) for name in step.get("tools", [])],
                max_tool_iterations=12,
                reflect_on_tool_use=True,
            )
            response = await agent.run(task=json.dumps(value, ensure_ascii=False))
            return response.messages[-1].content
        finally:
            await model.close()

    return asyncio.run(execute())


def llamaindex_agent(runtime, step, value):
    from llama_index.core.agent.workflow import FunctionAgent
    from llama_index.core.tools import FunctionTool
    from llama_index.llms.openai import OpenAI

    async def execute():
        model = OpenAI(
            model=runtime.project["model"]["model"],
            api_key=require("OPENAI_API_KEY"),
            api_base=os.environ.get("OPENAI_BASE_URL"),
        )
        handler = FunctionAgent(
            name=step["id"],
            llm=model,
            system_prompt=prompt(runtime, step),
            timeout=90,
            streaming=False,
            tools=[
                FunctionTool.from_defaults(fn=tool_function(runtime, name))
                for name in step.get("tools", [])
            ],
        )
        result = await handler.run(
            user_msg=json.dumps(value, ensure_ascii=False), max_iterations=12
        )
        return str(result)

    return asyncio.run(execute())
