"""
Client for ITU Yardım (yardim.itu.edu.tr), the university help desk: search the frequently asked
questions (SSS) of every unit, read your help tickets, and open or answer tickets.

Everything is server-rendered ASP.NET WebForms. FAQ pages are public; tickets need the girisv3
login (`/Biletlerim.aspx` -> `/Login.aspx` -> girisv3). `create_ticket` and `reply_ticket` are
write methods: they send a message to university staff. See docs/yardim.md for the page map.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup, Tag

from itu_sdk._endpoint import endpoint
from itu_sdk.errors import YardimAPIError
from itu_sdk.session import ITUSession
from itu_sdk.sites.base import SiteClient

log = logging.getLogger(__name__)

YARDIM_BASE_URL = "https://yardim.itu.edu.tr"
TICKETS_PAGE = "/Biletlerim.aspx"
NEW_TICKET_PAGE = "/biletolustur.aspx"
_PM = "ctl00$ctl00$cphMain$pageMain$"


class YardimAPI(SiteClient):
    """ITU Yardım client: FAQ search and help tickets."""

    name = "yardim"
    base_url = YARDIM_BASE_URL
    login_url = f"{YARDIM_BASE_URL}{TICKETS_PAGE}"

    def __init__(self, session: ITUSession, timeout: float = 20) -> None:
        super().__init__(session, timeout)

    # -------------------------------------------------------------- login hooks

    def login_done(self, url: str) -> bool:
        return super().login_done(url) and "/login.aspx" not in url.lower()

    def session_expired(self, response: requests.Response) -> bool:
        return super().session_expired(response) or (
            response.url.startswith(self.base_url) and "/login.aspx" in response.url.lower()
        )

    def login(self) -> None:
        self.ensure_logged_in()

    # ------------------------------------------------------------------ FAQ (public)

    @endpoint("FAQ", path="GET /search.aspx?s=")
    def search_faq(self, query: str) -> list[dict]:
        """
        Search the frequently asked questions (SSS) of all units. Returns id, title, summary and unit;
        read the full answer with get_faq(id).
        """
        if not query.strip():
            raise ValueError("query must not be empty")
        soup = self._public("/search.aspx", params={"s": query.strip()})
        return _faq_list(soup)

    @endpoint("FAQ", path="GET /sss.aspx?id=")
    def get_faq(self, faq_id: str) -> dict:
        """One FAQ with its full answer text and links."""
        soup = self._public("/sss.aspx", params={"id": faq_id})
        title = soup.select_one("h1.text-info")
        if title is None or "/error.aspx" in str(soup.find("form").get("action", "")).lower():
            raise YardimAPIError(f"FAQ {faq_id!r} not found.")
        panel = title.find_parent("div", class_="panel") or title.parent
        body = panel.select_one("div.col-lg-12") or panel
        for el in body.find_all(["h4", "div"], class_=re.compile("br-|text-info")):
            el.decompose()
        unit = panel.select_one('.panel-footer a[href*="birim.aspx"]')
        links = _unique(a["href"] for a in body.select("a[href]") if a["href"].startswith("http"))
        return {
            "id": faq_id,
            "title": _clean(title.get_text(" ")),
            "answer": _paragraphs(body),
            "links": links,
            "unit": _clean(unit.get_text(" ")) if unit else "",
            "unit_id": _qs_int(unit["href"], "birim") if unit else None,
        }

    @endpoint("FAQ", path="GET /search.aspx")
    def get_units(self) -> list[dict]:
        """The units (birim) that answer questions, with their ids (used by get_unit_faqs and tickets)."""
        soup = self._public("/search.aspx")  # the side menu lists every unit
        units: dict[int, str] = {}
        for a in soup.select('a[href*="birim.aspx?birim="]'):
            uid = _qs_int(a["href"], "birim")
            name = _clean(a.get("title") or a.get_text(" "))
            if uid is not None and name and (uid not in units or len(name) > len(units[uid])):
                units[uid] = name
        return [{"id": k, "name": v} for k, v in sorted(units.items(), key=lambda kv: kv[1])]

    @endpoint("FAQ", path="GET /birim.aspx?birim=")
    def get_unit_faqs(self, unit_id: int) -> list[dict]:
        """The FAQs published by one unit (ids from get_units)."""
        soup = self._public("/birim.aspx", params={"birim": unit_id})
        return _faq_list(soup)

    # ------------------------------------------------------------------ tickets (login)

    @endpoint("Tickets", path=f"GET {TICKETS_PAGE}")
    def get_tickets(self, all_pages: bool = True) -> list[dict]:
        """Your help tickets (yardım biletleri): number, subject, status, last action and creation dates."""
        r = self._send("GET", TICKETS_PAGE)
        soup = BeautifulSoup(r.text, "html.parser")
        tickets = _ticket_rows(soup)
        seen = {t["id"] for t in tickets}
        for _ in range(50):
            if not all_pages or not soup.find("a", id=re.compile(r"pageMain_lbNext$")):
                break
            soup = self._postback(TICKETS_PAGE, soup, _PM + "lbNext")
            new = [t for t in _ticket_rows(soup) if t["id"] not in seen]
            if not new:
                break
            seen.update(t["id"] for t in new)
            tickets += new
        return tickets

    @endpoint("Tickets", path="GET /itubilet.aspx?id=")
    def get_ticket(self, ticket_id: int) -> dict:
        """One ticket: unit, category, status and the whole conversation (oldest first)."""
        soup = self._ticket_page(ticket_id)
        info: dict[str, str] = {}
        messages: list[dict] = []
        for table in soup.find_all("table"):
            head = _clean(table.find("th").get_text(" ")) if table.find("th") else ""
            if "Bilgileri" in head:
                for tr in table.find_all("tr"):
                    tds = tr.find_all("td")
                    if len(tds) >= 2:
                        info[_clean(tds[0].get_text(" "))] = _clean(tds[1].get_text(" "))
            elif "Yapılan" in head:
                for tr in table.select("tbody tr") or table.find_all("tr")[1:]:
                    messages.append(_message(tr))
        if not info:
            raise YardimAPIError(f"Ticket {ticket_id} not found.")
        title = soup.select_one("h1.text-info")
        messages.reverse()
        return {
            "id": int(info.get("Bilet No") or ticket_id),
            "title": _clean(title.get_text(" ")) if title else "",
            "unit": info.get("İlgili Birim", ""),
            "category": info.get("Kategori", ""),
            "subcategory": info.get("Alt Kategori", ""),
            "status": info.get("Durumu", ""),
            "can_reply": _reply_form(soup) is not None,
            "messages": messages,
        }

    @endpoint("Tickets", path=f"GET {NEW_TICKET_PAGE}?birim=")
    def get_ticket_categories(self, unit_id: int, category_id: int | None = None) -> list[dict]:
        """
        The categories you can open a ticket under for a unit, or, with category_id, that category's
        sub-categories. Needed for create_ticket.
        """
        soup = self._new_ticket_form(unit_id, category_id)
        name = "CtrlTalepAltKonusuId" if category_id else "CtrlTalepKonusuId"
        sel = soup.find("select", attrs={"name": re.compile(name + "$")})
        if sel is None:
            raise YardimAPIError(f"No ticket form for unit {unit_id}.")
        return [
            {"id": int(o["value"]), "name": _clean(o.get_text(" "))}
            for o in sel.find_all("option")
            if o.get("value", "0") not in ("", "0")
        ]

    @endpoint("Tickets", write=True, path=f"POST {NEW_TICKET_PAGE}")
    def create_ticket(
        self, unit_id: int, category_id: int, subcategory_id: int, title: str, question: str
    ) -> dict:
        """
        Open a new help ticket (sends the question to the unit's staff; they answer by e-mail and on the
        ticket). Ids from get_units and get_ticket_categories. Returns the new ticket number.
        """
        if not title.strip() or not question.strip():
            raise ValueError("title and question must not be empty")
        soup = self._new_ticket_form(unit_id, category_id)
        form = soup.find("form")
        data = _form_fields(form)
        sub = _field(form, "CtrlTalepAltKonusuId")
        options = [o.get("value") for o in sub.find_all("option")] if sub else []
        if str(subcategory_id) not in options:
            raise YardimAPIError(f"Sub-category {subcategory_id} is not in category {category_id}.")
        data[_field(form, "CtrlTalepKonusuId")["name"]] = str(category_id)
        data[sub["name"]] = str(subcategory_id)
        data[_field(form, "CtrlTitle")["name"]] = title
        data[_field(form, "CtrlDescription")["name"]] = question
        submit = _field(form, "btnSubmit")
        data[submit["name"]] = submit.get("value", "")
        data["__EVENTTARGET"] = ""
        r = self._send("POST", self._form_url(form, NEW_TICKET_PAGE), data=data)
        m = re.search(r"Bilet numaran\w*\s+(\d+)", BeautifulSoup(r.text, "html.parser").get_text(" "))
        if "biletolusturuldu" not in r.url.lower() and not m:
            raise YardimAPIError("Ticket was not created: " + _page_error(r.text), r.status_code)
        return {"id": int(m.group(1)) if m else None, "created": True}

    @endpoint("Tickets", write=True, path="POST /itubilet.aspx?id=")
    def reply_ticket(self, ticket_id: int, message: str) -> dict:
        """Add a message to one of your open tickets (staff are notified)."""
        if not message.strip():
            raise ValueError("message must not be empty")
        soup = self._ticket_page(ticket_id)
        form = _reply_form(soup)
        if form is None:
            raise YardimAPIError(f"Ticket {ticket_id} can't be answered (it is closed or archived).")
        data = _form_fields(form)
        data[_field(form, "CtrlDescription")["name"]] = message
        submit = _field(form, "btnSubmit")
        data[submit["name"]] = submit.get("value", "")
        data["__EVENTTARGET"] = ""
        r = self._send("POST", self._form_url(form, f"/itubilet.aspx?id={ticket_id}"), data=data)
        if r.status_code >= 400:
            raise YardimAPIError("Reply failed: " + _page_error(r.text), r.status_code)
        return {"id": ticket_id, "sent": True}

    # ------------------------------------------------------------------ helpers

    def _public(self, path: str, params: dict | None = None) -> BeautifulSoup:
        """FAQ pages don't need a login: use the shared session without forcing one."""
        r = self.session.http.get(self.url(path), params=params, timeout=self.timeout)
        if r.status_code >= 400:
            raise YardimAPIError(f"GET {path} failed", r.status_code)
        return BeautifulSoup(r.text, "html.parser")

    def _ticket_page(self, ticket_id: int) -> BeautifulSoup:
        r = self._send("GET", "/itubilet.aspx", params={"id": ticket_id})
        if r.status_code >= 400:
            raise YardimAPIError(f"Ticket {ticket_id} failed to load", r.status_code)
        return BeautifulSoup(r.text, "html.parser")

    def _new_ticket_form(self, unit_id: int, category_id: int | None) -> BeautifulSoup:
        params = {"birim": unit_id, "kid": category_id or 0, "akid": 0}
        r = self._send("GET", NEW_TICKET_PAGE, params=params)
        if "biletolustur" not in r.url.lower():
            raise YardimAPIError(f"Unit {unit_id} doesn't accept tickets (sent to {urlparse(r.url).path}).")
        soup = BeautifulSoup(r.text, "html.parser")
        if category_id:
            form = soup.find("form")
            sel = _field(form, "CtrlTalepKonusuId")
            sub = _field(form, "CtrlTalepAltKonusuId")
            has_subs = sub is not None and any(o.get("value") not in ("", "0") for o in sub.find_all("option"))
            if sel is not None and not has_subs:
                extra = {sel["name"]: str(category_id)}
                soup = self._postback(self._form_url(form, NEW_TICKET_PAGE), soup, sel["name"], extra)
        return soup

    def _postback(self, path: str, soup: BeautifulSoup, target: str, extra: dict | None = None) -> BeautifulSoup:
        form = soup.find("form")
        data = _form_fields(form)
        data.update(extra or {})
        data["__EVENTTARGET"] = target
        data["__EVENTARGUMENT"] = ""
        r = self._send("POST", path, data=data)
        return BeautifulSoup(r.text, "html.parser")

    def _form_url(self, form: Tag, default: str) -> str:
        action = (form.get("action") or "").lstrip(".")
        return action if action.startswith("/") else default


