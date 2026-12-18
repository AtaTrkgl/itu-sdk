"""
The `itu` command.

    itu                                   interactive explorer
    itu login [username] [password]      save credentials (password goes to the OS keyring)
    itu logout | itu whoami
    itu list [service]                    methods and their parameters (add --json for a machine-readable catalog)
    itu <service> <method> [args...]      call a method, e.g. `itu kepler getPersonalInfo --json`
    itu <service> <method> --help         a method's parameters and documentation
    itu skills install|path|show          agent skills for Claude, Codex/GPT and Gemini
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from itu_sdk import __version__, registry
from itu_sdk.cli import output
from itu_sdk.cli.args import UsageError, describe_type, missing_required, parse_call
from itu_sdk.cli.identity import can_ask, identity_table, with_identity_choice
from itu_sdk.cli.defaults import AUTO_PARAMS, Defaults
from itu_sdk.errors import (
    IdentityChoiceRequired, ITULoginError, ItuError, KeplerAPIError, NinovaAPIError, NotLoggedInError,
    PortalAPIError, YardimAPIError,
)

EXIT_OK, EXIT_API, EXIT_USAGE, EXIT_AUTH = 0, 1, 2, 3

console = Console()
err = Console(stderr=True)

USAGE = """[bold]itu[/] — Istanbul Technical University from the command line ([dim]v{version}[/])

[bold]Usage[/]
  [cyan]itu[/]                                  interactive explorer
  [cyan]itu login[/] \\[username] \\[password]      save your ITU login (password stored in the OS keyring)
  [cyan]itu logout[/] | [cyan]itu whoami[/]
  [cyan]itu identity[/] \\[student-no]            pick the major to use, for accounts with several (changed major)
  [cyan]itu list[/] \\[service]                   list methods ([cyan]--json[/] for a machine-readable catalog)
  [cyan]itu[/] <service> <method> \\[args]        call a method
  [cyan]itu[/] <service> <method> [cyan]--help[/]        show a method's parameters
  [cyan]itu setup[/]                            add the `itu` folder to PATH (run as `python -m itu_sdk setup`)
  [cyan]itu skills install[/] \\[--target claude|codex|gemini|all|DIR] \\[--project]

[bold]Services[/]
{services}

[bold]Examples[/]
  itu kepler getPersonalInfo
  itu kepler get_letter_grades              [dim]# semester_id defaults to the current semester[/]
  itu kepler get-term-grades --class-id 123456
  itu ninova get_assignments "BLG 101E" --json
  itu portal get_food_menu --meal dinner
  itu yardim search_faq "öğrenci belgesi"
  itu helper search_lessons --course BLG --day tuesday --available-only

[bold]Options[/] (any position)
  --json          raw JSON on stdout (for scripts and AI agents)
  --save [DIR]    also write the result to a file (PDFs decoded); default folder: Downloads
  --full          keep base64 blobs (PDFs, photos) in the output
  -y, --yes       confirm a method that changes data (course registration, contacts)
  -v, --verbose   debug logging
