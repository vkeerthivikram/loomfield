"""Compare fresh processes, a native worker and tools-only Expense review.

Run from the repository root with python3 -m benchmarks.expense_runtime.
Requires the cached LangChain environment. Only uses a temporary demo project.
"""

import os
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from loomfield import lab
from loomfield.server import Studio


def benchmark(count=100):
    cases = [
        {
            "input": {
                "csv": f"category,amount,currency\nMeals,{i}.50,USD\nMeals,250.00,INR\nMeals,1.50,USD"
            },
            "expected": f"INR · Meals: 250.00\nUSD · Meals: {i + 2}.00",
        }
        for i in range(count)
    ]
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, UV_OFFLINE="1"):
        root = Path(tmp)
        project = Studio(root / "studio").fetch("expense_review")
        backend = project.data["backend"]
        if (
            backend != "langchain"
            or project.run(cases[0]["input"]) != cases[0]["expected"]
        ):
            raise RuntimeError("Unexpected demo configuration")

        start = perf_counter()
        with patch.object(lab, "_reusable", return_value=False):
            baseline = lab.evaluate(project, cases)
        elapsed = perf_counter() - start
        if not all(row["passed"] for row in baseline):
            raise RuntimeError("Baseline failed")
        print(f"{count} fresh processes: {elapsed:.3f} s", flush=True)

        start = perf_counter()
        batch = lab.evaluate(project, cases)
        total = perf_counter() - start
        if batch_without_times(batch) != batch_without_times(baseline):
            raise RuntimeError("Evaluation rows differ")
        print(
            f"Batch including startup and shutdown: {total:.3f} s ({elapsed / total:.1f}x)"
        )
        samples = []
        for _ in range(7):
            start = perf_counter()
            tools = lab.evaluate(project, cases, tools_only=True)
            samples.append(perf_counter() - start)
            if batch_without_times(tools) != batch_without_times(batch):
                raise RuntimeError("Tools-only rows differ")
        fast = median(samples)
        print(
            f"Tools only (no framework, median of 7): {fast * 1000:.2f} ms "
            f"({total / fast:.1f}x vs native batch)"
        )


def batch_without_times(rows):
    return [{k: v for k, v in row.items() if k != "seconds"} for row in rows]


if __name__ == "__main__":
    benchmark()
