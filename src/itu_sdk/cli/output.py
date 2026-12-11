"""Printing and saving method results, shared by the CLI and the explorer."""

from __future__ import annotations

import base64
import dataclasses
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console

from itu_sdk.itu_helper import HelperLesson

BLOB_KEYS = {"belgeAsByteArray": ("base64 PDF", ".pdf"), "base64Fotograf": ("base64 image", ".jpg")}


def to_jsonable(data: Any) -> Any:
    """Dataclasses -> dicts (lessons also get `sessions` and `seats_left`), tuples -> lists, recursively."""
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        d = {f.name: to_jsonable(getattr(data, f.name)) for f in dataclasses.fields(data)}
        if isinstance(data, HelperLesson):
            d["sessions"] = data.sessions
            d["seats_left"] = data.seats_left
        return d
    if isinstance(data, dict):
        return {k: to_jsonable(v) for k, v in data.items()}
    if isinstance(data, (list, tuple, set)):
        return [to_jsonable(v) for v in data]
    if isinstance(data, bytes):
        return f"<{len(data)} bytes>"
    return data


def elide_blobs(data: Any, hint: str = "use --save DIR to write it to a file") -> Any:
    """Replace big base64 fields (PDFs, photos) with a short placeholder."""
    if isinstance(data, dict):
        return {
            k: (f"<{BLOB_KEYS[k][0]}, {len(v)} chars; {hint}>" if k in BLOB_KEYS and isinstance(v, str) and len(v) > 200
                else elide_blobs(v, hint))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [elide_blobs(v, hint) for v in data]
    return data


def save_result(name: str, data: Any, folder: Path) -> list[Path]:
    """Write `data` as JSON into `folder`, plus any base64 PDF/image it contains as its own file."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    base = folder / f"{_safe(name)}_{stamp}"
    written = []
    if isinstance(data, dict):
        for key, (_, suffix) in BLOB_KEYS.items():
            if isinstance(data.get(key), str) and data[key]:
                path = base.with_suffix(suffix)
                path.write_bytes(base64.b64decode(data[key]))
                written.append(path)
    path = base.with_suffix(".json")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    written.insert(0, path)
    return written


def save_download(filename: str, content: bytes, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / Path(filename).name
    target.write_bytes(content)
    return target


def print_json(data: Any) -> None:
    """Plain JSON to stdout, for scripts and agents."""
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def show(console: Console, data: Any) -> None:
    """Pretty output for people."""
    if isinstance(data, (dict, list)):
        console.print_json(json.dumps(data, ensure_ascii=False, default=str))
        if isinstance(data, dict):
            sizes = [f"{k}: {len(v)} items" for k, v in data.items() if isinstance(v, list)]
            if sizes:
                console.print(f"[dim]{' · '.join(sizes)}[/]")
        else:
            console.print(f"[dim]{len(data)} items[/]")
    elif data is None:
        console.print("[dim]No result (null).[/]")
    else:
        console.print(data)


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", name).strip("_") or "result"
