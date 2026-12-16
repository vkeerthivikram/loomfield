"""A separately installable template and Python adapter with a shared locked runtime."""

from loomfield import Adapter
from loomfield.spec import expenses
from loomfield.targets import BUNDLE, PYTHON, PythonTarget


class SequenceTarget(PythonTarget):
    def launch(self, destination, backend, lock_hash):
        return super().launch(destination, "langchain", lock_hash)

    def instructions(self, backend):
        return super().instructions("langchain")


def adapter():
    target = SequenceTarget(**vars(PYTHON))
    return Adapter(
        "example_sequence",
        "def sequence(runtime, steps, value):\n"
        "    for step in steps:\n"
        "        value = runtime.step(step, value)\n"
        "    return value\n",
        target=target,
        environment=BUNDLE,
        label="Example • sequential",
    )


def template():
    project = expenses()
    project.update(name="Example ledger", backend="example_sequence")
    return project
