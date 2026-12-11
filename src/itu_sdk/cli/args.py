"""Turn `itu <service> <method> [args...]` tokens into keyword arguments for the method."""

from __future__ import annotations

import json
import types
import typing
from typing import Any

from itu_sdk.registry import Method, Param, normalize

_TRUE = {"true", "yes", "y", "1", "on"}
_FALSE = {"false", "no", "n", "0", "off"}


class UsageError(Exception):
    """Bad command line: wrong method, argument or value."""


def parse_call(method: Method, tokens: list[str]) -> dict[str, Any]:
    """
    Map CLI tokens to the method's parameters.

        positional values fill parameters in signature order:  itu kepler get_letter_grades 12
        --name value / --name=value (any of kebab, snake or camelCase): --semester-id 12
        boolean flags: --available-only, --no-class-files, --primary=false
        list parameters: --add 21345,21346  or  --add 21345 --add 21346
    """
    by_name = {p.name: p for p in method.params}
    raw: dict[str, list[str]] = {}
    positional: list[str] = []

    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.startswith("--") and len(token) > 2:
            key, eq, value = token[2:].partition("=")
            name = normalize(key)
            negated = False
            if name not in by_name and name.startswith("no_") and name[3:] in by_name:
                name, negated = name[3:], True
            param = by_name.get(name)
            if param is None:
                raise UsageError(f"{method.name} has no parameter --{key}. Parameters: {_param_list(method)}")
            if _is_bool(param):
                if eq:
                    value = str(not _parse_bool(param, value)) if negated else value
                else:
                    value = "false" if negated else "true"
            elif not eq:
                i += 1
                if i >= len(tokens):
                    raise UsageError(f"--{key} needs a value.")
                value = tokens[i]
            raw.setdefault(name, []).append(value)
        else:
            positional.append(token)
        i += 1

    free = [p for p in method.params if p.name not in raw]
    if len(positional) > len(free):
        raise UsageError(f"Too many arguments for {method.name}. Parameters: {_param_list(method)}")
    for param, value in zip(free, positional):
        raw[param.name] = [value]

    return {name: coerce(by_name[name], values) for name, values in raw.items()}


def missing_required(method: Method, kwargs: dict) -> list[Param]:
    return [p for p in method.params if p.required and p.name not in kwargs]


def coerce(param: Param, values: list[str]) -> Any:
    """Convert CLI strings to the parameter's annotated type."""
    options, optional = _unwrap(param.type)
    if optional and len(values) == 1 and values[0].strip().lower() in ("none", "null", "all"):
        return None
    for t in options:
        if typing.get_origin(t) in (list, tuple, set):
            return [item.strip() for v in values for item in v.split(",") if item.strip()]
    value = values[-1]
    for t in options:
        try:
            if t is bool:
                return _parse_bool(param, value)
            if t is int:
                return int(value)
            if t is float:
                return float(value.replace(",", "."))
        except ValueError:
            continue
        if t is str:
            return value
        if t is dict or typing.get_origin(t) is dict:
            return _json(param, value)
    if str in options:
        return value
    if any(t is Any for t in options):
        return _json(param, value) if value.strip()[:1] in ("{", "[") else value
    raise UsageError(f"{param.cli_name}: {value!r} is not a valid {param.annotation or 'value'}.")


def describe_type(param: Param) -> str:
    options, _ = _unwrap(param.type)
    names = []
    for t in options:
        if typing.get_origin(t) in (list, tuple, set):
            names.append("list (comma-separated)")
        elif t is Any:
            names.append("str")
        else:
            names.append(getattr(t, "__name__", str(t)))
    return " | ".join(dict.fromkeys(names)) or "str"


# ----------------------------------------------------------------- helpers

def _unwrap(tp: Any) -> tuple[list[Any], bool]:
    """`int | None` -> ([int], True)."""
    if typing.get_origin(tp) in (typing.Union, types.UnionType):
        args = typing.get_args(tp)
        return [a for a in args if a is not type(None)], type(None) in args
    return [tp], False


def _is_bool(param: Param) -> bool:
    return bool in _unwrap(param.type)[0]


def _parse_bool(param: Param, value: str) -> bool:
    v = value.strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    raise UsageError(f"{param.cli_name}: expected true/false, got {value!r}.")


def _json(param: Param, value: str) -> Any:
    try:
        return json.loads(value)
    except ValueError:
        raise UsageError(f"{param.cli_name}: expected JSON, got {value!r}.") from None


def _param_list(method: Method) -> str:
    return ", ".join(p.cli_name for p in method.params) or "(none)"
