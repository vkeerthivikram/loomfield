"""Portable provider access. Secrets live in the environment or local keychain."""

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


def secret(name):
    value = os.environ.get(name)
    if value:
        return value
    try:
        import keyring

        return keyring.get_password("Loomfield", name)
    except Exception:
        return None


def require(name):
    value = secret(name)
    if not value:
        raise ValueError(
            f"Connect {name} in Connections or set it in your environment."
        )
    return value


def json_http(url, body, headers, method="POST"):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    req = urllib.request.Request(
        url,
        method=method,
        headers=headers,
        data=None if body is None else json.dumps(body).encode(),
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=90) as r:
            data = r.read(4_000_001)
            if len(data) > 4_000_000:
                raise ValueError("Response exceeded 4 MB")
            if not data:
                return None
            return json.loads(data)
    except urllib.error.HTTPError as e:
        raise ValueError(
            f"Request returned HTTP {e.code}. Check the endpoint, model and connection."
        ) from e


def assistant(provider, prompt, model=""):
    executable = shutil.which(provider)
    if not executable:
        raise ValueError(f"Install and connect the {provider} CLI on this machine.")
    with tempfile.TemporaryDirectory() as tmp:
        env = os.environ.copy()
        stdin = prompt
        if provider == "codex":
            result = Path(tmp) / "reply.txt"
            args = [
                "exec",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--output-last-message",
                str(result),
            ]
            if model:
                args += ["-m", model]
            args += ["-"]
        elif provider == "claude":
            key = secret("ANTHROPIC_API_KEY")
            if key:
                env["ANTHROPIC_API_KEY"] = key
            elif env.get("CLAUDE_CODE_USE_BEDROCK") != "1":
                raise ValueError(
                    "Connect an Anthropic API key or configure Claude Code for Bedrock."
                )
            env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
            args = [
                "-p",
                "--tools",
                "",
                "--strict-mcp-config",
                "--mcp-config",
                '{"mcpServers":{}}',
                "--no-session-persistence",
            ]
            if model:
                args += ["--model", model]
        elif provider == "copilot":
            args = ["-p", prompt, "--silent", "--no-ask-user", "--deny-tool=*"]
            if model:
                args += ["--model", model]
            stdin = ""
        else:
            raise ValueError("Unknown assistant")
        proc = subprocess.run(
            [executable, *args],
            cwd=tmp,
            env=env,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=180,
        )
        if proc.returncode:
            raise ValueError(
                f"{provider} failed (exit {proc.returncode}). Check its installation and sign-in."
            )
        return result.read_text() if provider == "codex" else proc.stdout.strip()


def complete(config, system, user):
    provider = config["provider"]
    model = config.get("model", "")
    if provider in {"codex", "copilot", "claude"}:
        return assistant(provider, system + "\n\n" + user, model)
    if not model:
        raise ValueError("Choose a model ID in Connections.")
    if provider == "openai":
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip(
            "/"
        )
        data = json_http(
            base + "/chat/completions",
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            {
                "Authorization": "Bearer " + require("OPENAI_API_KEY"),
                "Content-Type": "application/json",
            },
        )
        return data["choices"][0]["message"]["content"]
    if provider == "anthropic":
        data = json_http(
            "https://api.anthropic.com/v1/messages",
            {
                "model": model,
                "max_tokens": 8192,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            {
                "x-api-key": require("ANTHROPIC_API_KEY"),
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
        )
        return "".join(x["text"] for x in data["content"] if x["type"] == "text")
    if provider == "bedrock":
        import boto3

        client = boto3.Session(
            profile_name=config.get("profile") or None,
            region_name=config.get("region") or None,
        ).client("bedrock-runtime")
        reply = client.converse(
            modelId=model,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user}]}],
        )
        return "".join(
            x["text"] for x in reply["output"]["message"]["content"] if "text" in x
        )
    raise ValueError("Unknown provider")
