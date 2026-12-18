"""
Client for ITU Portal (portal.itu.edu.tr): cafeteria menu, campus card, notifications, internet quota,
dormitory, scholarships, parking, internships, account and contact details.

Portal is a mix of two things:
- the home page's JSON page methods at /apps/default/service/service.aspx/<Method> (GET, query values
  JSON-encoded, answer wrapped in {"d": ...}), used for the menu, card balance, notifications, ...;
- server-rendered ASP.NET pages, parsed here into sections of tables (see `_page_sections`).

Read-only: nothing here posts forms (applications, subscriptions, VPN accounts are left to the website).
See docs/portal.md for the page map.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from typing import Any

import requests
from bs4 import BeautifulSoup, Tag

from itu_sdk._endpoint import endpoint
from itu_sdk.errors import PortalAPIError
from itu_sdk.session import ITUSession
from itu_sdk.sites.base import SiteClient

log = logging.getLogger(__name__)

PORTAL_BASE_URL = "https://portal.itu.edu.tr"
SERVICE = "/apps/default/service/service.aspx"
INTERNSHIP_PAGE = "/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx"
MEALS = {"lunch": "itu-ogle-yemegi-genel", "dinner": "itu-aksam-yemegi-genel"}
_MEAL_ALIASES = {"ogle": "lunch", "öğle": "lunch", "noon": "lunch", "aksam": "dinner", "akşam": "dinner",
                 "evening": "dinner", "supper": "dinner"}


class PortalAPI(SiteClient):
    """Read-only ITU Portal client."""

    name = "portal"
    base_url = PORTAL_BASE_URL
    login_url = f"{PORTAL_BASE_URL}/apps/default/"

    def __init__(self, session: ITUSession, timeout: float = 20) -> None:
        super().__init__(session, timeout)

    # -------------------------------------------------------------- login hooks

    def login_done(self, url: str) -> bool:
        return super().login_done(url) and "/login.aspx" not in url.lower()

    def session_expired(self, response: requests.Response) -> bool:
        url = response.url.lower()
        # Expired page methods bounce to /public/error.aspx?type=401 ("Yetkisiz Erişim!"), not to the login page.
        return super().session_expired(response) or (
            response.url.startswith(self.base_url)
            and ("/login.aspx" in url or ("/error.aspx" in url and "type=401" in url))
        )

    def login(self) -> None:
        self.ensure_logged_in()

    # ------------------------------------------------------------------ home (JSON)

    @endpoint("Campus life", path="GET service.aspx/GetFoodMenu2")
    def get_food_menu(self, day: str | None = None, meal: str = "lunch") -> dict:
        """
        The cafeteria (yemekhane) menu: dishes with type, portion weight and allergens, plus total kcal.

        day:  "2026-12-17", "17.12.2026", "today" or "tomorrow" (default today)
        meal: "lunch" (öğle) or "dinner" (akşam)
        """
        when = _parse_day(day)
        key = MEALS.get(_MEAL_ALIASES.get(meal.strip().lower(), meal.strip().lower()))
        if key is None:
            raise ValueError(f"meal must be one of: {', '.join(MEALS)}")
        d = self._service("GetFoodMenu2", notIncludeKey="", ogunKey=key, date=when.strftime("%d.%m.%Y"))
        foods = []
        for f in d.get("FoodList") or []:
            effects = f.get("FoodSideEffectInformationList") or []
            foods.append({
                "name": f.get("FoodName"), "type": f.get("FoodType"), "weight_g": _num(f.get("TotalWeight")),
                "allergens": _unique(_clean(a.get("SideEffectNameEN") or a.get("SideEffectName")) for a in effects),
                "allergens_tr": _unique(_clean(a.get("SideEffectName")) for a in effects),
            })
        return {"date": when.isoformat(), "meal": "lunch" if key == MEALS["lunch"] else "dinner",
                "total_kcal": _num(d.get("MenuTotalKcal")), "foods": foods}

    @endpoint("Campus card", path="GET service.aspx/GetBalance")
    def get_card_balance(self) -> dict:
        """Campus card (Kampüs Kart) balance and the latest transactions."""
        info = self._service("GetBalance").get("BalanceInformation") or {}
        return {
            "balance": _num(info.get("Balance")), "card_number": info.get("ITUNumber"),
            "as_of": info.get("BalanceGetDate"),
            "recent": [{"type": t.get("TypeName"), "amount": _num(t.get("TransactionAmount")),
                        "balance_after": _num(t.get("Balance"))} for t in info.get("Transitions") or []],
        }

    @endpoint("Notifications", path="GET service.aspx/GetNotification")
    def get_notifications(self, all: bool = False) -> list[dict]:
        """Portal notifications (bildirimler): title, text, date, read flag. all=True includes read ones."""
        d = self._service("GetNotification", all=bool(all))
        return [{"id": n.get("ObjectId"), "title": n.get("Title"), "summary": n.get("SummaryText"),
                 "text": _text(n.get("ContentText")), "date": n.get("CreateDate"), "ago": n.get("BeforeCreateDate"),
                 "read": bool(n.get("IsRead"))} for n in d.get("NotificationInformationList") or []]

    @endpoint("Campus life", path="GET service.aspx/GetEtkinlik")
    def get_events(self) -> list[dict]:
        """Upcoming campus events shown on the Portal home page: name, description, link."""
        d = self._service("GetEtkinlik")
        return [{"id": e.get("ObjectId"), "name": e.get("EtkinlikAdi"), "description": _text(e.get("EtkinlikAciklamasi")),
                 "url": e.get("URL")} for e in d.get("EtkinlikInformationList") or []]

    @endpoint("Account", path="GET service.aspx/GetQuota")
    def get_internet_quota(self) -> dict:
        """Campus internet (wireless) data quota: used, total and percentage."""
        q = self._service("GetQuota").get("KotaInformation") or {}
        return {"used": q.get("KotaKullanilan"), "total": q.get("KotaTotal"), "percent": _num(q.get("KotaYuzde")),
                "as_of": q.get("KotaGetDate")}

    @endpoint("Account", path="GET service.aspx/GetYardim")
    def get_help_tickets(self) -> list[dict]:
        """Your IT help desk (yardım masası) tickets: title, state, age, link."""
        d = self._service("GetYardim")
        return [{"title": t.get("Title"), "state": t.get("TicketStateName"), "ago": t.get("BeforeCreateDate"),
                 "url": t.get("URL")} for t in d.get("YardimInformationList") or []]

    # ------------------------------------------------------------------ pages (HTML)

    @endpoint("Campus card", path="/apps/hizmetler/kart-hizmetleri/kart-islemleri.aspx")
    def get_card_transactions(self) -> list[dict]:
        """Campus card transaction history, grouped by month: type, amount, balance after, date."""
        return self._page_sections("/apps/hizmetler/kart-hizmetleri/kart-islemleri.aspx")

    @endpoint("Account", path="/apps/profil/itu-giris/hesap.aspx")
    def get_account_info(self) -> list[dict]:
        """Your ITU account(s) (Hesap Bilgileri): username, account type, linked logins."""
        return self._page_sections("/apps/profil/itu-giris/hesap.aspx")

    @endpoint("Account", path="/apps/profil/rehber-bilgileri.aspx")
    def get_directory_info(self) -> list[dict]:
        """What the ITU directory (rehber) shows about you: phones, addresses, e-mail, social media."""
        return self._page_sections("/apps/profil/rehber-bilgileri.aspx")

    @endpoint("Campus card", path="/apps/profil/kart-secimi.aspx")
    def get_id_cards(self) -> list[dict]:
        """Your ITU ID cards (Kimlik Kartlarım): card status, card type, unit, department."""
        return self._page_sections("/apps/profil/kart-secimi.aspx")

    @endpoint("Student", path="/apps/yurt")
    def get_dormitory(self) -> list[dict]:
        """Dormitory (yurt) information and applications: term, dorm, status, room type."""
        return self._page_sections("/apps/yurt")

    @endpoint("Student", path="/apps/ogrenci/burs-islemleri/")
    def get_scholarship_applications(self) -> list[dict]:
        """Your scholarship (burs) applications: faculty, stage, status, date."""
        return self._page_sections("/apps/ogrenci/burs-islemleri/")

    @endpoint("Internship", path="/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx")
    def get_internships(self) -> list[dict]:
        """Your registered internships (staj): company, dates, status and documents."""
        return self._page_sections("/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx")

    @endpoint("Internship", path="/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx")
    def get_internship_documents(self) -> list[dict]:
        """
        Downloadable internship documents on Staj Bilgileri: SGK entry/exit documents (kind "sgk"), blank
        Turkish/English forms to fill in (kind "form": application documents, Ek-2, Ek-3, Ek-4, ...) and files
        you uploaded (kind "uploaded"). Each has a `target` for download_internship_document.
        """
        soup = self._get_html(INTERNSHIP_PAGE)
        return _internship_documents(soup)

    @endpoint("Internship", path="POST staj-bilgileri.aspx (postback)")
    def download_internship_document(self, target: str) -> tuple[str, bytes]:
        """
        Download one internship document: `target` from get_internship_documents. Returns (filename, bytes);
        the CLI saves it to your Downloads folder. Read-only: only download buttons are allowed.
        """
        soup = self._get_html(INTERNSHIP_PAGE)
        docs = {d["target"]: d for d in _internship_documents(soup)}
        if target not in docs:
            raise ValueError(f"Not a download on Staj Bilgileri: {target!r}. See get_internship_documents.")
        form = soup.find("form")
        if form is None:
            raise PortalAPIError("Staj Bilgileri has no form to post.")
        data = _form_fields(form)
        control, type_id, staj_id = (target.split("|") + ["", ""])[:3]
        hidden = {name.rsplit("$", 1)[-1]: name for name in data}
        if type_id:
            data[hidden.get("hfStajBelgeTuruId", "ctl00$MainContent$hfStajBelgeTuruId")] = type_id
            data[hidden.get("hfStajId", "ctl00$MainContent$hfStajId")] = staj_id
        if control == "uploaded":
            button = form.find(attrs={"name": re.compile(r"btnBelgeIndir$")})
            if button is None:
                raise PortalAPIError("The download button for uploaded files is missing on Staj Bilgileri.")
            data[button["name"]] = button.get("value", "")
            data["__EVENTTARGET"], data["__EVENTARGUMENT"] = "", ""
        else:
            data["__EVENTTARGET"], data["__EVENTARGUMENT"] = control, ""
        response = self._send("POST", INTERNSHIP_PAGE, data=data)
        if response.status_code != 200:
            raise PortalAPIError(f"Internship document download: HTTP {response.status_code}", response.status_code)
        kind = response.headers.get("Content-Type", "")
        disposition = response.headers.get("Content-Disposition", "")
        if "text/html" in kind and "attachment" not in disposition.lower():
            raise PortalAPIError("Portal answered with a page instead of a file (the document may not exist yet).")
        name = _filename(disposition) or f"{docs[target]['document'] or 'staj-belgesi'}{_extension(kind)}"
        return name, response.content

    @endpoint("Internship", path="/apps/ogrenci/staj-islemleri/staj-duyuru.aspx")
    def get_internship_announcements(self) -> list[dict]:
        """Internship announcements (staj duyuruları) from your faculty."""
        return self._page_sections("/apps/ogrenci/staj-islemleri/staj-duyuru.aspx")

    @endpoint("Campus life", path="/apps/hizmetler/otopark-hizmetleri/otopark-aboneligi.aspx")
    def get_parking_subscriptions(self) -> list[dict]:
        """Parking (otopark) subscriptions, active and past: plate, type, unit, valid until."""
        return self._page_sections("/apps/hizmetler/otopark-hizmetleri/otopark-aboneligi.aspx")

    # ------------------------------------------------------------------ core

    def _service(self, method: str, **params: Any) -> dict:
        """Call a home page method: GET service.aspx/<method>?k=<json value>. Returns the unwrapped "d"."""
        query = {k: json.dumps(v, ensure_ascii=False) for k, v in params.items()}
        response = self._send("GET", f"{SERVICE}/{method}", params=query,
                              headers={"Content-Type": "application/json; charset=utf-8",
                                       "Accept": "application/json"})
        if response.status_code != 200:
            raise PortalAPIError(f"Portal {method}: HTTP {response.status_code}", response.status_code)
        try:
            data = response.json()
        except ValueError:
            raise PortalAPIError(f"Portal {method} did not return JSON.", response.status_code) from None
        d = data.get("d", data) if isinstance(data, dict) else data
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except ValueError:
                pass
        if isinstance(d, dict) and d.get("StatusCode") not in (None, 0, 200) and not _has_payload(d):
            raise PortalAPIError(f"Portal {method}: {d.get('ResultMessage') or d.get('StatusCode')}", 200)
        return d if isinstance(d, dict) else {"value": d}

    def _get_html(self, path: str) -> BeautifulSoup:
        response = self._send("GET", path)
        if response.status_code != 200:
            raise PortalAPIError(f"GET {path}: HTTP {response.status_code}", response.status_code)
        return BeautifulSoup(response.text, "html.parser")

    def _page_sections(self, path: str) -> list[dict]:
        return page_sections(self._get_html(path))


# ----------------------------------------------------------------- parsing

def page_sections(soup: BeautifulSoup) -> list[dict]:
    """
    A Portal page as [{"title", "rows" | "fields" | "text"}]: every table under the nearest heading above it.
    Tables with a header row become `rows` (list of dicts); two-column tables become `fields` (dict).
    """
    root = (soup.select_one(".content-wrapper") or soup.select_one("main") or soup.select_one("#content")
            or soup.body or soup)
    for junk in root.select("script, style, nav, header, footer, .navbar, .modal, .sidebar, .main-sidebar"):
        junk.decompose()
    sections: list[dict] = []
    title = ""
    for el in root.find_all(["h1", "h2", "h3", "h4", "h5", "legend", "table"]):
        if el.name != "table":
            text = _clean(el.get_text(" "))
            if text:
                title = text
            continue
        if el.find_parent("table"):
            continue  # nested tables are read as part of their parent's cells
        parsed = _table(el)
        if parsed:
            sections.append({"title": title, **parsed})
    return sections


def _table(table: Tag) -> dict | None:
    rows = [r for r in table.find_all("tr") if r.find_parent("table") is table]
    headers: list[str] = []
    body = rows
    if rows and rows[0].find("th") and not rows[0].find("td"):
        headers = [_clean(c.get_text(" ")) for c in rows[0].find_all(["th", "td"])]
        body = rows[1:]
    if headers and len(headers) > 1:
        out = []
        for r in body:
            cells = [_cell(c) for c in r.find_all(["td", "th"])]
            if not any(cells):
                continue
            if len(cells) == 1 and len(headers) > 1:  # "no records" style row
                out.append({"note": cells[0]})
                continue
            out.append({h or f"col{i + 1}": v for i, (h, v) in enumerate(zip(headers, cells))})
        return {"rows": out}
    fields: dict[str, Any] = {}
    extra: list[list[str]] = []
    for r in body:
        cells = [_cell(c) for c in r.find_all(["td", "th"])]
        cells = [c for c in cells if c != ""]
        if len(cells) == 2:
            fields[cells[0].rstrip(" :")] = cells[1]
        elif len(cells) > 2 and len(cells) % 2 == 0:
            for k, v in zip(cells[::2], cells[1::2]):
                fields[k.rstrip(" :")] = v
        elif cells:
            extra.append(cells)
    if fields:
        return {"fields": fields, **({"other": extra} if extra else {})}
    if extra:
        return {"rows": [{"cells": c} for c in extra]}
    return None


def _cell(cell: Tag) -> str:
    link = cell.find("a", href=True)
    text = _clean(cell.get_text(" "))
    href = link["href"] if link else ""
    if href and not href.startswith(("javascript", "#")) and not text:
        return href
    return text


def _internship_documents(soup: BeautifulSoup) -> list[dict]:
    """
    Download controls of Staj Bilgileri. Three kinds (see docs/portal.md):
      sgk       SGK entry/exit documents: plain postback of the link
      form      blank Turkish/English form templates: postback with hfStajBelgeTuruId + hfStajId set
      uploaded  a file you uploaded earlier ("buradan"/"here" links): hidden fields + the btnBelgeIndir button
    `target` encodes what to post: "<postback target>|<type id>|<internship id>" or "uploaded|<type id>|<internship id>".
    """
    docs, seen = [], set()

    def add(target: str, el: Tag, kind: str, language: str, label: str) -> None:
        if target in seen:
            return
        seen.add(target)
        row = el.find_parent("tr")
        cells = row.find_all("td") if row else []
        document = _clean(cells[1].get_text(" ")) if len(cells) > 1 else ""
        if kind == "sgk":
            document = "SGK " + ("İşe Giriş Belgesi" if "IseGiris" in target else "İşten Çıkış Belgesi")
        heading = el.find_previous(lambda t: t.name in ("h2", "h3", "h4", "h5", "div", "span")
                                   and "Stajı" in t.get_text() and len(t.get_text()) < 120)
        uploaded_at = re.search(r"(\d{2}\.\d{2}\.\d{4}(?:\s+\d{2}:\d{2})?)", document)
        docs.append({
            "target": target, "kind": kind, "language": language, "label": label,
            "internship": re.sub(r"\s*Genel Bilgileri.*$", "", _clean(heading.get_text(" "))) if heading else "",
            "document": re.split(r"\s+\d{2}\.\d{2}\.\d{4}", document)[0][:80],
            **({"uploaded_at": uploaded_at.group(1)} if kind == "uploaded" and uploaded_at else {}),
        })

    for el in soup.find_all("a", href=True):
        match = re.match(r"javascript:__doPostBack\('([^']+)'", el["href"])
        classes = el.get("class") or []
        type_id = _data(el, "data-staj-belge-turu-id")
        staj_id = _data(el, "data-object-id")
        if match and match.group(1).endswith(("lbSGKIseGirisBelgesiIndir", "lbSGKIstenCikisBelgesiIndir")):
            add(match.group(1), el, "sgk", "", _clean(el.get_text(" ")))
        elif match and re.search(r"\$btn(Turkce|Ingilizce)Form$", match.group(1)) and type_id and staj_id:
            language = "en" if "Ingilizce" in match.group(1) else "tr"
            add(f"{match.group(1)}|{type_id}|{staj_id}", el, "form", language, _clean(el.get_text(" ")))
        elif "aDownloadFormLink" in classes and type_id and staj_id:
            add(f"uploaded|{type_id}|{staj_id}", el, "uploaded", "", "uploaded file")
    return docs


def _data(el: Tag, attr: str) -> str:
    """A data-* attribute from the element or its nearest ancestor that has it."""
    if el.get(attr):
        return el[attr]
    parent = el.find_parent(attrs={attr: True})
    return parent[attr] if parent else ""


def _form_fields(form: Tag) -> dict[str, str]:
    data = {}
    for i in form.find_all("input", attrs={"name": True}):
        if (i.get("type") or "text").lower() in ("submit", "button", "image", "checkbox", "radio", "file"):
            continue
        data[i["name"]] = i.get("value", "")
    for sel in form.find_all("select", attrs={"name": True}):
        opt = sel.find("option", selected=True) or sel.find("option")
        data[sel["name"]] = opt.get("value", "") if opt else ""
    return data


def _filename(disposition: str) -> str:
    from urllib.parse import unquote

    match = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", disposition, re.I) or re.search(r'filename="?([^";]+)"?', disposition, re.I)
    return unquote(match.group(1).strip()) if match else ""


def _extension(content_type: str) -> str:
    for key, ext in (("pdf", ".pdf"), ("spreadsheet", ".xlsx"), ("excel", ".xls"), ("word", ".docx"), ("zip", ".zip")):
        if key in content_type:
            return ext
    return ""


def _unique(items) -> list:
    return list(dict.fromkeys(i for i in items if i))


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _text(html: str | None) -> str:
    if not html:
        return ""
    return _clean(BeautifulSoup(html, "html.parser").get_text(" "))


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[^\d,.\-]", "", str(value))
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _has_payload(d: dict) -> bool:
    return any(k not in ("__type", "StatusCode", "ResultMessage", "Time") and v for k, v in d.items())


def _parse_day(day: str | None) -> date:
    text = (day or "today").strip().lower()
    today = date.today()
    if text in ("today", "bugün", "bugun"):
        return today
    if text in ("tomorrow", "yarın", "yarin"):
        return date.fromordinal(today.toordinal() + 1)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d.%m"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            return parsed.replace(year=today.year) if fmt == "%d.%m" else parsed
        except ValueError:
            continue
    raise ValueError(f'Unrecognized day {day!r}: use "2026-12-17", "17.12.2026", "today" or "tomorrow".')
