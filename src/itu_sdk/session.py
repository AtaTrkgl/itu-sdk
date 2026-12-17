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
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Callable
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from itu_sdk.errors import IdentityChoiceRequired, ITULoginError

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


@dataclass
class Identity:
    """One card on Kepler's identity page (Kimlik Seçim): a student record, i.e. one major/programme."""
    student_no: str     # "070230329" (Öğrenci No)
    programme: str      # "İşletme Mühendisliği (Ing.)" (Bölüm)
    level: str          # "Lisans" (Seviye)
    status: str         # "Aktif", "Transfer-Merkezi.Y.aynı ünv.", ... (Durum)
    role: str           # "ogrenci" (yetkiAnahtari)
    href: str           # /login/SetIdentity?... link that selects it

    @property
    def active(self) -> bool:
        return "aktif" in self.status.lower()

    def label(self) -> str:
        parts = [self.programme or self.role, self.level, self.student_no]
        text = " · ".join(p for p in parts if p)
        return f"{text} ({self.status})" if self.status else text

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "href"} | {"active": self.active}


IdentityChooser = Callable[[list[Identity]], "Identity | None"]


class ITUSession:
    """
    Credentials plus one cookie jar for all ITU sites.

        session = ITUSession(username, password)
        session.login(kepler, ninova)   # logs in to both, posting the password once
        session.http.get(...)           # requests.Session with every site's cookies
    """

    def __init__(
        self, username: str, password: str, student_no: str | None = None,
        choose_identity: IdentityChooser | None = None,
    ) -> None:
        self.username = username
        self._password = password
        # Accounts with several student records (changed major, double major) get an identity page after login.
        # student_no picks one; otherwise choose_identity(identities) is asked; otherwise IdentityChoiceRequired.
        self.student_no = (student_no or "").strip() or None
        self.choose_identity = choose_identity
        self.identities: list[Identity] = []       # the choices seen on the last identity page
        self.identity: Identity | None = None       # the one that was picked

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
            return {"username": self.username, "student_no": self.student_no, "cookies": cookies,
                    "logged_in": sorted(self._logged_in)}

    def load_state(self, state: dict) -> bool:
        """
        Restore what export_state() returned. Ignored (returns False) if it belongs to another user.
        Restored sites count as logged in; if their cookies have expired, the first request
        gets bounced to girisv3 and SiteClient logs in again automatically.
        """
        if not state or state.get("username") != self.username:
            return False
        if self.student_no and state.get("student_no") != self.student_no:
            return False  # those cookies belong to another identity (major)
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
        """girisv3, or Kepler's identity page (still part of logging in, even though it's on obs.itu.edu.tr)."""
        return LOGIN_HOST in url or "/login/SelectIdentity" in url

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
                elif "/login/SelectIdentity" in response.url:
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
        """
        Kepler's "Kimlik Seçim" page: the account has several student records (e.g. the old and the new major
        after a transfer, or a double major). Pick the one in `student_no`, else ask `choose_identity`,
        else raise IdentityChoiceRequired so the caller can ask the user.
        """
        identities = parse_identities(soup, response.url)
        self.identities = identities
        if not identities:
            raise ITULoginError("Kepler asked to choose an identity, but none could be read from the page.")
        chosen = None
        if self.student_no:
            chosen = next((i for i in identities if i.student_no == self.student_no), None)
            if chosen is None:
                raise IdentityChoiceRequired(
                    f"This account has no identity with student number {self.student_no}. "
                    f"Choose one of: {_describe(identities)}", identities)
        elif len(identities) == 1:
            chosen = identities[0]
        elif self.choose_identity is not None:
            chosen = self.choose_identity(identities)
            if chosen not in identities:
                raise IdentityChoiceRequired("No identity (major) was chosen.", identities)
        else:
            raise IdentityChoiceRequired(
                f"This account has {len(identities)} identities (majors); choose one: {_describe(identities)}. "
                "Run `itu identity <student no>` (Python: ItuSDK(..., student_no=...)).", identities)
        log.info("Selecting identity %s.", chosen.student_no or chosen.role)
        self.identity, self.student_no = chosen, chosen.student_no or self.student_no
        return self.http.get(chosen.href, timeout=LOGIN_TIMEOUT)


def parse_identities(soup: BeautifulSoup, base_url: str) -> list[Identity]:
    """The identity cards of Kepler's /login/SelectIdentity page."""
    identities = []
    seen = set()
    for link in soup.select('a[href*="SetIdentity"]'):
        href = urljoin(base_url, link["href"])
        if href in seen:
            continue
        seen.add(href)
        card = link.find_parent(class_=re.compile(r"\bcard\b")) or link.parent
        fields = {}
        for row in card.find_all("tr"):
            cells = row.find_all(["th", "td"])
            if len(cells) >= 2:
                key = _fold_key(cells[0].get_text(" "))
                fields[key] = " ".join(cells[1].get_text(" ").split())
        query = parse_qs(urlparse(href).query)
        identities.append(Identity(
            student_no=fields.get("ogrenci no") or (query.get("ogrNo") or [""])[0],
            programme=fields.get("bolum") or fields.get("program") or "",
            level=fields.get("seviye", ""),
            status=fields.get("durum", ""),
            role=(query.get("yetkiAnahtari") or [""])[0],
            href=href,
        ))
    return identities


def _fold_key(text: str) -> str:
    text = " ".join(text.split()).strip(" :").lower()
    return text.translate(str.maketrans("çğıöşüİ", "cgiosui")).replace("i̇", "i")


def _describe(identities: list[Identity]) -> str:
    return "; ".join(i.label() for i in identities)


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