"""


@dataclass
class Options:
    json: bool = False
    save: Path | None = None
    full: bool = False
    yes: bool = False
    verbose: bool = False
    help: bool = False
    save_requested: bool = False   # --save given, with or without a folder


def split_options(argv: list[str]) -> tuple[Options, list[str]]:
    opts, rest = Options(), []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--json":
            opts.json = True
        elif a in ("-y", "--yes"):
            opts.yes = True
        elif a == "--full":
            opts.full = True
        elif a in ("-v", "--verbose"):
            opts.verbose = True
        elif a in ("-h", "--help"):
            opts.help = True
        elif a == "--save" or a.startswith("--save="):
            # `--save` alone uses the Downloads folder; `--save DIR` / `--save=DIR` a folder of your choice.
            opts.save_requested = True
            if "=" in a:
                opts.save = Path(a.split("=", 1)[1]).expanduser()
            elif i + 1 < len(argv) and not argv[i + 1].startswith("-") and _looks_like_folder(argv[i + 1]):
                i += 1
                opts.save = Path(argv[i]).expanduser()
        elif a == "--":
            rest.extend(argv[i + 1:])
            break
        else:
            rest.append(a)
        i += 1
    return opts, rest


def _looks_like_folder(token: str) -> bool:
    """`--save out` vs `--save BLG101E`: treat the next token as a folder only if it looks like a path."""
    return any(ch in token for ch in "/\\~.:") or Path(token).is_dir()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _utf8_stdio()
    try:
        opts, args = split_options(argv)
    except UsageError as e:
        err.print(f"[red]{escape(str(e))}[/]")
        return EXIT_USAGE
    _setup_logging(opts.verbose)

    try:
        return dispatch(opts, args)
    except UsageError as e:
        return _fail(opts, "usage", str(e), EXIT_USAGE)
    except NotLoggedInError as e:
        return _fail(opts, "not_logged_in", str(e), EXIT_AUTH)
    except IdentityChoiceRequired as e:
        return _fail(opts, "identity_choice_required", str(e), EXIT_AUTH,
                     identities=[i.to_dict() for i in e.identities] or None,
                     fix="Ask the user which major to use, then run: itu identity <student_no>")
    except ITULoginError as e:
        return _fail(opts, "login_failed", str(e), EXIT_AUTH)
    except KeplerAPIError as e:
        return _fail(opts, "kepler_error", str(e), EXIT_API, status_code=e.status_code, body=e.body)
    except NinovaAPIError as e:
        return _fail(opts, "ninova_error", str(e), EXIT_API, status_code=e.status_code)
    except PortalAPIError as e:
        return _fail(opts, "portal_error", str(e), EXIT_API, status_code=e.status_code)
    except YardimAPIError as e:
        return _fail(opts, "yardim_error", str(e), EXIT_API, status_code=e.status_code)
    except (ItuError, ValueError, OSError) as e:
        return _fail(opts, type(e).__name__, str(e), EXIT_API)
    except KeyboardInterrupt:
        err.print("[yellow]Cancelled.[/]")
        return 130


def dispatch(opts: Options, args: list[str]) -> int:
    if not args:
        if opts.help:
            return print_usage()
        from itu_sdk.cli.explorer import run_explorer
        return run_explorer()

    command, rest = args[0], args[1:]
    if command in ("help",):
        return print_usage() if not rest else dispatch(Options(help=True, json=opts.json), rest)
    if command in ("version", "--version"):
        print(__version__)
        return EXIT_OK
    if command == "login":
        return cmd_login(opts, rest)
    if command == "logout":
        return cmd_logout(opts)
    if command in ("identity", "major"):
        return cmd_identity(opts, rest)
    if command == "whoami":
        return cmd_whoami(opts)
    if command == "list":
        return cmd_list(opts, rest)
    if command == "setup":
        return cmd_setup(opts, rest)
    if command == "skills":
        from itu_sdk.cli.skills import cmd_skills
        return cmd_skills(opts, rest, console)

    service = registry.find_service(command)
    if service is None:
        raise UsageError(f"Unknown command or service {command!r}. Services: {', '.join(registry.SERVICES)}. See `itu --help`.")
    if not rest:
        return cmd_list(opts, [service])
    method = registry.find(service, rest[0])
    if method is None:
        hint = registry.suggest(service, rest[0])
        more = f" Did you mean: {', '.join(hint)}?" if hint else ""
        raise UsageError(f"{service} has no method {rest[0]!r}.{more} See `itu list {service}`.")
    if opts.help:
        return print_method_help(method, opts)
    return cmd_call(opts, method, rest[1:])


# ------------------------------------------------------------------- commands

def print_usage() -> int:
    services = "\n".join(f"  [green]{name:<8}[/] {desc}" for name, (_, desc) in registry.SERVICES.items())
    text = USAGE.format(version=__version__, services=services)
    if console.is_terminal:
        from itu_sdk.cli.banner import print_banner

        print_banner(console, __version__)
        text = text.split("\n", 1)[1].lstrip("\n")  # the banner replaces the title line
    console.print(text)
    return EXIT_OK


def cmd_login(opts: Options, rest: list[str]) -> int:
    from itu_sdk.auth import store
    from itu_sdk.client import ItuSDK

    password_stdin = "--password-stdin" in rest
    rest = [r for r in rest if r != "--password-stdin"]
    rest, student_no = _take_option(rest, "--student-no")
    if len(rest) > 2:
        raise UsageError("Usage: itu login [username] [password] [--student-no N]")
    username = rest[0] if rest else Prompt.ask("ITU username", console=err).strip()
    if len(rest) > 1:
        password = rest[1]
    elif password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = Prompt.ask("ITU password", password=True, console=err)
    if not username or not password:
        raise UsageError("Username and password are required.")
    username = username.removesuffix("@itu.edu.tr")

    sdk = ItuSDK(username, password, student_no=student_no)

    def log_in():
        with _status(opts, "Logging in to Kepler..."):
            sdk.kepler.login()

    with_identity_choice(sdk, log_in, err, can_ask(opts.json))
    store.save_credentials(username, password)
    store.save_identity(sdk.student_no, [i.to_dict() for i in sdk.identities] if sdk.identities else None)
    sdk.save_session()
    info = _identity(sdk)
    if opts.json:
        output.print_json({"logged_in": True, **info})
    else:
        major = f" ({escape(sdk.session.identity.label())})" if sdk.session.identity else ""
        console.print(f"[green]Logged in as[/] [bold]{escape(info['name'] or username)}[/]{major}. "
                      f"[dim]Password saved in the OS keyring.[/]")
        if len(sdk.identities) > 1:
            console.print("[dim]Change the major later with `itu identity`.[/]")
    return EXIT_OK


def cmd_setup(opts: Options, rest: list[str]) -> int:
    """Make the `itu` command reachable from any new terminal (adds its folder to PATH)."""
    from itu_sdk import setup_path

    check_only = "--check" in rest
    if check_only:
        st, changed = setup_path.status(), []
    else:
        st, changed = setup_path.ensure_on_path()
    venv = setup_path.in_virtualenv()
    if opts.json:
        output.print_json({"itu_folder": str(st.folder) if st.folder else None, "on_path": st.on_path,
                           "virtualenv": venv, "changed": changed})
        return EXIT_OK if st.on_path or venv else EXIT_API
    if st.folder is None:
        err.print("[red]Couldn't find the installed `itu` command.[/] Reinstall with `python -m pip install --user itu-sdk`.")
        return EXIT_API
    if changed:
        for c in changed:
            console.print(f"[green]Added[/] {escape(c)}")
        console.print("[bold]Open a new terminal[/] (and restart any AI agent apps) to use `itu`.")
    elif st.on_path:
        console.print(f"[green]`itu` is on PATH[/] [dim]({escape(str(st.folder))})[/]")
    elif venv:
        console.print(f"[yellow]Running inside a virtual environment[/]: `itu` works while it's activated. "
                      f"Install with `python -m pip install --user itu-sdk` outside it to use `itu` everywhere.")
    else:
        console.print(f"[yellow]Not on PATH:[/] {escape(str(st.folder))}. Run `itu setup` (or `python -m itu_sdk setup`) to add it.")
    return EXIT_OK


def cmd_logout(opts: Options) -> int:
    from itu_sdk.auth import store

    username = store.clear_credentials()
    if opts.json:
        output.print_json({"logged_out": True, "username": username})
    else:
        console.print(f"Logged out{' ' + escape(username) if username else ''}. Saved password and session removed.")
    return EXIT_OK


def cmd_identity(opts: Options, rest: list[str]) -> int:
    """Show or set which identity (major) to log in as, for accounts with several (changed major, double major)."""
    from itu_sdk.auth import store

    if len(rest) > 1:
        raise UsageError("Usage: itu identity [student-no | --clear]")
    known = store.saved_identities()
    if rest:
        value = rest[0].strip()
        student_no = None if value in ("--clear", "clear", "none") else value
        if student_no and known:
            # Also accept the list number shown by `itu identity`.
            if student_no.isdigit() and len(student_no) <= 2 and 1 <= int(student_no) <= len(known):
                student_no = known[int(student_no) - 1].get("student_no") or student_no
            elif student_no not in {d.get("student_no") for d in known}:
                raise UsageError(f"No identity with student number {student_no}. "
                                 f"Known: {', '.join(d.get('student_no', '') for d in known)}")
        store.save_identity(student_no)
        if opts.json:
            output.print_json({"student_no": student_no})
        else:
            console.print(f"Using identity [bold]{escape(student_no)}[/] from now on." if student_no
                          else "Identity choice cleared; you'll be asked at the next login.")
        return EXIT_OK

    current = store.saved_student_no()
    if opts.json:
        output.print_json({"student_no": current, "identities": known})
        return EXIT_OK
    if not known:
        console.print(f"Identity: [bold]{escape(current)}[/]" if current else
                      "Kepler hasn't asked to choose an identity for this account (only one major).")
        return EXIT_OK
    console.print(identity_table(known, selected=current))
    console.print("[dim]Change it with `itu identity <student-no>` (or the # above).[/]")
    return EXIT_OK


def cmd_whoami(opts: Options) -> int:
    from itu_sdk.client import ItuSDK

    sdk = ItuSDK.from_saved()
    try:
        def check():
            with _status(opts, "Checking the login..."):
                sdk.kepler.login()

        with_identity_choice(sdk, check, err, can_ask(opts.json))
        info = _identity(sdk)
    finally:
        sdk.save_session()
    if opts.json:
        output.print_json({"logged_in": True, **info})
    else:
        console.print(f"[bold]{escape(info['name'] or info['username'])}[/] ({escape(info['username'])})"
                      f" [dim]token valid until {info['token_expires']}[/]")
    return EXIT_OK


def cmd_list(opts: Options, rest: list[str]) -> int:
    wanted = list(registry.SERVICES)
    if rest:
        service = registry.find_service(rest[0])
        if service is None:
            raise UsageError(f"Unknown service {rest[0]!r}. Services: {', '.join(registry.SERVICES)}")
        wanted = [service]

    if opts.json:
        output.print_json({s: [_method_json(m) for m in registry.services()[s]] for s in wanted})
        return EXIT_OK

    for service in wanted:
        for group, methods in registry.groups(service).items():
            table = Table(title=f"{service} · {group}", box=box.ROUNDED, title_style="bold cyan",
                          header_style="bold", title_justify="left")
            table.add_column("Method", style="green", no_wrap=True)
            table.add_column("Parameters", style="yellow")
            table.add_column("Description")
            for m in methods:
                name = m.name + (" [red](writes)[/]" if m.write else "")
                table.add_row(name, _params_short(m), escape(m.summary))
            console.print(table)
    console.print("[dim]Details: itu <service> <method> --help[/]")
    return EXIT_OK


def print_method_help(method: registry.Method, opts: Options) -> int:
    if opts.json:
        output.print_json(_method_json(method))
        return EXIT_OK
    usage = f"itu {method.service} {method.name} " + " ".join(
        f"<{p.name}>" if p.required and p.name not in AUTO_PARAMS else f"[{p.cli_name}]" for p in method.params)
    console.print(Panel(escape(method.doc or method.summary), title=f"[green]{method.service}.{method.name}[/]",
                        subtitle=escape(method.path), border_style="red" if method.write else "cyan"))
    console.print(f"[bold]Usage:[/] {escape(usage.strip())}")
    if method.params:
        table = Table(box=box.SIMPLE, header_style="bold")
        for col in ("Parameter", "Type", "Default"):
            table.add_column(col)
        for p in method.params:
            table.add_row(p.cli_name, describe_type(p), escape(_default_text(p)))
        console.print(table)
    if method.aliases:
        console.print(f"[dim]Also callable as: {', '.join(method.aliases)}[/]")
    if method.write:
        console.print("[red]This method changes data on ITU's side. It only runs with --yes.[/]")
    return EXIT_OK


def cmd_call(opts: Options, method: registry.Method, tokens: list[str]) -> int:
    kwargs = parse_call(method, tokens)

    sdk = None
    if method.service == "helper":
        from itu_sdk.itu_helper import ItuHelper
        client: Any = ItuHelper()
    else:
        from itu_sdk.client import ItuSDK
        sdk = ItuSDK.from_saved()
        client = registry.client_for(sdk, method.service)

    try:
        if sdk is not None:
            def log_in():  # log in first (if the cached session is gone) so an identity question comes up front
                with _status(opts, "Logging in..."):
                    client.ensure_logged_in()
                    if method.service == "kepler":
                        sdk.kepler.jwt()

            with_identity_choice(sdk, log_in, err, can_ask(opts.json))
            defaults = Defaults(sdk.kepler)
            for p in missing_required(method, kwargs):
                if p.name in AUTO_PARAMS:
                    with _status(opts, f"Looking up {p.name}..."):
                        value = defaults.get(p.name)
                    if value is not None:
                        kwargs[p.name] = value
        missing = missing_required(method, kwargs)
        if missing:
            raise UsageError(f"{method.name} needs {', '.join(p.cli_name for p in missing)}. "
                             f"See `itu {method.service} {method.name} --help`.")

        if method.write and not opts.yes:
            planned = {"would_call": f"{method.service}.{method.name}", "arguments": kwargs,
                       "note": "This changes data on ITU's side. Re-run with --yes to do it."}
            if opts.json:
                print(json.dumps(planned, ensure_ascii=False, indent=2), file=sys.stderr)
            else:
                err.print(Panel(escape(json.dumps(planned, ensure_ascii=False, indent=2)),
                                title="Not done: needs --yes", border_style="yellow"))
            return EXIT_USAGE

        with _status(opts, f"Calling {method.service}.{method.name}..."):
            result = getattr(client, method.name)(**kwargs)
    finally:
        if sdk is not None:
            sdk.save_session()

    if method.name.startswith("download_") and isinstance(result, tuple):
        filename, content = result
        target = output.save_download(filename, content, opts.save)
        data: Any = {"file": str(target), "bytes": len(content)}
        if not opts.json:
            console.print(f"[green]Downloaded[/] {output.file_link(target)} [dim]({len(content):,} bytes)[/]", highlight=False)
            return EXIT_OK
    else:
        data = output.to_jsonable(result)
        if opts.save_requested:
            folder = opts.save or output.default_download_dir()
            for path in output.save_result(f"{method.service}_{method.name}", data, folder):
                err.print(f"[green]Saved[/] {output.file_link(path)}", highlight=False)
        if not opts.full:
            hint = "saved with --save" if opts.save_requested else "use --save to write it to a file, or --full"
            data = output.elide_blobs(data, hint)

    if opts.json:
        output.print_json(data)
    else:
        output.show(console, data)
    return EXIT_OK


# ------------------------------------------------------------------- helpers

class _NullStatus:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _status(opts: Options, message: str):
    """A spinner on stderr for people; nothing in --json mode or when stderr isn't a terminal."""
    if opts.json or not err.is_terminal:
        return _NullStatus()
    return err.status(message)


