"""
Put the folder that holds the `itu` command on the user's PATH.

pip can't run code at install time, so `pip install --user itu-sdk` leaves `itu.exe` in a Scripts folder
that often isn't on PATH. `itu setup` (or `python -m itu_sdk setup`, which works without PATH) fixes that:

    Windows      appends the folder to the user PATH (HKCU\\Environment) and tells Windows about the change
    macOS/Linux  adds an `export PATH=...` line to ~/.profile, ~/.bashrc and ~/.zshrc (those that exist)

New terminals (and newly started apps, such as AI agents) see the change; already open ones don't.
"""

from __future__ import annotations

import os
import shutil
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path

MARKER = "# added by itu-sdk (itu setup)"
SCRIPT = "itu.exe" if os.name == "nt" else "itu"


@dataclass
class PathStatus:
    folder: Path | None        # where the itu command is installed
    on_path: bool              # already reachable in new terminals
    current_session: bool      # reachable in this process's PATH


def scripts_folder() -> Path | None:
    """The folder containing the installed `itu` command, or None if it can't be found."""
    candidates: list[Path] = []
    for scheme in (None, f"{os.name}_user", "nt_user", "posix_user", "osx_framework_user"):
        try:
            path = sysconfig.get_path("scripts", scheme) if scheme else sysconfig.get_path("scripts")
        except KeyError:
            continue
        if path:
            candidates.append(Path(path))
    candidates.append(Path(sys.executable).parent / ("Scripts" if os.name == "nt" else ""))
    candidates.append(Path(sys.executable).parent)
    for folder in dict.fromkeys(candidates):
        if (folder / SCRIPT).exists():
            return folder
    found = shutil.which("itu")
    return Path(found).parent if found else None


def status() -> PathStatus:
    folder = scripts_folder()
    if folder is None:
        return PathStatus(None, False, False)
    current = _contains(os.environ.get("PATH", ""), folder)
    if os.name == "nt":
        persistent = _contains(_user_path_windows(), folder) or _contains(_system_path_windows(), folder)
    else:
        persistent = _in_shell_profiles(folder)
    return PathStatus(folder, persistent or current, current)


def in_virtualenv() -> bool:
    """A venv/conda env puts its own Scripts folder on PATH when activated; never make that permanent."""
    return sys.prefix != sys.base_prefix or bool(os.environ.get("VIRTUAL_ENV"))


def ensure_on_path() -> tuple[PathStatus, list[str]]:
    """Add the itu folder to PATH if needed. Returns the status and what was changed."""
    st = status()
    if st.folder is None or st.on_path or in_virtualenv():
        return st, []
    changed = _add_windows(st.folder) if os.name == "nt" else _add_posix(st.folder)
    os.environ["PATH"] = f"{st.folder}{os.pathsep}{os.environ.get('PATH', '')}"
    return PathStatus(st.folder, True, True), changed


# ------------------------------------------------------------------- windows

def _user_path_windows() -> str:
    value, _ = _read_user_path()
    return value


def _system_path_windows() -> str:
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")
        with key:
            return winreg.QueryValueEx(key, "Path")[0]
    except OSError:
        return ""


def _read_user_path() -> tuple[str, int]:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, kind = winreg.QueryValueEx(key, "Path")
            return value, kind
    except FileNotFoundError:
        return "", winreg.REG_EXPAND_SZ


def _add_windows(folder: Path) -> list[str]:
    import winreg

    value, kind = _read_user_path()
    new_value = append_entry(value, str(folder), ";")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Path", 0, kind if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ, new_value)
    _broadcast_environment_change()
    return [f"user PATH (HKCU\\Environment) += {folder}"]


def _broadcast_environment_change() -> None:
    """Tell Explorer the environment changed, so programs started from now on get the new PATH."""
    try:
        import ctypes
        from ctypes import wintypes

        HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
        result = wintypes.DWORD()
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 5000, ctypes.byref(result))
    except Exception:
        pass


# --------------------------------------------------------------------- posix

def _profiles() -> list[Path]:
    home = Path.home()
    files = [home / ".profile"] + [home / f for f in (".bashrc", ".zshrc") if (home / f).exists()]
    return files


def _in_shell_profiles(folder: Path) -> bool:
    for f in _profiles():
        try:
            if MARKER in f.read_text(encoding="utf-8") and str(folder) in f.read_text(encoding="utf-8"):
                return True
        except OSError:
            continue
    return False


def _add_posix(folder: Path) -> list[str]:
    line = f'\n{MARKER}\nexport PATH="{folder}:$PATH"\n'
    changed = []
    for f in _profiles():
        try:
            text = f.read_text(encoding="utf-8") if f.exists() else ""
        except OSError:
            continue
        if str(folder) in text and MARKER in text:
            continue
        with f.open("a", encoding="utf-8") as out:
            out.write(line)
        changed.append(f"{f} += export PATH=\"{folder}:$PATH\"")
    return changed


# ------------------------------------------------------------------- helpers

def append_entry(path_value: str, folder: str, sep: str) -> str:
    """Append `folder` to a PATH string unless it's already there (case/slash-insensitive on Windows)."""
    if _contains(path_value, Path(folder), sep):
        return path_value
    parts = [p for p in path_value.split(sep) if p]
    return sep.join(parts + [folder])


def _contains(path_value: str, folder: Path, sep: str = os.pathsep) -> bool:
    want = _norm(str(folder))
    return any(_norm(os.path.expandvars(p)) == want for p in (path_value or "").split(sep) if p)


def _norm(p: str) -> str:
    p = os.path.normpath(p.strip().strip('"'))
    return p.lower() if os.name == "nt" else p
