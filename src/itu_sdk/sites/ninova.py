"""
Client for Ninova (ninova.itu.edu.tr), ITU's course site.

Ninova has no JSON API: every page is server-rendered ASP.NET HTML. This client GETs the pages with
the shared ITUSession cookies and parses them into plain dicts. Read-only: nothing here posts,
uploads or replies. See docs/ninova.md for the page map.

Courses are identified by their path, `/Sinif/{dersId}.{sinifId}`, which `get_courses()` returns.
Every method that takes `course` accepts that path, the dict from `get_courses()`,
a course code ("BLG 101E") or a CRN; codes and CRNs are looked up in `get_courses()`.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from email.message import Message
from typing import Any
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

from itu_sdk._endpoint import endpoint
from itu_sdk.errors import NinovaAPIError
from itu_sdk.session import ITUSession
from itu_sdk.sites.base import SiteClient

log = logging.getLogger(__name__)

NINOVA_BASE_URL = "https://ninova.itu.edu.tr"
CPH = "ctl00_ContentPlaceHolder1_"   # ASP.NET prefix on element ids in the page body

TR_MONTHS = {
    "ocak": 1, "şubat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "haziran": 6,
    "temmuz": 7, "ağustos": 8, "eylül": 9, "ekim": 10, "kasım": 11, "aralık": 12,
}
_DATE_RE = re.compile(r"(\d{1,2})\s+([A-Za-zÇĞİÖŞÜçğıöşü]+)\s+(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")
_COURSE_PATH_RE = re.compile(r"/Sinif/\d+\.\d+")


class NinovaAPI(SiteClient):
    """Read-only Ninova client: courses, announcements, assignments, files, grades, attendance."""

    name = "ninova"
    base_url = NINOVA_BASE_URL
    login_url = f"{NINOVA_BASE_URL}/Login.aspx?ReturnUrl=/kampus"

    def __init__(self, session: ITUSession, timeout: float = 20) -> None:
        super().__init__(session, timeout)

    # -------------------------------------------------------------- login hooks

    def login_done(self, url: str) -> bool:
        return super().login_done(url) and "/Login.aspx" not in url

    def session_expired(self, response: requests.Response) -> bool:
        # An expired Ninova session bounces to its own /Login.aspx, which then forwards to girisv3.
        return super().session_expired(response) or (
            response.url.startswith(self.base_url) and "/Login.aspx" in response.url
        )

    def login(self) -> None:
        self.ensure_logged_in()

    # ------------------------------------------------------------------ core

    def course_path(self, course: Any) -> str:
        """
        `/Sinif/{dersId}.{sinifId}` for a course given as that path, a get_courses() dict,
        a course code ("BLG 101E", spacing/case ignored) or a CRN.
        """
        path = course.get("path") if isinstance(course, dict) else str(course)
        if _course_match(path):
            return _course_path(path)
        wanted = "".join(str(course).split()).upper()
        matches = [c for c in self.get_courses()
                   if c.get("crn") == wanted or "".join((c.get("code") or "").split()).upper() == wanted]
        if not matches:
            raise ValueError(f"No Ninova course matches {course!r}. Use a course code, CRN or /Sinif/... path from get_courses().")
        if len({m["path"] for m in matches}) > 1:
            options = ", ".join(f"{m['name']} ({m['path']})" for m in matches)
            raise ValueError(f"{course!r} matches several classes: {options}. Pass the CRN or path instead.")
        return matches[0]["path"]

    def page(self, path: str) -> BeautifulSoup:
        """GET any Ninova page and parse it."""
        response = self._send("GET", path)
        if not response.ok:
            raise NinovaAPIError(f"GET {path} -> HTTP {response.status_code}", response.status_code)
        return BeautifulSoup(response.text, "html.parser")

    # ---------------------------------------------------------------- campus

    @endpoint("Campus", path="/Kampus1")
    def get_courses(self) -> list[dict]:
        """
        Your courses from the left menu of `/Kampus1`.

        Returns [{code, name, path}]: code like "YZV 406E", name is the class label (usually "CRN: 12329"),
        path is `/Sinif/{dersId}.{sinifId}`. A course with several classes appears once per class.
        """
        soup = self.page("/Kampus1")
        courses = []
        for li in soup.select("div.menuErisimAgaci > ul > li"):
            code_el = li.find("strong")
            code = _text(code_el)
            for a in li.select("ul a[href^='/Sinif/']"):
                courses.append({"code": code, "name": _text(a), "path": a["href"], "crn": _crn(_text(a))})
        return courses

    @endpoint("Campus", path="/Kampus?1/Duyurular")
    def get_all_announcements(self) -> list[dict]:
        """Announcements from every course, newest first. `GET /Kampus?1/Duyurular`"""
        soup = self.page("/Kampus?1/Duyurular")
        return [self._announcement_summary(box) for box in soup.select("div.duyuruGoruntule")]

    @endpoint("Campus", path="/Kampus?1/Odevler")
    def get_all_assignments(self) -> list[dict]:
        """Assignments from every course (with course code and class). `GET /Kampus?1/Odevler`"""
        return self._assignment_list(self.page("/Kampus?1/Odevler"))

    # ---------------------------------------------------------------- course

    @endpoint("Course", path="/Sinif/{course}/SinifBilgileri")
    def get_class_info(self, course: Any) -> dict:
        """
        Course and class details from `/SinifBilgileri`, grouped by the page's headings:
        {"Genel Bilgiler": {"Ders Kodu": ..., ...}, "Sınıf Bilgileri": {"Dönem": ..., "Sınıf Eğitmenleri": ...}, ...}
        Two-column rows become key/value pairs; wider rows are kept as lists under "_rows".
        """
        soup = self.page(f"{self.course_path(course)}/SinifBilgileri")
        info: dict[str, dict] = {}
        section = "Genel"
        for el in _content(soup).find_all(["h2", "table"]):
            if el.name == "h2":
                section = _text(el)
                continue
            if el.find_parent("table"):
                continue
            block = info.setdefault(section, {})
            for tr in el.find_all("tr", recursive=False) or el.select("tbody > tr"):
                cells = [_text(td) for td in tr.find_all(["td", "th"], recursive=False)]
                if len(cells) == 2 and cells[0]:
                    block[cells[0]] = cells[1]
                elif any(cells):
                    block.setdefault("_rows", []).append(cells)
        return info

    @endpoint("Course", path="/Sinif/{course}/Duyurular")
    def get_announcements(self, course: Any) -> list[dict]:
        """A course's announcements, newest first: [{title, path, date, author, preview}]."""
        soup = self.page(f"{self.course_path(course)}/Duyurular")
        return [self._announcement_summary(box) for box in soup.select("div.duyuruGoruntule")]

    @endpoint("Course", path="/Sinif/{course}/Duyuru/{id}")
    def get_announcement(self, path: str) -> dict:
        """One announcement: {title, date, end_date, author, body}. `path` is `/Sinif/{c}/Duyuru/{id}`."""
        soup = self.page(path)
        body = _content(soup).select_one("div.duyuruGoruntule div.icerik")
        date = _text(soup.find(id=f"{CPH}lblBaslangic"))
        return {
            "title": _text(soup.select_one("#ctl00_pnlHeader h1")),
            "date": date,
            "date_iso": parse_tr_date(date),
            "end_date": _text(soup.find(id=f"{CPH}lblBitis")) or None,
            "author": _text(soup.find(id=f"{CPH}lbKullanici")),
            "body": _multiline_text(body),
            "path": path,
        }

    @endpoint("Course", path="/Sinif/{course}/Odevler")
    def get_assignments(self, course: Any) -> list[dict]:
        """A course's assignments: [{title, path, start, end, required_files, uploaded_files}]."""
        return self._assignment_list(self.page(f"{self.course_path(course)}/Odevler"))

    @endpoint("Course", path="/Sinif/{course}/Odev/{id}")
    def get_assignment(self, path: str) -> dict:
        """
        One assignment (`/Sinif/{c}/Odev/{id}`): title, start, end, description,
        attached files (`files`: [{name, size, date, url}]) and required uploads (`required`: [{description, extensions}]).
        """
        soup = self.page(path)
        content = _content(soup)
        fields = {}
        for title in content.select("span.title_field"):
            data = title.find_next_sibling("span", class_="data_field")
            fields[_text(title)] = data
        start = _text(fields.get("Teslim Başlangıcı"))
        end = _text(fields.get("Teslim Bitişi"))

        files, required = [], []
        for table in content.select("table.data"):
            headers = [_text(th) for th in table.find_all("th")]
            if "Dosyalar" in headers:
                files = self._file_rows(table)
            elif "Uzantılar" in headers:
                for tr in table.find_all("tr"):
                    cells = [_text(td) for td in tr.find_all("td")]
                    if len(cells) >= 2 and any(cells):
                        required.append({"description": cells[0], "extensions": cells[1]})

        return {
            "title": _text(soup.select_one("#ctl00_pnlHeader h1")),
            "start": start, "start_iso": parse_tr_date(start),
            "end": end, "end_iso": parse_tr_date(end),
            "description": _multiline_text(fields.get("Ödev Açıklaması")),
            "files": files,
            "required": required,
            "path": path,
        }

    @endpoint("Files", path="/Sinif/{course}/DersDosyalari")
    def get_files(self, course: Any, folder: str | None = None, class_files: bool = False) -> list[dict]:
        """
        Files in a course's file area: [{name, size, date, url, is_folder}].

        class_files=False lists the instructor's files (`/DersDosyalari`), True the class files (`/SinifDosyalari`).
        Pass a folder's `url` as `folder` to list inside it. Download files with `download_file(url)`.
        """
        section = "SinifDosyalari" if class_files else "DersDosyalari"
        soup = self.page(folder or f"{self.course_path(course)}/{section}")
        table = next((t for t in _content(soup).select("table.data") if "Dosyalar" in [_text(th) for th in t.find_all("th")]), None)
        return self._file_rows(table) if table else []

    @endpoint("Files", path="/Sinif/{course}/...?g{id}")
    def download_file(self, url: str) -> tuple[str, bytes]:
        """
        Download a file link (`...?g{id}`) from get_files(). Returns (file name, bytes).

        Folders (`is_folder: true` in get_files) can't be downloaded: list what's inside with
        get_files(course, folder=url) and download the files from there.
        """
        response = self._send("GET", url)
        if not response.ok:
            raise NinovaAPIError(f"GET {url} -> HTTP {response.status_code}", response.status_code)
        disposition = response.headers.get("Content-Disposition", "")
        if not disposition and "text/html" in response.headers.get("Content-Type", ""):
            raise NinovaAPIError(
                f"{url} is a folder (or a page), not a file. "
                f"List what's inside with get_files(course, folder={url!r}) and download the files from there."
            )
        return _filename(disposition) or url.rsplit("?", 1)[-1], response.content

    @endpoint("Course", path="/Sinif/{course}/Notlar")
    def get_grades(self, course: Any) -> list[dict]:
        """Your grades in a course: [{name, grade, description}]. The weighted average row is included as-is."""
        soup = self.page(f"{self.course_path(course)}/Notlar")
        table = _content(soup).select_one("table.data")
        rows = []
        for tr in table.find_all("tr") if table else []:
            cells = [_text(td) for td in tr.find_all("td")]
            if len(cells) >= 2:
                rows.append({"name": cells[0], "grade": cells[1], "description": cells[2] if len(cells) > 2 else ""})
        return rows

    @endpoint("Course", path="/Sinif/{course}/Yoklama")
    def get_attendance(self, course: Any) -> list[dict]:
        """
        Weekly attendance: [{week, days: {day name: [marks]}}].

        Each class day has one mark per lecture hour, as Ninova shows them ("0" or "1").
        Which value means present isn't confirmed yet; most cells are "0" across all courses,
        so "1" probably means absent.
        """
        soup = self.page(f"{self.course_path(course)}/Yoklama")
        tables = _content(soup).select("table.data")
        table = next((t for t in tables if "Hafta" in [_text(th) for th in t.find_all("th")]), None)
        if not table:
            return []
        rows = table.find_all("tr")
        days = [_text(th) for th in rows[0].find_all("th")][1:]
        weeks = []
        for tr in rows[1:]:
            cells = tr.find_all("td", recursive=False)
            if not cells:
                continue
            marks = [[_text(s) for s in td.find_all("span")] for td in cells[1:]]
            weeks.append({"week": _text(cells[0]), "days": dict(zip(days, marks))})
        return weeks

    # --------------------------------------------------------------- parsing

    def _announcement_summary(self, box: Tag) -> dict:
        link = box.select_one("h2 a")
        dates = [_text(s) for s in box.select("span.tarih")]
        date = next((d for d in dates if _DATE_RE.search(d)), "")
        author_el = box.select("div.tarih span.tarih")
        author = _text(author_el[-1]) if author_el else ""
        # Campus-wide list: the body block also names the course ("YZV 302E - ...") and links the class.
        course_el = box.select_one("div.icerik strong")
        class_link = box.select_one("div.icerik a[href^='/Sinif/']")
        body = box.select_one("div.icerik")
        preview = _text(body)
        for part in (_text(course_el), _text(class_link), date):
            preview = preview.replace(part, "", 1) if part else preview
        return {
            "title": _text(link),
            "path": link["href"] if link else None,
            "date": date,
            "date_iso": parse_tr_date(date),
            "author": author if author != date else "",
            "course": _text(course_el) or None,
            "course_path": _course_match(class_link["href"]) if class_link else _course_match(link["href"] if link else ""),
            "preview": preview.strip(" /"),
        }

    def _assignment_list(self, soup: BeautifulSoup) -> list[dict]:
        table = soup.find(id=f"{CPH}gvOdevListesi")
        items = []
        for td in table.select("tr > td") if table else []:
            link = td.select_one("h2 a")
            if not link:
                continue
            labels = {_text(s).rstrip(" :"): _next_text(s) for s in td.find_all("strong") if "uyari" not in (s.get("class") or [])}
            counts = [_text(s) for s in td.select("strong.uyari")]
            start, end = labels.get("Teslim Başlangıcı", ""), labels.get("Teslim Bitişi", "")
            course_link = next((s.find_next_sibling("a") for s in td.find_all("strong") if _text(s).startswith("Ders")), None)
            items.append({
                "title": _text(link),
                "path": link["href"],
                "course": _text(course_link) or None,
                "course_path": _course_match(link["href"]),
                "start": start, "start_iso": parse_tr_date(start),
                "end": end, "end_iso": parse_tr_date(end),
                "required_files": int(counts[0]) if len(counts) > 0 and counts[0].isdigit() else None,
                "uploaded_files": int(counts[1]) if len(counts) > 1 and counts[1].isdigit() else None,
            })
        return items

    @staticmethod
    def _file_rows(table: Tag) -> list[dict]:
        files = []
        for tr in table.find_all("tr"):
            link = tr.select_one("a[href*='?g']")
            if not link:
                continue
            cells = tr.find_all("td")
            icon = tr.find("img")
            icon_name = (icon.get("src", "") if icon else "").rsplit("/", 1)[-1].lower()
            files.append({
                "name": _text(link),
                "size": _text(cells[1]) if len(cells) > 1 else "",
                "date": _text(cells[2]) if len(cells) > 2 else "",
                "url": link["href"],
                # Folder icon name is a guess: only file icons (ikon-pdf.png, ...) have been seen so far.
                "is_folder": any(k in icon_name for k in ("klasor", "folder", "dizin")),
            })
        return files


