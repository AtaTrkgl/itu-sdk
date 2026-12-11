"""
One ITU login shared by every site client.

All ITU sites log in through the same form at girisv3.itu.edu.tr, but each site keeps its own
session cookies (see docs/itu-login.md). ITUSession holds the credentials and a single
`requests.Session`; logging in to a site adds that site's cookies to it. Because cookies are
stored per domain, one `requests.Session` serves Kepler, Ninova and any future site at once.

Logging in is plain HTTP: follow the site's redirects to girisv3, post its ASP.NET form with requests,
and follow girisv3 back to the site. About a second per site, no browser needed (see docs/itu-login.md).
A rejected password is never retried, so a wrong password is only posted once.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import TYPE_CHECKING
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from itu_sdk.errors import ITULoginError

if TYPE_CHECKING:
    from itu_sdk.sites.base import SiteClient

log = logging.getLogger(__name__)

LOGIN_HOST = "girisv3.itu.edu.tr"
LOGIN_TIMEOUT = 30      # seconds per HTTP request during login
LOGIN_STEPS = 8         # max pages to walk through in one login (form, identity choice, auto-posts...)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
USERNAME_FIELD = "tbUserName"
PASSWORD_FIELD = "tbPassword"
LOGIN_BUTTON = "btnLogin"


class ITUSession:
    """
    Credentials plus one cookie jar for all ITU sites.

        session = ITUSession(username, password)
        session.login(kepler, ninova)   # logs in to both, posting the password once
        session.http.get(...)           # requests.Session with every site's cookies
    """

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self._password = password

        self.http = requests.Session()
        self.http.headers["User-Agent"] = USER_AGENT

        self._logged_in: set[str] = set()
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ public

    def is_logged_in(self, site: SiteClient) -> bool:
        return site.name in self._logged_in

    def mark_logged_out(self, site: SiteClient) -> None:
        """Call when a site's session turns out to have expired."""
        with self._lock:
            self._logged_in.discard(site.name)

    def login(self, *sites: SiteClient) -> None:
        """Log in to the given sites and add their cookies to `self.http`."""
        if not sites:
            return
        with self._lock:
            for site in sites:
                self._login_site(site)
                self._logged_in.add(site.name)

    # ------------------------------------------------------------- persistence

    def export_state(self) -> dict:
        """Cookies and logged-in sites as plain JSON data, so a later process can skip logging in again."""
        with self._lock:
            cookies = [
                {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path,
                 "expires": c.expires, "secure": c.secure}
                for c in self.http.cookies
            ]
            return {"username": self.username, "cookies": cookies, "logged_in": sorted(self._logged_in)}

    def load_state(self, state: dict) -> bool:
        """
        Restore what export_state() returned. Ignored (returns False) if it belongs to another user.
        Restored sites count as logged in; if their cookies have expired, the first request
        gets bounced to girisv3 and SiteClient logs in again automatically.
        """
        if not state or state.get("username") != self.username:
            return False
        with self._lock:
            for c in state.get("cookies") or []:
                self.http.cookies.set(
                    c["name"], c["value"], domain=c.get("domain"), path=c.get("path") or "/",
                    expires=c.get("expires"), secure=bool(c.get("secure")),
                )
            self._logged_in.update(state.get("logged_in") or [])
        return True

    @staticmethod
    def is_login_page(url: str) -> bool:
        return LOGIN_HOST in url

    # ----------------------------------------------------------------- login

    def _login_site(self, site: SiteClient) -> None:
        """Walk site -> girisv3 -> site with plain requests. Raises ITULoginError if it doesn't end up logged in."""
        log.info("Logging in to %s...", site.name)
        try:
            response = self.http.get(site.login_url, timeout=LOGIN_TIMEOUT)
            posted_password = False
            for _ in range(LOGIN_STEPS):
                if site.login_done(response.url):
                    log.info("Logged in to %s.", site.name)
                    return
                soup = BeautifulSoup(response.text, "html.parser")

                if self.is_login_page(response.url) and soup.find("input", attrs={"name": _ends(PASSWORD_FIELD)}):
                    if posted_password:
                        raise ITULoginError(f"ITU rejected the login: {_login_error(soup)}")
                    response = self._post_login_form(response, soup)
                    posted_password = True
                elif "SelectIdentity" in response.url:
                    response = self._select_identity(response, soup)
                elif (follow := _auto_redirect(response, soup)) is not None:
                    method, url, data = follow
                    response = self.http.request(method, url, data=data, timeout=LOGIN_TIMEOUT)
                else:
                    raise ITULoginError(f"Login to {site.name} stopped at an unexpected page: {response.url.split('?')[0]}")
            raise ITULoginError(f"Login to {site.name}: still not back on the site after {LOGIN_STEPS} pages.")
        except requests.RequestException as e:
            raise ITULoginError(f"Login to {site.name} failed, network error: {e}") from None

    def _post_login_form(self, response: requests.Response, soup: BeautifulSoup) -> requests.Response:
        password_input = soup.find("input", attrs={"name": _ends(PASSWORD_FIELD)})
        form = password_input.find_parent("form")
        if form is None or not form.get("action"):
            form = soup.find("form", attrs={"action": True}) or form
        if form is None:
            raise ITULoginError("The girisv3 login page has no form.")
        data = _form_fields(form)
        names = {k.rsplit("$", 1)[-1]: k for k in data} | {
            i["name"].rsplit("$", 1)[-1]: i["name"] for i in form.find_all("input", attrs={"name": True})}
        if not all(f in names for f in (USERNAME_FIELD, PASSWORD_FIELD, LOGIN_BUTTON)):
            raise ITULoginError("The girisv3 login form has changed (username/password/button fields not found).")
        data[names[USERNAME_FIELD]] = self.username
        data[names[PASSWORD_FIELD]] = self._password
        button = form.find("input", attrs={"name": names[LOGIN_BUTTON]})
        data[names[LOGIN_BUTTON]] = button.get("value", "") if button else ""
        return self.http.post(urljoin(response.url, form.get("action") or response.url), data=data, timeout=LOGIN_TIMEOUT)

    def _select_identity(self, response: requests.Response, soup: BeautifulSoup) -> requests.Response:
        """Students with several ITU accounts: follow the link of the card whose status is 'aktif'."""
        log.info("Several ITU accounts found, selecting the active one.")
        for card in soup.select(".card-body"):
            rows = card.find_all("tr")
            if not rows:
                continue
            last = rows[-1].get_text(" ").lower()
            if "durum" in last and "aktif" in last:
                link = card.find("a", href=True)
                if link is None:
                    break
                href = link["href"]
                postback = re.match(r"javascript:__doPostBack\('([^']*)','([^']*)'\)", href)
                if postback:
                    form = soup.find("form")
                    data = _form_fields(form) if form else {}
                    data["__EVENTTARGET"], data["__EVENTARGUMENT"] = postback.groups()
                    action = urljoin(response.url, (form.get("action") if form else None) or response.url)
                    return self.http.post(action, data=data, timeout=LOGIN_TIMEOUT)
                return self.http.get(urljoin(response.url, href), timeout=LOGIN_TIMEOUT)
        raise ITULoginError("Couldn't find the active account on the identity selection page.")


