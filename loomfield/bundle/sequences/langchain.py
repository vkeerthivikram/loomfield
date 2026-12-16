from langchain_core.runnables import RunnableLambda


def sequence(runtime, steps, value):
    def node(step):
        return RunnableLambda(lambda data: runtime.step(step, data), name=step["id"])

    chain = node(steps[0])
    for step in steps[1:]:
        chain = chain | node(step)
    return chain.invoke(value)