# ------------------------------------------------------------------- helpers

def parse_tr_date(text: str) -> str | None:
    """'22 Ekim 2026 11:00' -> '2026-10-22T11:00'. Returns None if there's no Turkish date in the text."""
    match = _DATE_RE.search(text or "")
    if not match:
        return None
    day, month_name, year, hour, minute = match.groups()
    month = TR_MONTHS.get(month_name.lower().replace("i̇", "i"))
    if not month:
        return None
    dt = datetime(int(year), month, int(day), int(hour or 0), int(minute or 0))
    return dt.strftime("%Y-%m-%dT%H:%M") if hour else dt.strftime("%Y-%m-%d")


def _course_path(course: Any) -> str:
    path = course.get("path") if isinstance(course, dict) else str(course)
    match = _COURSE_PATH_RE.search(path or "")
    if not match:
        raise ValueError(f"Not a Ninova course path: {path!r} (expected /Sinif/{{dersId}}.{{sinifId}})")
    return match.group(0)


def _course_match(href: str) -> str | None:
    match = _COURSE_PATH_RE.search(href or "")
    return match.group(0) if match else None


def _crn(label: str) -> str | None:
    match = re.search(r"CRN:\s*(\d+)", label)
    return match.group(1) if match else None


def _content(soup: BeautifulSoup) -> Tag:
    """The main content column (skips the menus around it)."""
    return soup.select_one("div.orta > div.ic") or soup.select_one("div.orta") or soup


def _text(el: Tag | NavigableString | None) -> str:
    return " ".join(el.get_text(" ").split()) if el else ""


def _multiline_text(el: Tag | None) -> str:
    """Text with paragraph breaks kept, for announcement and assignment bodies."""
    if not el:
        return ""
    for br in el.find_all("br"):
        br.replace_with("\n")
    lines = [" ".join(p.get_text(" ").split()) for p in el.find_all(["p", "li", "div"], recursive=True) if not p.find(["p", "li", "div"])]
    text = "\n".join(line for line in lines if line)
    return text or "\n".join(" ".join(line.split()) for line in el.get_text().splitlines() if line.strip())


def _next_text(label: Tag) -> str:
    """The text right after a <strong>label</strong>, up to the next tag."""
    node = label.next_sibling
    while node is not None and isinstance(node, NavigableString) and not node.strip():
        node = node.next_sibling
    return " ".join(str(node).split()) if isinstance(node, NavigableString) else ""


def _filename(disposition: str) -> str | None:
    if not disposition:
        return None
    msg = Message()
    msg["content-disposition"] = disposition
    name = msg.get_filename()
    return unquote(name) if name else None