# ----------------------------------------------------------------- helpers

def _ends(field: str):
    """Match an ASP.NET input name by its last part, e.g. 'ctl00$ContentPlaceHolder1$tbPassword'."""
    return lambda name: bool(name) and name.rsplit("$", 1)[-1] == field


def _form_fields(form) -> dict[str, str]:
    """Hidden and text inputs of a form with their current values (buttons are left out)."""
    data = {}
    for i in form.find_all("input", attrs={"name": True}):
        if (i.get("type") or "text").lower() in ("submit", "button", "image", "checkbox", "radio"):
            continue
        data[i["name"]] = i.get("value", "")
    return data


def _login_error(soup: BeautifulSoup) -> str:
    """The message girisv3 shows next to the form after a failed login, if it can be found."""
    for el in soup.select("[id*='lbl'], [id*='Message'], [id*='Hata'], .alert, .error, .validation-summary-errors"):
        text = " ".join(el.get_text(" ").split())
        if text:
            return text
    return "check the username and password"


def _auto_redirect(response: requests.Response, soup: BeautifulSoup):
    """
    Pages that only exist to move the browser on: a meta refresh, a JS `location =` redirect,
    or a form of hidden fields that the page submits itself. Returns (method, url, data) or None.
    """
    meta = soup.find("meta", attrs={"http-equiv": re.compile("refresh", re.I)})
    if meta and "url=" in (meta.get("content") or "").lower():
        url = meta["content"].split("=", 1)[1].strip(" '\"")
        return "GET", urljoin(response.url, url), None
    for script in soup.find_all("script"):
        match = re.search(r"(?:window\.|document\.)?location(?:\.href)?\s*=\s*['\"]([^'\"]+)['\"]", script.get_text())
        if match and not script.get("src"):
            return "GET", urljoin(response.url, match.group(1)), None
    for form in soup.find_all("form"):
        inputs = form.find_all("input")
        visible = [i for i in inputs if (i.get("type") or "text").lower() not in ("hidden", "submit")]
        if inputs and not visible and form.get("action"):
            method = (form.get("method") or "GET").upper()
            return method, urljoin(response.url, form["action"]), _form_fields(form)
    return None
