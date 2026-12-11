"""
The `@endpoint` marker.

Every public API method of a site client is tagged with `@endpoint(group, ...)`. The tag doesn't change
the method; it only lets `itu_sdk.registry` find it, so the CLI, the interactive explorer and the
generated agent-skill docs all list exactly the same methods.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, TypeVar

F = TypeVar("F", bound=Callable)

ATTR = "__itu_endpoint__"


@dataclass(frozen=True)
class EndpointInfo:
    group: str                      # e.g. "Profile & account"
    write: bool = False             # changes something on ITU's side (needs explicit confirmation)
    path: str | None = None         # HTTP path / page / data file, for docs (default: from the docstring)
    aliases: tuple[str, ...] = field(default_factory=tuple)  # extra CLI names, e.g. "get_user_info"


def endpoint(group: str, *, write: bool = False, path: str | None = None, aliases: tuple[str, ...] = ()) -> Callable[[F], F]:
    def mark(fn: F) -> F:
        setattr(fn, ATTR, EndpointInfo(group=group, write=write, path=path, aliases=tuple(aliases)))
        return fn
    return mark
