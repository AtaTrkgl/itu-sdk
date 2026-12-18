"""
Interactive explorer: `itu` with no arguments.

Lists every read-only method from the registry (methods that change data stay out; use
`itu <service> <method> --yes` for those) and asks for parameters with pickers where it can.

Navigation:
    home screen  -> pick a group number
    group screen -> pick a method number, b = back
    anywhere     -> "3.2" jumps straight to group 3, method 2
                    r = raw GET (Kepler /api/... path, or a Ninova page path), s = save last response, q = quit
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from itu_sdk import registry
from itu_sdk.cli import output
from itu_sdk.cli.args import UsageError, coerce
from itu_sdk.cli.defaults import Defaults
from itu_sdk.client import ItuSDK
from itu_sdk.cli.identity import with_identity_choice
from itu_sdk.errors import IdentityChoiceRequired, ITULoginError, KeplerAPIError, NinovaAPIError, NotLoggedInError
from itu_sdk.registry import Method

console = Console()
TITLES = {"kepler": "Kepler", "ninova": "Ninova", "portal": "Portal", "yardim": "Yardım", "helper": "ITU Helper"}


@dataclass
class Group:
    title: str
    methods: list[Method]


def build_groups() -> list[Group]:
    groups = []
    for service in registry.SERVICES:
        for title, methods in registry.groups(service).items():
            readable = [m for m in methods if not m.write]
            if readable:
                groups.append(Group(f"{TITLES[service]} · {title}", readable))
    return groups


class Explorer:
    def __init__(self, sdk: ItuSDK) -> None:
        self.sdk = sdk
        self.kepler = sdk.kepler
        self.ninova = sdk.ninova
        self.defaults = Defaults(self.kepler)
        self.groups = build_groups()
        self.current: int | None = None  # None = home screen
        self.last: tuple[str, object] | None = None
        self._courses: list[dict] | None = None

    # ------------------------------------------------------------------ screens

    def show_home(self) -> None:
        table = Table(title="ITU explorer", box=box.ROUNDED, title_style="bold cyan", header_style="bold")
        table.add_column("#", justify="right", style="cyan")
        table.add_column("Group")
        table.add_column("Methods", justify="right", style="dim")
        for i, g in enumerate(self.groups, 1):
            table.add_row(str(i), g.title, str(len(g.methods)))
        console.print(table)
        console.print("[dim]Pick a group · [cyan]3.2[/] jumps to a method · [cyan]r[/] raw GET · [cyan]s[/] save last · [cyan]q[/] quit[/]")

    def show_group(self, gi: int) -> None:
        group = self.groups[gi]
        table = Table(title=f"{gi + 1}. {group.title}", box=box.ROUNDED, title_style="bold cyan", header_style="bold")
        table.add_column("#", justify="right", style="cyan")
        table.add_column("Method", style="green")
        table.add_column("Params", style="yellow")
        table.add_column("Description")
        table.add_column("Path", style="dim", overflow="fold")
        for i, m in enumerate(group.methods, 1):
            table.add_row(str(i), m.name, ", ".join(p.name for p in m.params), escape(m.summary), escape(m.path))
        console.print(table)
        console.print("[dim]Pick a method · [cyan]b[/] back · [cyan]r[/] raw GET · [cyan]s[/] save last · [cyan]q[/] quit[/]")

    # --------------------------------------------------------------- parameters

    def ask_params(self, method: Method) -> dict:
        if method.service == "ninova":
            return self.ask_ninova_params(method)
        if method.service == "helper":
            return self.ask_optional_params(method)
        kwargs = {}
        for p in method.params:
            if p.name == "class_id":
                value = self.ask_class_id()
            else:
                default = p.default if not p.required else self.lookup_default(p.name)
                value = Prompt.ask(f"  [yellow]{p.name}[/]", default=None if default is None else str(default))
            if value is None or str(value).strip() == "":
                if not p.required:
                    continue
                raise ValueError(f"{p.name} is required")
            kwargs[p.name] = coerce(p, [str(value).strip()])
        return kwargs

    def lookup_default(self, name: str):
        with console.status(f"Looking up a default for {name}..."):
            return self.defaults.get(name)

    def ask_class_id(self):
        """Show this semester's classes and let the user pick one."""
        semester_id = self.lookup_default("semester_id")
        with console.status("Loading your classes..."):
            classes = self.kepler.get_registered_classes(semester_id).get("kayitSinifResultList") or []
        if classes:
            table = Table(title=f"Classes in semester {semester_id}", box=box.SIMPLE, header_style="bold")
            for col in ("#", "Course", "CRN", "sinifId"):
                table.add_column(col)
            with console.status("Loading course names from ITU Helper..."):
                labels = [self.sdk.helper.course_label(f"{c['bransKodu']} {c['dersKodu']}") for c in classes]
            for i, (c, label) in enumerate(zip(classes, labels), 1):
                table.add_row(str(i), escape(label), str(c["crn"]), str(c["sinifId"]))
            console.print(table)
        raw = Prompt.ask("  [yellow]class_id[/] (list # or sinifId)").strip()
        if raw.isdigit() and classes and 1 <= int(raw) <= len(classes):
            return classes[int(raw) - 1]["sinifId"]
        return raw

    @staticmethod
    def ask_optional_params(method: Method) -> dict:
        """Every parameter of the ITU Helper searches is optional: Enter keeps the default."""
        console.print("[dim]Enter = skip / keep default[/]")
        kwargs = {}
        for p in method.params:
            default = None if p.required else p.default
            if isinstance(default, bool):
                value = Prompt.ask(f"  [yellow]{p.name}[/]", choices=["y", "n"], default="y" if default else "n")
                if (value == "y") != default:
                    kwargs[p.name] = value == "y"
                continue
            shown = "" if default in (None, "") else str(default)
            value = Prompt.ask(f"  [yellow]{p.name}[/]", default=shown, show_default=bool(shown)).strip()
            if value == "" and p.required:
                raise ValueError(f"{p.name} is required")
            if value in ("", shown):
                continue
            kwargs[p.name] = coerce(p, [value])
        return kwargs

    def pick(self, title: str, rows: list[dict], columns: list[str], label: str) -> dict:
        """Show rows as a numbered table and return the chosen one."""
        if not rows:
            raise ValueError(f"no {label} found")
        table = Table(title=title, box=box.SIMPLE, header_style="bold")
        table.add_column("#", style="cyan", justify="right")
        for col in columns:
            table.add_column(col, overflow="fold")
        for i, row in enumerate(rows, 1):
            table.add_row(str(i), *[escape(str(row.get(c) or "")) for c in columns])
        console.print(table)
        raw = Prompt.ask(f"  [yellow]{label}[/] #").strip()
        if not (raw.isdigit() and 1 <= int(raw) <= len(rows)):
            raise ValueError(f"no {label} {raw!r}")
        return rows[int(raw) - 1]

    def pick_course(self) -> dict:
        if self._courses is None:
            with console.status("Loading your Ninova courses..."):
                self._courses = self.ninova.get_courses()
                for c in self._courses:
                    c["course"] = self.sdk.helper.course_label(c["code"])
        return self.pick("Ninova courses", self._courses, ["course", "name", "path"], "course")

    def ask_ninova_params(self, method: Method) -> dict:
        names = [p.name for p in method.params]
        kwargs: dict = {}
        if method.name == "get_announcement":
            course = self.pick_course()
            with console.status("Loading announcements..."):
                rows = self.ninova.get_announcements(course)
            kwargs["path"] = self.pick("Announcements", rows, ["title", "date", "author"], "announcement")["path"]
        elif method.name == "get_assignment":
            course = self.pick_course()
            with console.status("Loading assignments..."):
                rows = self.ninova.get_assignments(course)
            kwargs["path"] = self.pick("Assignments", rows, ["title", "start", "end"], "assignment")["path"]
        elif method.name == "download_file":
            course = self.pick_course()
            class_files = Confirm.ask("  [yellow]class files instead of course files?[/]", default=False)
            kwargs["url"] = self.browse_files(course, class_files, want="file")["url"]
        elif method.name == "download_internship_document":
            with console.status("Loading internship documents..."):
                rows = registry.client_for(self.sdk, "portal").get_internship_documents()
            kwargs["target"] = self.pick("Internship documents", rows,
                                         ["document", "kind", "language", "internship"], "document")["target"]
        else:
            if "course" in names:
                kwargs["course"] = self.pick_course()
            if "class_files" in names:
                kwargs["class_files"] = Confirm.ask("  [yellow]class files instead of course files?[/]", default=False)
            if "folder" in names and "course" in kwargs:
                kwargs["folder"] = self.browse_files(kwargs["course"], kwargs.get("class_files", False), want="folder")
        return kwargs

    def browse_files(self, course: dict, class_files: bool, want: str = "file"):
        """
        Walk a course's file area like a file manager: a number opens a folder (or picks a file),
        0 / b goes back up. want="file" returns the chosen file's row; want="folder" returns the
        folder url (None = top level) chosen with Enter.
        """
        stack: list[tuple[str, str | None]] = [("", None)]  # (folder name, folder url)
        while True:
            folder = stack[-1][1]
            where = "/".join(name for name, _ in stack[1:]) or "(top level)"
            with console.status(f"Loading {where}..."):
                rows = self.ninova.get_files(course, folder=folder, class_files=class_files)

            table = Table(title=f"{'Class' if class_files else 'Course'} files · {escape(where)}",
                          box=box.SIMPLE, header_style="bold")
            for col, justify in (("#", "right"), ("Name", "left"), ("Size", "right"), ("Date", "left")):
                table.add_column(col, justify=justify, style="cyan" if col == "#" else None, overflow="fold")
            if len(stack) > 1:
                table.add_row("0", "[dim].. (back)[/]", "", "")
            for i, row in enumerate(rows, 1):
                name = f"📁 [bold]{escape(row['name'])}[/]" if row.get("is_folder") else escape(row["name"])
                table.add_row(str(i), name, "" if row.get("is_folder") else escape(row.get("size") or ""),
                              escape(row.get("date") or ""))
            if not rows:
                table.add_row("", "[dim](empty)[/]", "", "")
            console.print(table)

            hints = ["number = open folder" + (" / pick file" if want == "file" else "")]
            if len(stack) > 1:
                hints.append("0 or b = back")
            if want == "folder":
                hints.append("Enter = list this folder")
            hints.append("q = cancel")
            raw = Prompt.ask(f"  [yellow]{'file' if want == 'file' else 'folder'}[/] [dim]({' · '.join(hints)})[/]",
                             default="", show_default=False).strip().lower()

            if raw in ("0", "b", "..", "back") and len(stack) > 1:
                stack.pop()
                continue
            if raw == "" and want == "folder":
                return folder
            if raw in ("", "q"):
                raise ValueError("no file picked" if want == "file" else "")
            if not (raw.isdigit() and 1 <= int(raw) <= len(rows)):
                console.print(f"[red]No item {escape(raw)}.[/]")
                continue
            row = rows[int(raw) - 1]
            if row.get("is_folder"):
                stack.append((row["name"], row["url"]))
                continue
            if want == "file":
                return row
            console.print("[yellow]That's a file. Open a folder, or press Enter to list this one.[/]")

    # ------------------------------------------------------------------ actions

    def call(self, gi: int, mi: int) -> None:
        method = self.groups[gi].methods[mi]
        console.rule(f"[green]{method.name}[/] [dim]{escape(method.path)}[/]")
        kwargs = self.ask_params(method)
        client = registry.client_for(self.sdk, method.service)
        with console.status(f"Calling {method.name}..."):
            data = getattr(client, method.name)(**kwargs)
        if method.name.startswith("download_") and isinstance(data, tuple):
            filename, content = data
            target = output.save_download(filename, content)
            console.print(f"[green]Downloaded[/] {output.file_link(target)} [dim]({len(content):,} bytes)[/]", highlight=False)
            return
        self.show_response(f"{method.service}_{method.name}", output.to_jsonable(data))

    def raw_get(self) -> None:
        path = Prompt.ask("  [yellow]path[/] (Kepler: /api/ogrenci/StajBilgi · Ninova: /Kampus1)").strip()
        if not path:
            return
        with console.status(f"GET {path}..."):
            if path.startswith("/api/"):
                data = self.kepler.get(path)
            else:  # Ninova pages are HTML: show the main column's text
                soup = self.ninova.page(path)
                main = soup.select_one("div.orta > div.ic") or soup
                data = "\n".join(line.strip() for line in main.get_text("\n").splitlines() if line.strip())
        self.show_response("raw_" + re.sub(r"[^\w]+", "_", path.strip("/")), data)

    def show_response(self, name: str, data) -> None:
        self.last = (name, data)
        output.show(console, output.elide_blobs(data, "press s to save"))

    def save(self) -> None:
        if not self.last:
            console.print("[yellow]Nothing to save yet.[/]")
            return
        name, data = self.last
        for path in output.save_result(name, data, output.default_download_dir()):
            console.print(f"[green]Saved[/] {output.file_link(path)}", highlight=False)

    # -------------------------------------------------------------------- loop

    def handle(self, choice: str) -> bool:
        """Handle one input. Returns False to quit."""
        if choice in ("q", "quit", "exit"):
            return False
        if choice == "r":
            self.raw_get()
        elif choice == "s":
            self.save()
        elif choice in ("b", "back", "h", "home"):
            self.current = None
            self.show_home()
        elif choice in ("", "l", "list"):
            self.show_group(self.current) if self.current is not None else self.show_home()
        elif m := re.fullmatch(r"(\d+)\.(\d+)", choice):
            gi, mi = int(m[1]) - 1, int(m[2]) - 1
            if 0 <= gi < len(self.groups) and 0 <= mi < len(self.groups[gi].methods):
                self.current = gi
                self.call(gi, mi)
            else:
                console.print(f"[red]No method {choice}.[/]")
        elif choice.isdigit():
            n = int(choice) - 1
            if self.current is None:
                if 0 <= n < len(self.groups):
                    self.current = n
                    self.show_group(n)
                else:
                    console.print(f"[red]No group {choice}.[/]")
            elif 0 <= n < len(self.groups[self.current].methods):
                self.call(self.current, n)
            else:
                console.print(f"[red]No method {choice} in this group.[/]")
        else:
            console.print("[red]Unknown choice.[/] Press Enter to show the list again.")
        return True

    def run(self) -> None:
        self.show_home()
        while True:
            where = "home" if self.current is None else self.groups[self.current].title
            try:
                choice = Prompt.ask(f"\n[bold cyan]{where}[/]", default="", show_default=False).strip().lower()
            except (EOFError, KeyboardInterrupt):
                console.print()
                return
            try:
                if not self.handle(choice):
                    return
            except KeplerAPIError as e:
                body = json.dumps(e.body, ensure_ascii=False)[:1500] if e.body else ""
                console.print(Panel(escape(f"{e}\n{body}".strip()), title="Kepler error", border_style="red"))
            except (NinovaAPIError, ITULoginError, OSError) as e:
                console.print(Panel(escape(str(e)), title="Error", border_style="red"))
            except (ValueError, UsageError, KeyboardInterrupt) as e:
                console.print(f"[yellow]Cancelled{': ' + escape(str(e)) if str(e) else '.'}[/]")
            finally:
                self.sdk.save_session()