def _take_option(tokens: list[str], name: str) -> tuple[list[str], str | None]:
    """Remove `name VALUE` / `name=VALUE` from tokens; returns (rest, value)."""
    rest, value, i = [], None, 0
    while i < len(tokens):
        t = tokens[i]
        if t == name:
            if i + 1 >= len(tokens):
                raise UsageError(f"{name} needs a value.")
            value, i = tokens[i + 1], i + 2
            continue
        if t.startswith(name + "="):
            value = t.split("=", 1)[1]
        else:
            rest.append(t)
        i += 1
    return rest, value


def _identity(sdk) -> dict:
    claims = sdk.kepler.claims
    return {
        "username": sdk.username,
        "student_no": sdk.student_no,
        "name": claims.get("display_name") or claims.get("unique_name") or "",
        "token_expires": datetime.fromtimestamp(sdk.kepler.expires_at).isoformat(timespec="minutes"),
    }


def _params_short(m: registry.Method) -> str:
    parts = []
    for p in m.params:
        if p.required and p.name not in AUTO_PARAMS:
            parts.append(p.name)
        else:
            parts.append(f"[{p.name}]")
    return escape(", ".join(parts))


def _default_text(p: registry.Param) -> str:
    if p.name in AUTO_PARAMS and p.required:
        return f"auto: {AUTO_PARAMS[p.name]}"
    if p.required:
        return "required"
    return repr(p.default)


