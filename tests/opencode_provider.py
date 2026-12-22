"""Drive the installed OpenCode binary with scripted tool calls on the loopback interface.

The local integration check supplies every response. Never forward a prompt, load a
provider login, or expose the project's environment to OpenCode.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING, override

from scripts.benchmark_sessions import LiveError, _command_env
from scripts.opencode_profile import profile_directory

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type Call = tuple[str, dict[str, str]]
type Respond = Callable[[object], list[Call]]


def _chunks(calls: list[Call], *, model: str = "scripted") -> bytes:
    deltas: list[dict[str, object]] = [{"role": "assistant", "content": "" if calls else "Done."}]
    for index, (name, arguments) in enumerate(calls):
        call = {
            "index": index,
            "id": f"call_{secrets.token_hex(8)}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }
        deltas.append({"tool_calls": [call]})
    lines: list[str] = []
    for delta in [*deltas, {}]:
        chunk: dict[str, object] = {
            "id": "chatcmpl-scripted",
            "object": "chat.completion.chunk",
            "model": model,
            "choices": [
                {"index": 0, "delta": delta, "finish_reason": None if delta else "tool_calls" if calls else "stop"}
            ],
        }
        if not delta:
            chunk["usage"] = {
                "completion_tokens": 20,
                "completion_tokens_details": {"reasoning_tokens": 4},
                "prompt_tokens": 11000,
                "prompt_cache_hit_tokens": 4000,
                "prompt_cache_miss_tokens": 7000,
                "total_tokens": 11020,
            }
        lines.append(f"data: {json.dumps(chunk)}\n\n")
    return ("".join(lines) + "data: [DONE]\n\n").encode()


def _handler(respond: Respond, errors: list[Exception], token: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != f"Bearer {token}":
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls = respond(body.get("messages")) if body.get("tools") and not errors else []
            except Exception as exc:  # noqa: BLE001 - Propagate test failures to the calling thread.
                errors.append(exc)
                calls = []
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(_chunks(calls))

    return Handler


def run_script(
    home: Path, project: Path, respond: Respond, *, patch: bool = False, scopes: tuple[str, ...] | None = None
) -> None:
    """Run a bounded private session in a disposable home without auto-approval."""
    # This local alias makes OpenCode expose the patch tool instead of edit/write.
    model = "gpt-5.3-codex" if patch else "scripted"
    errors: list[Exception] = []
    token = secrets.token_hex(12)
    with HTTPServer(("127.0.0.1", 0), _handler(respond, errors, token)) as server, ExitStack() as stack:
        config = {
            "update": "disable",
            "model": f"probe/{model}",
            "providers": {
                "probe": {
                    "name": "Local script",
                    "package": "@opencode/ai/providers/openai-compatible",
                    "env": ["LOCAL_TEST_TOKEN"],
                    "settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"},
                    "models": {model: {"name": "Script", "capabilities": {"tools": True}}},
                },
            },
            "policies": [
                {"action": "provider.use", "resource": "*", "effect": "deny"},
                {"action": "provider.use", "resource": "probe", "effect": "allow"},
            ],
        }
        installed = home / ".config/opencode"
        (installed / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
        temp = home / "tmp"
        temp.mkdir(exist_ok=True)
        env = _command_env(
            home,
            include_provider_env=False,
            extra={
                "TMPDIR": str(temp),
                "LOCAL_TEST_TOKEN": token,
                "OPENCODE_DISABLE_MODELS_FETCH": "1",
                "NO_PROXY": "127.0.0.1,localhost",
                "HTTP_PROXY": "http://127.0.0.1:1",
                "HTTPS_PROXY": "http://127.0.0.1:1",
            },
        )
        if scopes is not None:
            profile = stack.enter_context(profile_directory(installed, scopes))
            env["OPENCODE_CONFIG_DIR"] = str(profile)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            result = subprocess.run(  # noqa: S603 - Fixed arguments in a disposable fixture.
                [  # noqa: S607 - Verify the installed OpenCode on PATH.
                    "opencode",
                    "run",
                    "--standalone",
                    "--format",
                    "json",
                    "--model",
                    f"probe/{model}",
                    "--archived",
                    "--title",
                    "Delivery check",
                    "Make the fixture change.",
                ],
                cwd=project,
                env=env,
                capture_output=True,
                timeout=30,
                check=False,
            )
        finally:
            server.shutdown()
            thread.join()
    if errors:
        raise errors[0]
    if result.returncode:
        msg = f"scripted OpenCode run failed with exit {result.returncode}"
        raise LiveError(msg)
