from crewai.flow.flow import Flow, listen, start


def sequence(runtime, steps, value):
    # Each invocation owns its Flow class and state, including parallel invocations.
    def method(step, name):
        def execute(self):
            self.state["value"] = runtime.step(step, self.state["value"])
            return self.state["value"]

        execute.__name__ = name
        return execute

    methods = {}
    previous = None
    for step in steps:
        name = "node_" + step["id"]
        fn = method(step, name)
        methods[name] = start()(fn) if previous is None else listen(previous)(fn)
        previous = name
    flow = type("ProjectFlow", (Flow,), methods)(suppress_flow_events=True)
    flow.state["value"] = value
    flow.kickoff()
    return flow.state["value"]