# ---------------------------------------------------------------------- parsing


def _faq_list(soup: BeautifulSoup) -> list[dict]:
    out = []
    for body in soup.select("div.panel-body"):
        link = body.select_one('a[href*="sss.aspx?id="]')
        h = body.find("h3")
        if link is None or h is None:
            continue
        panel = body.parent
        unit = panel.select_one('.panel-footer a[href*="birim.aspx"]') if panel else None
        summary = body.select_one("div.row")
        out.append({
            "id": (parse_qs(urlparse(link["href"]).query).get("id") or [""])[0],
            "title": _clean(h.get_text(" ")),
            "summary": _clean(summary.get_text(" "))[:300] if summary else "",
            "unit": _clean(unit.get_text(" ")) if unit else "",
            "unit_id": _qs_int(unit["href"], "birim") if unit else None,
        })
    return out


def _ticket_rows(soup: BeautifulSoup) -> list[dict]:
    table = soup.select_one("table.table-bordered")
    if table is None:
        return []
    rows = []
    for tr in table.select("tbody tr") or table.find_all("tr")[1:]:
        tds = tr.find_all("td")
        if len(tds) < 5:
            continue
        rows.append({
            "id": int(_clean(tds[0].get_text(" "))),
            "subject": _clean(tds[1].get_text(" ")),
            "status": _clean(tds[2].get_text(" ")),
            "last_action": _date(tds[3].get_text(" ")),
            "created": _date(tds[4].get_text(" ")),
        })
    return rows


