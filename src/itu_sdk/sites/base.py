"""
Base class for one ITU website. Adding a new site = subclass SiteClient and set three attributes.
"""

from __future__ import annotations

import logging

import requests

from itu_sdk.session import ITUSession

log = logging.getLogger(__name__)


class SiteClient:
    """
    A client for one ITU site, sharing an ITUSession with the other sites.

    Subclasses set:
        name       short id, e.g. "kepler"
        base_url   e.g. "https://obs.itu.edu.tr"
        login_url  the page that starts this site's girisv3 login
    and may override `login_done()` / `session_expired()` if the defaults don't fit.

    `_send()` logs in on first use, and logs in again once if a request gets bounced
    to the login page because the site's session expired.
    """

    name: str = ""
    base_url: str = ""
    login_url: str = ""

    def __init__(self, session: ITUSession, timeout: float = 20) -> None:
        self.session = session
        self.timeout = timeout

    # -------------------------------------------------------------- login hooks

    def login_done(self, url: str) -> bool:
        """True once the login has come back to this site (no longer on girisv3)."""
        return url.startswith(self.base_url) and not ITUSession.is_login_page(url)

    def session_expired(self, response: requests.Response) -> bool:
        """True if this response means the site's session is gone (we got sent to girisv3)."""
        return ITUSession.is_login_page(response.url)

    def ensure_logged_in(self) -> None:
        if not self.session.is_logged_in(self):
            self.session.login(self)

    # ------------------------------------------------------------------- http

    def url(self, path: str) -> str:
        return path if path.startswith("http") else f"{self.base_url}/{path.lstrip('/')}"

    def _send(self, method: str, path: str, **kwargs) -> requests.Response:
        """Send a request with the shared session, logging in (again) when needed."""
        self.ensure_logged_in()
        kwargs.setdefault("timeout", self.timeout)
        for attempt in (1, 2):
            response = self.session.http.request(method, self.url(path), **kwargs)
            # A bounce to the login page means the request wasn't processed, so retrying is safe.
            if self.session_expired(response) and attempt == 1:
                log.info("%s session expired, logging in again.", self.name)
                self.session.mark_logged_out(self)
                self.session.login(self)
                continue
            return response
        return response
