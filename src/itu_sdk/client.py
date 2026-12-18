"""
One entry point for every ITU site.

    sdk = ItuSDK(username, password)
    sdk.kepler.get_semesters()            # KeplerAPI (obs.itu.edu.tr)
    sdk.ninova.get_courses()              # NinovaAPI (ninova.itu.edu.tr)
    sdk.helper.course_title("YZV 406E")   # ItuHelper: public course/lesson/building data, no login

    sdk = ItuSDK.from_saved()             # credentials saved by `itu login` (or ITU_USERNAME / ITU_PASSWORD)

All site clients share one ITUSession (credentials + cookie jar). Each site logs in the first time
it's used; `login_all()` logs in to every site up front. Logins are plain HTTP requests, no browser.

Adding a site: write a SiteClient subclass, tag its methods with @endpoint and add it to SITES below.
"""

from __future__ import annotations

from itu_sdk.itu_helper import ItuHelper
from itu_sdk.session import Identity, IdentityChooser, ITUSession
from itu_sdk.sites.base import SiteClient
from itu_sdk.sites.kepler import KeplerAPI
from itu_sdk.sites.ninova import NinovaAPI
from itu_sdk.sites.portal import PortalAPI
from itu_sdk.sites.yardim import YardimAPI

SITES: dict[str, type[SiteClient]] = {
    "kepler": KeplerAPI,
    "ninova": NinovaAPI,
    "portal": PortalAPI,
    "yardim": YardimAPI,
}


class ItuSDK:
    def __init__(
        self, username: str, password: str, student_no: str | None = None,
        choose_identity: IdentityChooser | None = None,
    ) -> None:
        """
        student_no:      for accounts with several majors (after a transfer, double major): which student
                         record to use. Without it, choose_identity(identities) is called when Kepler asks;
                         without that either, logging in raises IdentityChoiceRequired listing the choices.
        """
        self.session = ITUSession(username, password, student_no=student_no, choose_identity=choose_identity)
        self._clients: dict[str, SiteClient] = {}
        self.helper = ItuHelper()  # public data, needs no login

    @classmethod
    def from_saved(cls, use_cache: bool = True, choose_identity: IdentityChooser | None = None) -> "ItuSDK":
        """
        Build an SDK from saved credentials: ITU_USERNAME / ITU_PASSWORD if set, otherwise what
        `itu login` stored (username in the config file, password in the OS keyring).
        With use_cache, cookies and the Kepler token from the last run are reused, so no new login is needed.
        Raises NotLoggedInError if there are no credentials.
        """
        from itu_sdk.auth import store

        username, password = store.load_credentials()
        sdk = cls(username, password, student_no=store.saved_student_no(), choose_identity=choose_identity)
        if use_cache:
            store.load_session(sdk)
        return sdk

    def save_session(self) -> None:
        """Cache cookies and the Kepler token on disk for the next process (see itu_sdk.auth.store)."""
        from itu_sdk.auth import store

        store.save_session(self)

    @property
    def username(self) -> str:
        return self.session.username

    @property
    def student_no(self) -> str | None:
        """The chosen student number, for accounts with several majors (None if Kepler never asked)."""
        return self.session.student_no

    @property
    def identities(self) -> list[Identity]:
        """The identities (majors) Kepler offered at the last login, if it asked."""
        return list(self.session.identities)

    def site(self, name: str) -> SiteClient:
        """The client for a site by name ("kepler", "ninova", ...), created on first use."""
        if name not in self._clients:
            if name not in SITES:
                raise KeyError(f"Unknown ITU site {name!r}. Known: {', '.join(SITES)}")
            self._clients[name] = SITES[name](self.session)
        return self._clients[name]

    @property
    def kepler(self) -> KeplerAPI:
        return self.site("kepler")  # type: ignore[return-value]

    @property
    def ninova(self) -> NinovaAPI:
        return self.site("ninova")  # type: ignore[return-value]

    @property
    def portal(self) -> PortalAPI:
        return self.site("portal")  # type: ignore[return-value]

    @property
    def yardim(self) -> YardimAPI:
        return self.site("yardim")  # type: ignore[return-value]

    def login_all(self, *names: str) -> None:
        """Log in to the given sites (default: all). The password is posted once; girisv3 remembers it for the rest."""
        clients = [self.site(n) for n in (names or SITES)]
        pending = [c for c in clients if not self.session.is_logged_in(c)]
        self.session.login(*pending)

    # ------------------------------------------------------------- persistence

    def export_state(self) -> dict:
        state = self.session.export_state()
        if "kepler" in self._clients:
            state["kepler_jwt"] = self.kepler.export_jwt()
        return state

    def load_state(self, state: dict) -> bool:
        if not self.session.load_state(state):
            return False
        if state.get("kepler_jwt"):
            self.kepler.load_jwt(state["kepler_jwt"])
        return True
