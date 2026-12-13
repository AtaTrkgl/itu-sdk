"""The intro logo shown by the interactive explorer and `itu --help`."""

from __future__ import annotations

from rich.console import Console, Group
from rich.text import Text

LOGO = r"""
  _____ _______ _    _    _____ _____  _  __
 |_   _|__   __| |  | |  / ____|  __ \| |/ /
   | |    | |  | |  | | | (___ | |  | | ' /
   | |    | |  | |  | |  \___ \| |  | |  <
  _| |_   | |  | |__| |  ____) | |__| | . \
 |_____|  |_|   \____/  |_____/|_____/|_|\_\
""".strip("\n").splitlines()

# Top to bottom: ITU navy to a light sky blue.
GRADIENT = ["#1f4e9c", "#2563b8", "#2f7bd0", "#3d93e0", "#56abec", "#78c2f5"]


def banner(version: str, subtitle: str = "Istanbul Technical University from the command line") -> Group:
    lines = [Text(line, style=f"bold {GRADIENT[i % len(GRADIENT)]}") for i, line in enumerate(LOGO)]
    tagline = Text.assemble(("  " + subtitle, "dim"), ("  ·  ", "dim"), (f"v{version}", "dim cyan"))
    return Group(Text(""), *lines, Text(""), tagline, Text(""))


def print_banner(console: Console, version: str, subtitle: str | None = None) -> None:
    """Print the logo. Skipped when output isn't a terminal (pipes, agents), so it never pollutes results."""
    if not console.is_terminal:
        return
    console.print(banner(version, subtitle) if subtitle else banner(version), highlight=False)
