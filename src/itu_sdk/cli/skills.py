"""
`itu skills ...`: install the agent skill where AI coding agents look for it.

    itu skills install                    # Claude Code + Codex/GPT + Gemini CLI (user level)
    itu skills install --target claude    # ~/.claude/skills/itu-sdk
    itu skills install --target codex     # ~/.agents/skills/itu-sdk (OpenAI Codex; also read by Gemini CLI)
    itu skills install --target gemini    # ~/.gemini/skills/itu-sdk
    itu skills install --project          # same, but under the current folder (.claude/skills, ...)
    itu skills install --target ./somewhere
    itu skills path                       # where the bundled skill lives
    itu skills show                       # print SKILL.md
"""

from __future__ import annotations

import shutil
from pathlib import Path

from rich.console import Console
from rich.markup import escape

from itu_sdk.cli import output
from itu_sdk.cli.args import UsageError
from itu_sdk.skillgen import SKILL_DIR

TARGETS = {
    "claude": Path(".claude") / "skills",
    "codex": Path(".agents") / "skills",
    "gemini": Path(".gemini") / "skills",
}


def cmd_skills(opts, rest: list[str], console: Console) -> int:
    if not rest or rest[0] in ("path", "where"):
        print(SKILL_DIR)
        return 0
    action, args = rest[0], rest[1:]
    if action == "show":
        print((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8"))
        return 0
    if action != "install":
        raise UsageError("Usage: itu skills install|path|show")

    target, project = "all", False
    i = 0
    while i < len(args):
        if args[i] == "--target" and i + 1 < len(args):
            target, i = args[i + 1], i + 1
        elif args[i].startswith("--target="):
            target = args[i].split("=", 1)[1]
        elif args[i] == "--project":
            project = True
        else:
            raise UsageError(f"Unknown option {args[i]!r} for `itu skills install`.")
        i += 1

    base = Path.cwd() if project else Path.home()
    if target == "all":
        folders = [base / p for p in TARGETS.values()]
    elif target in TARGETS:
        folders = [base / TARGETS[target]]
    else:
        folders = [Path(target).expanduser()]

    installed = [str(install(folder)) for folder in folders]
    if opts.json:
        output.print_json({"installed": installed})
    else:
        for path in installed:
            console.print(f"[green]Installed[/] {escape(path)}")
        console.print("[dim]Restart your agent so it picks the skill up. Log in first with `itu login`.[/]")
    return 0


def install(skills_folder: Path) -> Path:
    """Copy the bundled skill into `skills_folder/itu-sdk`, replacing an older copy."""
    dest = skills_folder / SKILL_DIR.name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(SKILL_DIR, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dest