def _message(tr: Tag) -> dict:
    tds = tr.find_all("td")
    who_td = tds[0] if tds else tr
    author = who_td.find("strong")
    author_name = _clean(author.get_text(" ")) if author else ""
    rest = _clean(who_td.get_text(" "))
    if author_name and rest.startswith(author_name):
        rest = rest[len(author_name):].strip()
    body = _paragraphs(tds[1]) if len(tds) > 1 else ""
    # status changes read "Yardım bileti <unit> birimi tarafından @<date> tarihinde <status>."
    m = re.search(r"bileti\s+(.+?)\s+(?:birimi\s+)?tarafından\s+@?(.+?)\s+tarihinde\s+(.+?)\.?$",
                  _clean(tr.get_text(" ")))
    if m:
        return {"type": "status", "status": m.group(3), "by": m.group(1), "date": _date(m.group(2))}
    return {"type": "message", "author": author_name, "date": _date(rest) if rest else "", "text": body}


def _reply_form(soup: BeautifulSoup) -> Tag | None:
    form = soup.find("form")
    if form and _field(form, "CtrlDescription") is not None and _field(form, "btnSubmit") is not None:
        return form
    return None


def _field(form: Tag, suffix: str) -> Tag | None:
    return form.find(attrs={"name": re.compile(r"\$" + re.escape(suffix) + "$")})


