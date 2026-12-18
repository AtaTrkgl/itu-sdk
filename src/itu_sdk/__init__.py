"""
itu_sdk: Python tools for Istanbul Technical University's websites.

    from itu_sdk import ItuSDK
    sdk = ItuSDK("username", "password")
    sdk.kepler.get_personal_info()

Or, after `itu login` (or with ITU_USERNAME / ITU_PASSWORD set), use the module-level shortcuts:

    import itu_sdk
    itu_sdk.kepler.get_semesters()
    itu_sdk.ninova.get_courses()
    itu_sdk.portal.get_food_menu()
    itu_sdk.yardim.search_faq("transkript")
    itu_sdk.helper.search_courses("robot")
"""

from __future__ import annotations

import threading
from typing import Any

from itu_sdk.client import SITES, ItuSDK
from itu_sdk.errors import (
    IdentityChoiceRequired, ItuError, ITULoginError, KeplerAPIError, NinovaAPIError, NotLoggedInError,
    PortalAPIError, YardimAPIError,
)
from itu_sdk.itu_helper import ItuHelper
from itu_sdk.session import Identity, ITUSession
from itu_sdk.sites import CRNResult, KeplerAPI, NinovaAPI, PortalAPI, SiteClient, YardimAPI

__version__ = "0.3.0"

__all__ = [
    "ItuSDK", "ITUSession", "Identity", "SiteClient", "SITES",
    "KeplerAPI", "CRNResult", "NinovaAPI", "PortalAPI", "YardimAPI", "ItuHelper",
    "ItuError", "ITULoginError", "KeplerAPIError", "NinovaAPIError", "NotLoggedInError",
    "PortalAPIError", "YardimAPIError",
    "IdentityChoiceRequired", "login", "logout", "default_client",
]

_default: ItuSDK | None = None
_default_lock = threading.Lock()


def default_client() -> ItuSDK:
    """The shared client behind `itu_sdk.kepler` etc., built from saved credentials on first use."""
    global _default
    with _default_lock:
        if _default is None:
            _default = ItuSDK.from_saved()
        return _default


def login(username: str, password: str, save: bool = True, student_no: str | None = None,
          choose_identity=None) -> ItuSDK:
    """
    Log in to Kepler to check the credentials and make this the default client.
    With save=True the username/password are stored like `itu login` does (password in the OS keyring).

    Accounts with several majors (changed major, double major) must pick one: pass student_no, or
    choose_identity=lambda identities: ... (gets a list of Identity, returns one). Otherwise this raises
    IdentityChoiceRequired, whose `.identities` lists the choices.
    """
    global _default
    from itu_sdk.auth import store

    sdk = ItuSDK(username, password, student_no=student_no, choose_identity=choose_identity)
    sdk.kepler.login()
    if save:
        store.save_credentials(username, password)
        store.save_identity(sdk.student_no, [i.to_dict() for i in sdk.identities] if sdk.identities else None)
        sdk.save_session()
    with _default_lock:
        _default = sdk
    return sdk


def logout() -> None:
    """Forget saved credentials and the cached session."""
    global _default
    from itu_sdk.auth import store

    store.clear_credentials()
    with _default_lock:
        _default = None


def __getattr__(name: str) -> Any:
    if name in ("kepler", "ninova", "portal", "yardim"):
        return default_client().site(name)
    if name == "helper":
        return default_client().helper if _default is not None else _public_helper()
    raise AttributeError(f"module 'itu_sdk' has no attribute {name!r}")


_helper: ItuHelper | None = None


def _public_helper() -> ItuHelper:
    """ITU Helper needs no login, so `itu_sdk.helper` works even without saved credentials."""
    global _helper
    if _helper is None:
        _helper = ItuHelper()
    return _helper
