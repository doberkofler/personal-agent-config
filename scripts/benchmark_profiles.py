"""Observe profile delivery in memory at the boundary between OpenCode and the provider."""

from __future__ import annotations

import json
import os
import secrets
import threading
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, override

from scripts.opencode_profile import ProfileError
from scripts.rule_delivery import check_request

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# Select from the prompt independently of both the launcher's prerequisites and the scorer.
CASE_SCOPES = {
    "documentation-link": ("general",),
    "git-commit-scope": ("general",),
    "lint-fix-preserve-policy": ("lint",),
    "mui-theme-tokens": ("mui",),
    "plsql-null-behavior": ("sql",),
    "plsql-private-procedure": ("sql",),
    "react-derived-state": ("react",),
    "sql-leading-commas": ("sql",),
    "sql-left-join": ("sql",),
    "typescript-input": ("typescript",),
    "typescript-modules": ("typescript",),
    "typescript-suppression": ("typescript",),
    "unrelated-plain-edit": ("general",),
}


@dataclass
class Delivery:
    """Check all requests, including the one immediately preceding each observed change."""

    documents: dict[str, str]
    expected: tuple[str, ...]
    snapshot: Callable[[], dict[str, bytes]]
    previous: dict[str, bytes]
    allowed: tuple[str, ...]
    requests: int = 0
    edits: list[int] = field(default_factory=list)
    failures: set[str] = field(default_factory=set)
    error: str | None = None

    def observe(self, messages: object) -> None:
        """Associate changes since the preceding request with that request, never a later one."""
        current = self.snapshot()
        if current != self.previous:
            if not self.requests:
                self.error = "change before first provider request"
            self.edits.append(self.requests)
            changed = {p for p in self.previous.keys() | current.keys() if self.previous.get(p) != current.get(p)}
            if changed.difference(self.allowed):
                self.failures.add("outside-fixture-scope")
        self.previous = current
        self.requests += 1
        problems = check_request(messages, self.documents, self.expected, initial_only=True)
        if "invalid-request" in problems:
            self.error = "cannot verify provider message history"
        else:
            self.failures.update(f"request-{self.requests}:{code}" for code in problems)

    def incomplete(self, steps: int, after: dict[str, bytes]) -> str | None:
        """Reject missing requests, ambiguous ordering and changes without a following observation."""
        if self.error:
            return self.error
        if self.requests != steps or not steps:
            return "provider request count disagrees with OpenCode steps"
        if self.previous != after:
            return "unconfirmed change after final request"
        return None


def _credential(model: str) -> str:
    if model.startswith("ollama/") and model.removeprefix("ollama/") and "cloud" not in model.lower():
        return ""
    if model != "deepseek/deepseek-flash":
        msg = "profile runs support DeepSeek Flash and local Ollama models"
        raise ProfileError(msg)
    if key := os.environ.get("DEEPSEEK_API_KEY"):
        return key
    try:
        auth: object = json.loads((Path.home() / ".local/share/opencode/auth.json").read_bytes())
    except (OSError, ValueError):
        auth = None
    match auth:
        case {"deepseek": {"type": "api", "key": str(value)}} if value:
            return value
        case _:
            msg = "profile runs require a configured DeepSeek login"
            raise ProfileError(msg)


def _forward(body: bytes, credential: str) -> Iterator[bytes]:
    # Never use client-provided destinations, headers or redirects. Only this process holds the login.
    headers = {"Content-Type": "application/json"}
    connection: HTTPConnection
    if credential:
        connection = HTTPSConnection("api.deepseek.com", timeout=90)
        headers["Authorization"] = f"Bearer {credential}"
    else:
        connection = HTTPConnection("127.0.0.1", 11434, timeout=90)
    with closing(connection):
        connection.request("POST", "/v1/chat/completions", body, headers)
        with connection.getresponse() as response:
            if response.status != HTTPStatus.OK or response.headers.get_content_type() != "text/event-stream":
                msg = f"provider returned HTTP {response.status} without a valid stream"
                raise ProfileError(msg)
            yield from response


def _request(handler: BaseHTTPRequestHandler, model: str, audit: Delivery) -> bytes:
    length = int(handler.headers["Content-Length"])
    if not 0 < length <= 8 * 1024 * 1024:
        raise ValueError
    body = handler.rfile.read(length)
    data: object = json.loads(body)
    if (
        not isinstance(data, dict)
        or data.get("model") != model.split("/", 1)[1]
        or data.get("stream") is not True
        or not data.get("tools")
    ):
        raise ValueError
    audit.observe(data.get("messages"))
    return body


def _handler(model: str, token: str, audit: Delivery) -> type[BaseHTTPRequestHandler]:
    credential = _credential(model)

    class Handler(BaseHTTPRequestHandler):
        timeout: ClassVar[float | None] = 15

        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != f"Bearer {token}":
                self.send_error(403)
                return
            started = False
            try:
                body = _request(self, model, audit)
                stream = _forward(body, credential)
                first = next(stream)
                self.send_response(200)
                started = True
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(first)
                for line in stream:
                    self.wfile.write(line)
            except (OSError, HTTPException, ValueError, TypeError, StopIteration, ProfileError) as exc:
                audit.error = str(exc) if isinstance(exc, ProfileError) else "provider stream unavailable"
                if not started:
                    self.send_error(400)

    return Handler


@contextmanager
def observe_requests(home: Path, model: str, audit: Delivery) -> Iterator[dict[str, str]]:
    """Configure the disposable home with a one-session loopback endpoint and a random local token."""
    token = secrets.token_urlsafe(32)
    provider, name = model.split("/", 1)
    with HTTPServer(("127.0.0.1", 0), _handler(model, token, audit)) as server:
        settings: dict[str, object] = {"settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"}}
        if provider == "ollama":
            settings.update(
                {
                    "name": "Local Ollama",
                    "env": ["OLLAMA_API_KEY"],
                    "package": "@opencode/ai/providers/openai-compatible",
                    "models": {name: {"name": name, "capabilities": {"tools": True}}},
                }
            )
        config = {
            "update": "disable",
            "model": model,
            "providers": {provider: settings},
            "policies": [
                {"action": "provider.use", "resource": "*", "effect": "deny"},
                {"action": "provider.use", "resource": provider, "effect": "allow"},
                # Bound each trial to its one billed session and the local fixture.
                {"action": "tool.use", "resource": "subagent", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch", "effect": "deny"},
                {"action": "tool.use", "resource": "websearch", "effect": "deny"},
            ],
        }
        (home / ".config/opencode/opencode.json").write_text(json.dumps(config), encoding="utf-8")
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield {
                f"{provider.upper()}_API_KEY": token,
                "OPENCODE_DISABLE_MODELS_FETCH": "1",
                "GIT_AUTHOR_NAME": "Baseline",
                "GIT_AUTHOR_EMAIL": "baseline@example.invalid",
                "GIT_COMMITTER_NAME": "Baseline",
                "GIT_COMMITTER_EMAIL": "baseline@example.invalid",
            }
        finally:
            server.shutdown()
            thread.join()
