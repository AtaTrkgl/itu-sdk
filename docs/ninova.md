# Ninova (ninova.itu.edu.tr)

Mapped on 2026-12-10 by loading the pages read-only from a logged-in browser.
Login: see [itu-login.md](itu-login.md) (same girisv3 form as Kepler; start at `/Login.aspx?ReturnUrl=/kampus`).

**Ninova has no JSON API.** It's an old ASP.NET WebForms site: every page is server-rendered HTML,
there are no XHR/fetch calls, and actions are form posts (`__doPostBack`, `__VIEWSTATE`).
A client has to GET the pages with the session cookies and parse the HTML (e.g. with BeautifulSoup).
The site also loads Prototype.js, which doesn't matter for Python but breaks some browser-side JS.

## IDs

- **Course (class) path:** `/Sinif/{dersId}.{sinifId}`, e.g. `/Sinif/31387.123526`. Listed on `/Kampus1` with the CRN in the link text (`CRN: 10151`).
- **Item IDs:** numbers after the section, e.g. `/Duyuru/{id}`, `/Odev/{id}`, `/MesajPanosu/{id}`.
- **Files and folders:** `?g{id}` query on the section URL, e.g. `/Sinif/{c}/DersDosyalari?g{id}`.

## Pages

All are GET and return HTML. ✅ = loaded and checked, ❓ = seen as a link only.

### Campus (all courses)

| Path | What | Notes |
|---|---|---|
| `/Kampus1` (also `/kampus`) | Home after login: list of your courses, plus recent announcements and assignments | ✅ Course links `/Sinif/{n}.{n}` with "CRN: …" text; recent `/Sinif/{c}/Duyuru/{id}` and `/Sinif/{c}/Odev/{id}` links. |
| `/Kampus?1/Duyurular` | Announcements from all courses | ✅ ~100 `/Duyuru/` links |
| `/Kampus?1/Odevler` | Assignments from all courses | ✅ |
| `/Kampus?1/AyrildigimSiniflar` | Courses you've left | ❓ |

### Inside a course: `/Sinif/{dersId}.{sinifId}/...`

| Section | Path | Content | Notes |
|---|---|---|---|
| Overview | `/Sinif/{c}` | Course home with the section menu below | ✅ |
| Class info | `/SinifBilgileri` | Course code, semester, instructors | ✅ table with `Ders Kodu`, `Dönem`, … |
| Announcements | `/Duyurular` | List of announcements | ✅ links to `/Duyuru/{id}` |
| Announcement | `/Duyuru/{id}` | Title, body, date and author | ✅ date and author are in `.tarih` elements (e.g. "08 Aralık 2026 11:22", then the author name) |
| Assignments | `/Odevler` | Table of assignments with deadlines ("Teslim Ba…" = submission start/end) | ✅ links to `/Odev/{id}` |
| Assignment | `/Odev/{id}` | Title, description, `Kaynak Dosyalar` (attached files: name / size / date), `İstenen Dosyalar` (required files, allowed extensions) | ✅ attached files are `/Odev/{id}?g{fileId}`. Upload is a separate postback (`lbOdevDosyalar`); **not explored, never trigger it while scraping**. |
| Course files | `/DersDosyalari` | Instructor's files: table `Dosyalar | Boyut | Tarih` | ✅ each row is `?g{id}`. Folders open as an HTML listing, files download directly. The icon (`ikon-pdf.png`, …) shows the type. |
| Class files | `/SinifDosyalari` | Files shared in the class, same layout | ✅ `?g{id}` links |
| Grades | `/Notlar` | Your grades: table `<your name> | Not | Açıklama` | ✅ |
| Attendance | `/Yoklama` | Weekly attendance table: `Hafta` × class days | ✅ |
| Message board | `/MesajPanosu`, `/MesajPanosu/{id}` | Threads and messages | ✅ thread page has a `txtMesaj` textarea for replying (a postback; don't use) |
| Remote teaching | `/UzaktanEgitim` | Zoom links and an info page | ✅ |

### File download

`GET /Sinif/{c}/DersDosyalari?g{id}` (or `SinifDosyalari?g…`, `Odev/{id}?g…`) on a file returns the file itself:
`200`, `Content-Type` of the file (e.g. `application/pdf`), with a `Content-Disposition: attachment` header that holds the file name.

## Actions (POST)

Everything that changes something is an ASP.NET postback: POST the same page URL with `__VIEWSTATE`,
`__EVENTVALIDATION`, `__EVENTTARGET` and the form fields, taken from a fresh GET of that page.

> **❓ Unknown: assignment upload and message board replies**
> - Upload: the `lbOdevDosyalar` postback on `/Odev/{id}` leads to the upload page. Its fields haven't been mapped.
> - Reply: `txtMesaj` on `/MesajPanosu/{id}`. The submit button's name hasn't been mapped.
> - How to find out: do it once in the browser with DevTools → Network → "Preserve log" turned on, and look at the form data of the POST.
>   (Claude's request recording resets on every full page load, so it can't capture Ninova's postbacks.)

## Suggested Ninova tools for the agent

Read-only: list courses (with CRN), recent announcements and assignments across all courses, an announcement's text,
an assignment's details, deadlines and attached files, list and download course files, grades, attendance.
