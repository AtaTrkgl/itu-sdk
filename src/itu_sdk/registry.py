"""
Catalog of every API method, built from the `@endpoint` tags on the site clients.

The `itu` CLI, the interactive explorer and the agent-skill docs all read this, so a new method
only needs `@endpoint(...)` on it to show up everywhere.

    from itu_sdk import registry
    registry.services()                     # {"kepler": [Method, ...], "ninova": [...], "helper": [...]}
    registry.find("kepler", "getPersonalInfo")
"""

from __future__ import annotations

import difflib
import inspect
import re
import typing
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Callable

from itu_sdk._endpoint import ATTR, EndpointInfo
from itu_sdk.itu_helper import ItuHelper
from itu_sdk.sites.kepler import KeplerAPI
from itu_sdk.sites.ninova import NinovaAPI
from itu_sdk.sites.portal import PortalAPI
from itu_sdk.sites.yardim import YardimAPI

if TYPE_CHECKING:
    from itu_sdk.client import ItuSDK

SERVICES: dict[str, tuple[type, str]] = {
    "kepler": (KeplerAPI, "Kepler / OBS student system (obs.itu.edu.tr): profile, grades, schedule, exams, registration, documents"),
    "ninova": (NinovaAPI, "Ninova course site (ninova.itu.edu.tr): courses, announcements, assignments, files, grades"),
    "portal": (PortalAPI, "ITU Portal (portal.itu.edu.tr): cafeteria menu, campus card balance and transactions, notifications, internet quota, dormitory, scholarships, internships, parking"),
    "yardim": (YardimAPI, "ITU Yardım help desk (yardim.itu.edu.tr): search FAQs of every unit, read your help tickets, open or answer tickets"),
    "helper": (ItuHelper, "ITU Helper public data (no login): course catalog, prerequisites, course plans, this term's CRNs, buildings, programmes"),
}


@dataclass
class Param:
    name: str
    annotation: str          # as written, e.g. "int", "str | None", "list[str] | None"
    type: Any                # resolved type hint (may be a Union)
    default: Any = inspect.Parameter.empty

    @property
    def required(self) -> bool:
        return self.default is inspect.Parameter.empty

    @property
    def cli_name(self) -> str:
        return "--" + self.name.replace("_", "-")


@dataclass
class Method:
    service: str
    name: str
    group: str
    params: list[Param]
    summary: str
    doc: str
    path: str
    write: bool
    returns: str
    aliases: tuple[str, ...] = field(default_factory=tuple)

    @property
    def cli_name(self) -> str:
        return self.name

    def bind(self, client: Any) -> Callable:
        return getattr(client, self.name)


def client_for(sdk: ItuSDK, service: str) -> Any:
    if service == "helper":
        return sdk.helper
    return sdk.site(service)


@lru_cache(maxsize=None)
def services() -> dict[str, list[Method]]:
    return {name: _collect(name, cls) for name, (cls, _) in SERVICES.items()}


def all_methods() -> list[Method]:
    return [m for methods in services().values() for m in methods]


def groups(service: str) -> dict[str, list[Method]]:
    out: dict[str, list[Method]] = {}
    for m in services()[service]:
        out.setdefault(m.group, []).append(m)
    return out


# ------------------------------------------------------------------ lookup

def normalize(name: str) -> str:
    """'getPersonalInfo' / 'get-personal-info' / 'GET_PERSONAL_INFO' -> 'get_personal_info'."""
    name = name.strip().replace("-", "_")
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return name.lower()


def find_service(name: str) -> str | None:
    key = normalize(name)
    aliases = {"obs": "kepler", "itu_helper": "helper", "ituhelper": "helper"}
    key = aliases.get(key, key)
    return key if key in SERVICES else None


def find(service: str, name: str) -> Method | None:
    key = normalize(name)
    for m in services()[service]:
        if key == m.name or key in m.aliases:
            return m
    return None


def suggest(service: str, name: str, n: int = 3) -> list[str]:
    names = [m.name for m in services()[service]] + [a for m in services()[service] for a in m.aliases]
    return difflib.get_close_matches(normalize(name), names, n=n, cutoff=0.5)


# ----------------------------------------------------------------- building

def _collect(service: str, cls: type) -> list[Method]:
    methods = []
    for name, member in cls.__dict__.items():
        info: EndpointInfo | None = getattr(member, ATTR, None)
        if info is None:
            continue
        methods.append(_describe(service, name, member, info))
    return methods


def _describe(service: str, name: str, fn: Callable, info: EndpointInfo) -> Method:
    doc = inspect.getdoc(fn) or ""
    sig = inspect.signature(fn)
    try:
        hints = typing.get_type_hints(fn)
    except Exception:
        hints = {}
    params = [
        Param(name=p.name, annotation=_annotation_text(p.annotation), type=hints.get(p.name, Any), default=p.default)
        for p in sig.parameters.values() if p.name != "self"
    ]
    match = re.search(r"`((?:GET|POST) [^`]+)`", doc)
    path = info.path or (match.group(1) if match else "")
    summary = doc[: match.start()] if match and match.start() > 0 else doc.split("\n\n")[0]
    summary = " ".join(summary.split()).rstrip(". ") + "." if summary.strip() else ""
    return Method(
        service=service, name=name, group=info.group, params=params, summary=summary, doc=doc,
        path=path, write=info.write, returns=_annotation_text(sig.return_annotation), aliases=info.aliases,
    )


def _annotation_text(annotation: Any) -> str:
    if annotation is inspect.Parameter.empty or annotation is inspect.Signature.empty:
        return ""
    return annotation if isinstance(annotation, str) else getattr(annotation, "__name__", str(annotation))
