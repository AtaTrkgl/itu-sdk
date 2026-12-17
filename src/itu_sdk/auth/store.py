"""
Where `itu login` keeps things between runs.

    username   -> <config dir>/config.json (with the chosen student number, for accounts with several majors)
    password   -> the OS keyring (Windows Credential Manager, macOS Keychain, Secret Service), service "itu-sdk"
    session    -> <cache dir>/session.json: cookies + Kepler JWT, so each command doesn't log in again

ITU_USERNAME / ITU_PASSWORD always take precedence over saved credentials, ITU_STUDENT_NO over the saved identity.
ITU_SDK_HOME moves both files into one folder (handy for tests and containers).
The password is never written to a file: without a keyring backend, use the environment variables.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from platformdirs import user_cache_dir, user_config_dir

from itu_sdk.errors import NotLoggedInError

if TYPE_CHECKING:
    from itu_sdk.client import ItuSDK

log = logging.getLogger(__name__)

APP = "itu-sdk"
KEYRING_SERVICE = "itu-sdk"


def config_dir() -> Path:
    home = os.environ.get("ITU_SDK_HOME")
    return Path(home) if home else Path(user_config_dir(APP, appauthor=False))


def cache_dir() -> Path:
    home = os.environ.get("ITU_SDK_HOME")
    return Path(home) if home else Path(user_cache_dir(APP, appauthor=False))


def config_file() -> Path:
    return config_dir() / "config.json"


def session_file() -> Path:
    return cache_dir() / "session.json"


# --------------------------------------------------------------- credentials

def _config() -> dict:
    try:
        data = json.loads(config_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def saved_username() -> str | None:
    return _config().get("username") or None


def saved_student_no() -> str | None:
    """Which identity (student number) to use for accounts with several majors: ITU_STUDENT_NO, else `itu identity`."""
    return os.environ.get("ITU_STUDENT_NO") or _config().get("student_no") or None


def saved_identities() -> list[dict]:
    """The identities Kepler offered at the last login that had a choice (for `itu identity`)."""
    return list(_config().get("identities") or [])


def save_identity(student_no: str | None, identities: list[dict] | None = None) -> None:
    """Remember which identity to log in as. The cached session is dropped when it changes."""
    config = _config()
    if not config.get("username"):
        raise NotLoggedInError("Not logged in. Run `itu login <username>` first.")
    changed = (config.get("student_no") or None) != (student_no or None)
    if student_no:
        config["student_no"] = student_no
    else:
        config.pop("student_no", None)
    if identities is not None:
        config["identities"] = identities
    _write_private(config_file(), json.dumps(config, indent=2, ensure_ascii=False))
    if changed:
        clear_session()


def load_credentials() -> tuple[str, str]:
    """(username, password) from the environment, else from `itu login`. Raises NotLoggedInError."""
    env_user, env_pass = os.environ.get("ITU_USERNAME"), os.environ.get("ITU_PASSWORD")
    if env_user and env_pass:
        return env_user, env_pass
    username = env_user or saved_username()
    if not username:
        raise NotLoggedInError("Not logged in. Run `itu login <username>` or set ITU_USERNAME and ITU_PASSWORD.")
    password = _keyring_get(username)
    if not password:
        raise NotLoggedInError(f"No saved password for {username}. Run `itu login {username}` again.")
    return username, password


def save_credentials(username: str, password: str) -> None:
    """Store the username in the config file and the password in the OS keyring."""
    import keyring
    from keyring.errors import KeyringError, NoKeyringError

    previous = saved_username()
    try:
        keyring.set_password(KEYRING_SERVICE, username, password)
    except NoKeyringError:
        raise NotLoggedInError(
            "No OS keyring is available to store the password safely. "
            "Set ITU_USERNAME and ITU_PASSWORD environment variables instead."
        ) from None
    except KeyringError as e:
        raise NotLoggedInError(f"Could not save the password to the OS keyring: {e}") from None
    config = _config() if previous == username else {}
    if previous and previous != username:
        _keyring_delete(previous)
        clear_session()
    config["username"] = username
    _write_private(config_file(), json.dumps(config, indent=2, ensure_ascii=False))


def clear_credentials() -> str | None:
    """Forget the saved username, password and session. Returns the username that was saved, if any."""
    username = saved_username()
    if username:
        _keyring_delete(username)
    try:
        config_file().unlink()
    except FileNotFoundError:
        pass
    clear_session()
    return username


# ------------------------------------------------------------------- session

def load_session(sdk: ItuSDK) -> bool:
    try:
        state = json.loads(session_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return sdk.load_state(state)


def save_session(sdk: ItuSDK) -> None:
    try:
        _write_private(session_file(), json.dumps(sdk.export_state()))
    except OSError as e:
        log.warning("Could not cache the ITU session: %s", e)


def clear_session() -> None:
    try:
        session_file().unlink()
    except FileNotFoundError:
        pass


# ------------------------------------------------------------------- helpers

def _write_private(path: Path, text: str) -> None:
    """Write a file only the current user can read (on POSIX; Windows user dirs are private already)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _keyring_get(username: str) -> str | None:
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, username)
    except Exception as e:  # no backend, locked keychain, ...
        log.debug("Keyring read failed: %s", e)
        return None


def _keyring_delete(username: str) -> None:
    try:
        import keyring
        keyring.delete_password(KEYRING_SERVICE, username)
    except Exception as e:
        log.debug("Keyring delete failed: %s", e)
