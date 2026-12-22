"""Verify rule delivery in the single provider request that prompted a change."""

import json
import re
from collections.abc import Iterator

_GENERAL = "general-guidelines.md"
type _Source = tuple[str | None, str]  # None for system, filename for read/skill, empty for other text.


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list) or not content:
        raise TypeError
    if not all(isinstance(part, dict) and part.get("type") == "text" for part in content):
        raise ValueError
    return "".join(part["text"] for part in content)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _call(call: object) -> tuple[str, str, str]:
    match call:
        case {"type": "function", "id": str(key), "function": {"name": str(tool), "arguments": str(raw)}} if key:
            args: object = json.loads(raw, object_pairs_hook=_unique_keys)
        case _:
            raise ValueError
    if not isinstance(args, dict) or not tool:
        raise ValueError
    if tool not in ("read", "skill"):
        return key, tool, ""
    target = args["id" if tool == "skill" else "path"]
    if not isinstance(target, str) or not target:
        raise ValueError
    return key, tool, target


def _result(tool: str, target: str, text: str, *, initial_only: bool) -> tuple[str, str]:
    if initial_only:
        # A directory listing, partial read or tool error can follow the initial instructions.
        # None may supply a standard. Still detect copies in numbered read results.
        return "", re.sub(r"(?m)^\d+: ?", "", text) if tool == "read" else text
    return _tool_document(tool, target, text)


def _tool_document(tool: str, target: str, text: str) -> tuple[str, str]:
    if tool == "skill":
        start = f'<skill_content name="{target}">\n# Skill: {target}\n\n'
        if not text.startswith(start) or not text.endswith("\n</skill_content>"):
            raise ValueError
        body = text.removeprefix(start).removesuffix("\n</skill_content>")
        return f"{target}.md", body.partition("\n\nBase directory for this skill:")[0]
    if tool != "read":
        return "", text
    header, _, text = text.partition("\n")
    lines = text.splitlines()
    if header != f"Read file {target}, lines 1-{len(lines)}":
        raise ValueError
    if lines and re.match(r"\d+:", lines[0]):
        if any(not line.startswith(f"{i}:") for i, line in enumerate(lines, 1)):
            raise ValueError
        text = "\n".join(line.partition(":")[2].removeprefix(" ") for line in lines)
    return target.rsplit("/", 1)[-1], text


def _sources(messages: object, *, initial_only: bool) -> Iterator[_Source]:
    if not isinstance(messages, list):
        raise TypeError
    pending: dict[str, tuple[str, str]] = {}
    seen: set[str] = set()
    for message in messages:
        match message:
            case {"role": "tool", "tool_call_id": str(key), "content": raw, **extra}:
                tool, target = pending.pop(key)
                if extra and extra != {"name": tool}:
                    raise ValueError
                yield _result(tool, target, _text(raw).rstrip("\n"), initial_only=initial_only)
            case {"role": "assistant", "tool_calls": list(calls)} if calls and not pending:
                raw = message.get("content")
                yield "", _text("" if raw is None else raw)
                for call in calls:
                    key, tool, target = _call(call)
                    if key in seen:
                        raise ValueError
                    seen.add(key)
                    pending[key] = tool, target
            case {"role": "system" | "user" | "assistant" as role, "content": raw} if (
                not pending and "tool_calls" not in message
            ):
                yield None if role == "system" else "", _text(raw)
            case _:
                raise ValueError
    if pending:
        raise ValueError


def _check(name: str, body: str, sources: tuple[_Source, ...], *, required: bool) -> str:
    heading = body.partition("\n")[0]
    count = 0
    for source, text in sources:
        copies = text.count(body)
        count += copies
        if count > 1:
            return f"duplicate:{name}"
        if source == name and text != body:
            return f"altered:{name}"
        headings = sum(line.strip() == heading for line in text.splitlines())
        if copies != headings or (copies and f"\n{body}\n" not in f"\n{text}\n"):
            return f"altered:{name}"
        if copies and source is not None and (source != name or name == _GENERAL):
            return f"untrusted:{name}"
    if bool(count) != required:
        return f"missing:{name}" if required else f"unexpected:{name}"
    return ""


def check_request(
    messages: object, documents: dict[str, str], expected: tuple[str, ...], *, initial_only: bool = False
) -> tuple[str, ...]:
    """Return sanitized failures; never combine evidence from different requests."""
    control = initial_only and not expected
    if (
        (not control and _GENERAL not in expected)
        or len(set(expected)) != len(expected)
        or not set(expected) <= documents.keys()
    ):
        return ("invalid-expectations",)
    headings = {name: body.partition("\n")[0] for name, body in documents.items()}
    if any(not re.fullmatch(r"[a-z0-9-]+\.md", name) or not h.startswith("# ") for name, h in headings.items()):
        return ("invalid-documents",)
    if len(set(headings.values())) != len(documents):
        return ("ambiguous-headings",)
    try:
        sources = tuple(_sources(messages, initial_only=initial_only))
    except (KeyError, TypeError, ValueError, RecursionError):
        return ("invalid-request",)
    errors = (_check(name, body.rstrip("\n"), sources, required=name in expected) for name, body in documents.items())
    return tuple(error for error in errors if error)
