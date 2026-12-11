"""Validation and resolution helpers for cross-host workspace paths."""

import json
import posixpath
import re


def parse_path_mappings(raw) -> dict[str, str]:
    if raw in (None, ""):
        return {}
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"path_mappings must be valid JSON: {exc}") from exc
    else:
        value = raw
    if not isinstance(value, dict):
        raise ValueError("path_mappings must be a JSON object")

    result = {}
    for source, target in value.items():
        if not isinstance(source, str) or not isinstance(target, str):
            raise ValueError("path_mappings keys and values must be strings")
        if not source.startswith("/") or not target.startswith("/"):
            raise ValueError("path_mappings entries must use absolute paths")
        source = posixpath.normpath(source)
        target = posixpath.normpath(target)
        if source == "/":
            raise ValueError("mapping the filesystem root is not allowed")
        result[source] = target
    return result


def serialize_path_mappings(raw) -> str:
    return json.dumps(parse_path_mappings(raw), sort_keys=True, separators=(",", ":"))


def resolve_server_path(server, path: str) -> str:
    try:
        mappings = parse_path_mappings(getattr(server, "path_mappings", "{}"))
    except ValueError:
        return path
    matches = [
        (source, target)
        for source, target in mappings.items()
        if path == source or path.startswith(source + "/")
    ]
    if not matches:
        return path
    source, target = max(matches, key=lambda item: len(item[0]))
    return target + path[len(source):]


def resolve_server_command(server, command: str) -> str:
    """Translate configured absolute path prefixes inside a shell command.

    Mappings are administrator-controlled and replacements require a path
    boundary, so `/shared` does not alter unrelated tokens such as `/sharedackup`.
    """
    try:
        mappings = parse_path_mappings(getattr(server, "path_mappings", "{}"))
    except ValueError:
        return command
    result = command
    for source, target in sorted(mappings.items(), key=lambda item: len(item[0]), reverse=True):
        pattern = rf"(?<![A-Za-z0-9_.-]){re.escape(source)}(?=/|$)"
        result = re.sub(pattern, lambda _match, replacement=target: replacement, result)
    return result
