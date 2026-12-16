def sequence(runtime, steps, value):
    for step in steps:
        value = runtime.step(step, value)
    return value