def _form_fields(form: Tag) -> dict[str, str]:
    data = {}
    for i in form.find_all("input", attrs={"name": True}):
        if (i.get("type") or "text").lower() in ("submit", "button", "image", "checkbox", "radio", "file"):
            continue
        data[i["name"]] = i.get("value", "")
    for t in form.find_all("textarea", attrs={"name": True}):
        data[t["name"]] = t.get_text()
    for sel in form.find_all("select", attrs={"name": True}):
        opt = sel.find("option", selected=True) or sel.find("option")
        data[sel["name"]] = opt.get("value", "") if opt else ""
    return data


def _paragraphs(el: Tag) -> str:
    parts = [_clean(p.get_text(" ")) for p in el.find_all(["p", "li"]) if not p.find(["p", "li"])]
    parts = [p for p in parts if p]
    return "\n".join(parts) if parts else _clean(el.get_text(" "))


def _page_error(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for sel in (".alert", ".text-danger", ".validation-summary-errors", "span[style*='color:Red']"):
        el = soup.select_one(sel)
        if el and _clean(el.get_text(" ")):
            return _clean(el.get_text(" "))
    return "the site returned the form again"


def _date(text: str) -> str:
    """Yardım prints dates as MM/DD/YYYY HH:MM:SS; return ISO 8601."""
    text = _clean(text).lstrip("@").strip()
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).isoformat()
        except ValueError:
            pass
    return text


def _qs_int(href: str, key: str) -> int | None:
    v = (parse_qs(urlparse(href).query).get(key) or [""])[0]
    return int(v) if v.isdigit() else None


def _unique(items) -> list:
    return list(dict.fromkeys(items))


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())
