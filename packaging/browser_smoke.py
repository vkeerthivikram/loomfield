import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from loomfield import Project  # noqa: E402


class Author(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        user = json.loads(body["messages"][-1]["content"])
        d = user["current"]
        d["tools"] = {
            "double": {
                "kind": "python",
                "file": "tools/double.py",
                "description": "Double the supplied amount.",
            }
        }
        d["steps"] = [
            {
                "id": "double_value",
                "label": "Double the amount",
                "kind": "tool",
                "tool": "double",
            }
        ]
        d["sample"] = {"amount": 9}
        proposal = {
            "project": d,
            "summary": "Generate a Python tool to double the amount.",
            "generated": {
                "double": {
                    "source": "def run(v): return v['amount'] * 2",
                    "fixtures": [{"input": {"amount": 9}, "expected": 18}],
                }
            },
        }
        reply = {
            "choices": [
                {"message": {"role": "assistant", "content": json.dumps(proposal)}}
            ]
        }
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def check(browser, url, workspace, evidence):
    page = browser.new_page(
        viewport={"width": 1440, "height": 900}, accept_downloads=True
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    expect(page.get_by_role("heading", name="Expense review")).to_be_visible()
    for size in [(1440, 900), (390, 844)]:
        page.set_viewport_size(dict(width=size[0], height=size[1]))
        expect(page.get_by_label("Instructions", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(
            path=str(
                evidence
                / ("studio-" + ("wide" if size[0] > 400 else "mobile") + ".png")
            ),
            full_page=True,
        )
    page.set_viewport_size({"width": 1440, "height": 900})
    page.get_by_role("button", name="▷ Run").click()
    expect(page.locator("pre").first).to_contain_text(
        "USD · Travel: 30.00", timeout=120000
    )
    page.get_by_text("Run trace", exact=False).click()
    expect(page.get_by_text("expense_totals · tool", exact=False)).to_be_visible()
    page.get_by_role("button", name="Design", exact=True).click()
    page.get_by_role("button", name="New project", exact=True).click()
    page.get_by_label("Project name", exact=True).fill("Executive handoff")
    page.get_by_label("Describe the job", exact=True).fill(
        "Make a tool that doubles an amount."
    )
    page.get_by_role("button", name="Create project", exact=True).click()
    expect(page.get_by_role("dialog", name="Review proposed changes")).to_be_visible(
        timeout=30000
    )
    page.get_by_role("button", name="Apply changes").click()
    expect(
        page.get_by_role("button", name="Double the amount", exact=False)
    ).to_be_visible()
    page.get_by_role("button", name="▷ Run").click()
    expect(page.locator("pre").first).to_have_text("18", timeout=60000)
    p = next(
        Project.open(x.parent)
        for x in workspace.glob("*/project.json")
        if json.loads(x.read_text())["name"] == "Executive handoff"
    )
    p.register_tool(
        "currency_conversion",
        "def run(v):\n    return round(v['amount'] * v['rate'], 2)\n",
        "Convert using the supplied rate.",
    )
    p.data["steps"] = [
        {
            "id": "convert",
            "kind": "tool",
            "tool": "currency_conversion",
            "label": "Convert currency",
        }
    ]
    p.data["sample"] = {"amount": 5, "rate": 3}
    p.save()
    page.get_by_role("navigation", name="Projects").get_by_role(
        "button", name="Executive handoff"
    ).click()
    expect(
        page.get_by_role("button", name="Convert currency", exact=False)
    ).to_be_visible()
    page.get_by_role("button", name="▷ Run").click()
    expect(page.locator("pre").first).to_have_text("15", timeout=60000)
    page.get_by_role("button", name="Source", exact=True).click()
    expect(page.locator("pre").first).to_contain_text("RunnableLambda")
    with page.expect_download() as download:
        page.get_by_role("button", name="↑ Export").click()
    filename = workspace.parent / "browser-handoff.zip"
    download.value.save_as(str(filename))
    page.locator("aside input[type=file]").set_input_files(str(filename))
    expect(
        page.get_by_role("navigation", name="Projects").get_by_role(
            "button", name="Executive handoff"
        )
    ).to_have_count(2)
    page.get_by_role("navigation", name="Projects").get_by_role(
        "button", name="Expense review", exact=True
    ).click()
    expect(page.get_by_role("heading", name="Expense review")).to_be_visible()
    selector = page.get_by_role("combobox", name="Framework")
    for backend, source in (
        ("langgraph_ts", "runtime.ts"),
        ("google_adk_go", "package main"),
    ):
        selector.select_option(backend)
        page.get_by_role("button", name="▷ Run").click()
        expect(page.locator("pre").first).to_contain_text(
            "USD · Travel: 30.00", timeout=180000
        )
        page.get_by_role("button", name="Source", exact=True).click()
        expect(page.locator("pre").first).to_contain_text(source)
    # Exercise the same account-free project through the new Studio controls.
    selector.select_option("langchain")
    page.get_by_role("button", name="Map", exact=True).click()
    tiles = page.locator(".tile")
    tiles.first.drag_to(tiles.last)
    expect(tiles.first).to_contain_text("Summarize")
    tiles.first.press("Alt+ArrowDown")
    expect(tiles.first).to_contain_text("Read expenses")
    page.get_by_role("button", name="Lab", exact=True).click()
    expect(page.get_by_text("Workflow compatible", exact=False)).to_be_visible()
    for width in (390, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(evidence / f"lab-{width}.png"), full_page=True)
    page.get_by_label("Project memory", exact=True).fill(
        "Only include submitted receipts."
    )
    page.get_by_role("button", name="Save notes").click()
    expect(page.get_by_role("button", name="Save notes")).to_be_disabled()
    page.get_by_label("Save step inputs", exact=False).check()
    page.get_by_label("Summarize · summarize").check()
    page.get_by_role("button", name="▷ Run").click()
    resume = page.get_by_role("button", name="Approve and resume")
    expect(resume).to_be_visible(timeout=90000)
    resume.click()
    expect(page.locator("pre").first).to_contain_text(
        "USD · Travel: 30.00", timeout=90000
    )
    page.get_by_role("button", name="Lab", exact=True).click()
    expect(page.get_by_label("Project memory", exact=True)).to_have_value(
        "Only include submitted receipts."
    )
    page.get_by_label("Compare with").select_option("langgraph")
    page.get_by_role("button", name="Compare outputs").click()
    expect(page.get_by_text("Passed · 1", exact=False)).to_be_visible(timeout=90000)
    page.get_by_role("button", name="Create migrated copy").click()
    expect(
        page.get_by_role("heading", name="Expense review · langgraph")
    ).to_be_visible()
    assert not errors, errors
    print(
        "Browser acceptance passed: packaged studio, mobile, native runs, generated tool proposal, fixture check, SDK changes, export and reimport."
    )


def main():
    args = argparse.ArgumentParser()
    target = args.add_mutually_exclusive_group(required=True)
    target.add_argument("--executable", type=Path)
    target.add_argument("--dist", type=Path)
    args.add_argument("--chromium", type=Path)
    args.add_argument("--evidence", type=Path)
    opts = args.parse_args()
    if opts.dist:
        if sys.platform == "darwin":
            opts.executable = opts.dist / "Loomfield.app/Contents/MacOS/Loomfield"
        else:
            opts.executable = (
                opts.dist
                / "Loomfield"
                / ("Loomfield.exe" if os.name == "nt" else "Loomfield")
            )
    server = ThreadingHTTPServer(("127.0.0.1", 0), Author)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        workspace = folder / "workspace"
        marker = folder / "ticket"
        cmd = [
            str(opts.executable.resolve()),
            "--workspace",
            str(workspace),
            "--no-browser",
        ]
        env = {
            **os.environ,
            "LOOMFIELD_LAUNCH_FILE": str(marker),
            "OPENAI_API_KEY": "test-local-only",
            "OPENAI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
        }
        proc = subprocess.Popen(
            cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        try:
            for _ in range(150):
                if marker.exists():
                    break
                time.sleep(0.1)
            with sync_playwright() as play:
                evidence = opts.evidence or folder
                evidence.mkdir(parents=True, exist_ok=True)
                browser = play.chromium.launch(
                    executable_path=str(opts.chromium) if opts.chromium else None,
                    headless=True,
                )
                try:
                    check(browser, marker.read_text(), workspace, evidence)
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(20)
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
