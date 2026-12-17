"""
Choosing an identity (major) for accounts that have several.

Students who changed major (or have a double major) get Kepler's "Kimlik Seçim" page after logging in, with one
card per student record. Interactive commands ask which one to use and remember it (config.json `student_no`);
`itu identity <student no>` sets it without logging in; scripts and agents get IdentityChoiceRequired with the list.
"""

from __future__ import annotations

import sys
from typing import Callable, TypeVar

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.prompt import Prompt
from rich.table import Table

from itu_sdk.errors import IdentityChoiceRequired, NotLoggedInError
from itu_sdk.session import Identity

T = TypeVar("T")


def can_ask(json_mode: bool) -> bool:
    """Only ask on a real terminal, never in --json mode (agents and scripts get an error to act on)."""
    try:
        return not json_mode and sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def identity_table(identities: list[Identity] | list[dict], selected: str | None = None) -> Table:
    table = Table(box=box.ROUNDED, header_style="bold")
    for col in ("#", "Programme (Bölüm)", "Level", "Student no", "Status"):
        table.add_column(col)
    for n, i in enumerate(identities, 1):
        d = i.to_dict() if isinstance(i, Identity) else i
        mark = " [green]✓[/]" if selected and d.get("student_no") == selected else ""
        status = escape(d.get("status") or "")
        table.add_row(str(n), escape(d.get("programme") or d.get("role") or ""), escape(d.get("level") or ""),
                      escape(d.get("student_no") or "") + mark,
                      f"[green]{status}[/]" if d.get("active") else f"[dim]{status}[/]")
    return table


def ask_identity(console: Console, identities: list[Identity]) -> Identity:
    """Show the identities and ask which one to use. The default is the only active one, if there is one."""
    console.print("\n[bold]This ITU account has several identities (majors).[/] Which one do you want to use?")
    console.print(identity_table(identities))
    active = [n for n, i in enumerate(identities, 1) if i.active]
    default = str(active[0]) if len(active) == 1 else None
    choices = [str(n) for n in range(1, len(identities) + 1)]
    answer = Prompt.ask("Identity #", choices=choices, default=default, console=console)
    return identities[int(answer) - 1]


def with_identity_choice(sdk, action: Callable[[], T], console: Console, interactive: bool) -> T:
    """
    Run `action` (anything that may log in). If Kepler asks for an identity and nobody chose one yet,
    ask on the terminal, then run it again with that choice and remember it for next time.
    Non-interactive callers get the IdentityChoiceRequired error.
    """
    from itu_sdk.auth import store

    try:
        result = action()
    except IdentityChoiceRequired as e:
        if not interactive or not e.identities:
            raise
        chosen = ask_identity(console, e.identities)
        sdk.session.student_no = chosen.student_no
        result = action()
    if sdk.session.identities:  # Kepler asked during this run: remember the choice and the options
        try:
            store.save_identity(sdk.session.student_no, [i.to_dict() for i in sdk.session.identities])
        except NotLoggedInError:  # credentials come from env vars: there is no config to save to
            pass
    return result