def run_explorer() -> int:
    from itu_sdk import __version__
    from itu_sdk.cli.banner import print_banner

    print_banner(console, __version__, "Interactive explorer: " + " · ".join(TITLES.values()))
    from itu_sdk.auth import store

    try:
        sdk = ItuSDK.from_saved()
    except NotLoggedInError:
        console.print("[dim]Not logged in yet (`itu login` saves your login for next time).[/]")
        username = Prompt.ask("ITU username").strip().removesuffix("@itu.edu.tr")
        password = Prompt.ask("ITU password", password=True)
        sdk = ItuSDK(username, password)
        if Confirm.ask("Save this login (password in the OS keyring)?", default=True):
            try:
                store.save_credentials(username, password)
            except NotLoggedInError as e:
                console.print(f"[yellow]{escape(str(e))}[/]")

    kepler = sdk.kepler

    def log_in() -> None:
        with console.status("Logging in to Kepler and Ninova..."):
            try:
                sdk.login_all("kepler", "ninova")  # password is posted once, girisv3 remembers it for Ninova
            except IdentityChoiceRequired:
                raise  # asked below, outside the spinner
            except ITULoginError as e:
                if not sdk.session.is_logged_in(kepler):
                    raise
                console.print(Panel(f"{escape(str(e))}\nNinova will try to log in again when you use it.",
                                    title="Ninova login failed", border_style="yellow"))
            kepler.login()  # fetches the JWT

    try:
        with_identity_choice(sdk, log_in, console, interactive=True)
        with console.status("Connecting to ITU Helper..."):
            sdk.helper.connect()  # only warns on failure: the explorer works without course names
    except ITULoginError as e:
        console.print(Panel(escape(str(e)), title="Login failed", border_style="red"))
        return 3
    sdk.save_session()

    claims = kepler.claims
    expires = datetime.fromtimestamp(kepler.expires_at).strftime("%H:%M")
    name = claims.get("display_name") or claims.get("unique_name") or sdk.username
    console.print(f"\n[green]Logged in as[/] [bold]{escape(name)}[/] [dim](token valid until {expires})[/]\n")
    Explorer(sdk).run()
    return 0