def _method_json(m: registry.Method) -> dict:
    return {
        "service": m.service,
        "name": m.name,
        "group": m.group,
        "summary": m.summary,
        "path": m.path,
        "writes": m.write,
        "returns": m.returns,
        "aliases": list(m.aliases),
        "params": [
            {"name": p.name, "cli": p.cli_name, "type": describe_type(p), "required": p.required and p.name not in AUTO_PARAMS,
             "default": None if p.required else output.to_jsonable(p.default),
             **({"auto_default": AUTO_PARAMS[p.name]} if p.required and p.name in AUTO_PARAMS else {})}
            for p in m.params
        ],
        "cli": f"itu {m.service} {m.name}",
    }


def _fail(opts: Options, kind: str, message: str, code: int, **extra) -> int:
    if opts.json:
        payload = {"error": kind, "message": message, **{k: v for k, v in extra.items() if v is not None}}
        print(json.dumps(payload, ensure_ascii=False, default=str), file=sys.stderr)
    else:
        body = extra.get("body")
        text = message + (f"\n{json.dumps(body, ensure_ascii=False, default=str)[:1500]}" if body else "")
        err.print(Panel(escape(text), title=kind.replace("_", " "), border_style="red"))
    return code


def _setup_logging(verbose: bool) -> None:
    from rich.logging import RichHandler

    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING, format="%(message)s", datefmt="%H:%M:%S",
        handlers=[RichHandler(console=err, show_path=False)],
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _utf8_stdio() -> None:
    """Windows consoles default to a legacy code page; Turkish characters need UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


if __name__ == "__main__":
    sys.exit(main())
