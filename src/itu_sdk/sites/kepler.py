"""
Client for the Kepler (obs.itu.edu.tr) student API.

Read-only GET endpoints plus the POST endpoints whose request bodies are known
(contact add/delete, course add/drop). See docs/kepler-api.md for the full catalog.

Deliberately left out:
- `DersKayitTaslak/TaslakSil` (a GET that deletes a draft) and `FotografSync` (a GET that may trigger a photo sync).
- POSTs whose bodies haven't been captured yet: `TaslakOlustur`, `TaslakKontrolAPI/v1`, graduation ceremony POSTs.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import requests

from itu_sdk._endpoint import endpoint
from itu_sdk.errors import ITULoginError, KeplerAPIError
from itu_sdk.session import ITUSession
from itu_sdk.sites.base import SiteClient

log = logging.getLogger(__name__)

OBS_BASE_URL = "https://obs.itu.edu.tr"
JWT_PATH = "/ogrenci/auth/jwt"
TOKEN_REFRESH_MARGIN = 120  # refresh the JWT this many seconds before it expires


MAX_CRNS_PER_REQUEST = 12

# resultCode values returned per CRN by POST /api/ders-kayit/v21.
# code -> (meaning, retriable). Taken from https://github.com/AtaTrkgl/itu-ders-secici (src/request_manager.py).
REGISTRATION_RESULT_CODES: dict[str | None, tuple[str, bool]] = {
    "successResult": ("Operation completed successfully.", False),
    "Ekleme İşlemi Başarılı": ("Course added successfully.", False),
    "Silme İşlemi Başarılı": ("Course dropped successfully.", False),
    "errorResult": ("Operation could not be completed.", False),
    None: ("Operation could not be completed.", False),
    "error": ("An error occurred.", False),
    "VAL01": ("Could not be taken because of a problem.", True),
    "VAL02": ("Outside the registration time window.", True),
    "VAL03": ("Already taken this semester.", False),
    "VAL04": ("Not in your course plan.", False),
    "VAL05": ("Exceeds the semester's maximum credit limit.", False),
    "VAL06": ("Quota is full.", True),
    "VAL07": ("Already passed with AA.", False),
    "VAL08": ("Program requirement not met.", False),
    "VAL09": ("Time conflict with another course.", False),
    "VAL10": ("You are not registered to this CRN, nothing was done.", False),
    "VAL11": ("Prerequisites not met.", False),
    "VAL12": ("Not offered this semester.", False),
    "VAL13": ("Temporarily blocked.", True),
    "VAL14": ("System is temporarily not responding.", True),
    "VAL15": ("You can take at most 12 CRNs.", False),
    "VAL16": ("Another operation of yours is in progress.", True),
    "VAL18": ("CRN is blocked.", False),
    "VAL19": ("Associate-degree course, cannot be taken.", False),
    "VAL20": ("Only one course can be dropped per semester.", False),
    "VAL21": ("Request limit exceeded: registration is blocked for 1 hour.", False),
    "VAL22": ("Already passed with CC or better, cannot retake to raise the grade.", False),
    "CRNListEmpty": ("CRN list is empty.", False),
    "CRNNotFound": ("CRN not found.", False),
    "ERRLoad": ("System is temporarily not responding.", True),
    "NULLParam-CheckOgrenciKayitZamaniKontrolu": ("Outside the registration time window.", True),
    "Kontenjan Dolu": ("Quota is full.", True),
}
REGISTRATION_SUCCESS_CODES = {"successResult", "Ekleme İşlemi Başarılı", "Silme İşlemi Başarılı"}


@dataclass
class CRNResult:
    """Outcome for one CRN in a course add/drop request."""
    crn: str
    action: str           # "add" or "drop"
    result_code: str | None
    success: bool
    retriable: bool
    message: str
    raw: dict


class KeplerAPI(SiteClient):
    """
    Thin wrapper over Kepler's `/api/ogrenci/...` endpoints.

    Kepler needs two things: the obs.itu.edu.tr session cookies (from the shared ITUSession)
    and a bearer JWT, which `GET /ogrenci/auth/jwt` hands out in exchange for those cookies.
    The JWT lasts about 5.4 hours; it's refreshed automatically shortly before it expires.

    Every method returns the parsed JSON response as a dict. Kepler also adds
    `statusCode`, `resultCode` and `resultMessage` to each response; those are left in.

    IDs used throughout:
        semester_id  -> `akademikDonemId` from `get_semesters()`
        class_id     -> `sinifId` from `get_registered_classes(semester_id)`
        program_id   -> `ogrenciProgramId` from `get_programs()`
    """

    name = "kepler"
    base_url = OBS_BASE_URL
    login_url = f"{OBS_BASE_URL}/ogrenci/"

    def __init__(self, session: ITUSession, timeout: float = 20) -> None:
        super().__init__(session, timeout)
        self._jwt = ""
        self._claims: dict = {}
        self._jwt_lock = threading.Lock()

    # ------------------------------------------------------------------- token

    def login(self) -> None:
        """Log in (if needed) and fetch the first JWT."""
        self.ensure_logged_in()
        self.jwt()

    def jwt(self) -> str:
        """Return a valid JWT, refreshing it (or logging in again) if needed."""
        with self._jwt_lock:
            if self._jwt and time.time() < self.expires_at - TOKEN_REFRESH_MARGIN:
                return self._jwt
            self.ensure_logged_in()
            if self._refresh_jwt():
                return self._jwt
            log.info("Kepler cookies are no longer valid, logging in again.")
            self.session.mark_logged_out(self)
            self.session.login(self)
            if not self._refresh_jwt():
                raise ITULoginError("Logged in to Kepler, but /ogrenci/auth/jwt did not return a token.")
            return self._jwt

    def invalidate_jwt(self) -> None:
        """Forget the current JWT so the next request fetches a new one (e.g. after a 401)."""
        with self._jwt_lock:
            self._jwt, self._claims = "", {}

    def export_jwt(self) -> str:
        """The current JWT (may be ""), for caching between processes."""
        return self._jwt

    def load_jwt(self, jwt: str) -> bool:
        """Reuse a cached JWT. Ignored if it isn't a JWT or has (almost) expired."""
        claims = _decode_jwt_payload(jwt or "")
        if not claims or time.time() >= float(claims.get("exp", 0)) - TOKEN_REFRESH_MARGIN:
            return False
        with self._jwt_lock:
            self._jwt, self._claims = jwt, claims
        return True

    @property
    def expires_at(self) -> float:
        return float(self._claims.get("exp", 0))

    @property
    def claims(self) -> dict:
        """Decoded JWT payload (unique_name, display_name, role, identity, exp, ...)."""
        return dict(self._claims)

    def _refresh_jwt(self) -> bool:
        """Swap the session cookies for a new JWT. Returns False if the cookies are no longer valid."""
        try:
            response = self.session.http.get(self.url(JWT_PATH), timeout=self.timeout)
        except requests.RequestException as e:
            log.warning("JWT request failed: %s", e)
            return False
        if response.status_code != 200 or self.session_expired(response):
            return False
        jwt = response.text.strip().strip('"')
        claims = _decode_jwt_payload(jwt)
        if not claims:
            return False
        self._jwt, self._claims = jwt, claims
        return True

    # ------------------------------------------------------------------ core

    def get(self, path: str, params: dict | None = None) -> Any:
        """GET any Kepler API path (e.g. "/api/ogrenci/StajBilgi"). Retries once on 401 with a new token."""
        return self._request("GET", path, params=params)

    def post(self, path: str, body: Any) -> Any:
        """POST a JSON body to any Kepler API path. Retries once on 401 with a new token."""
        return self._request("POST", path, json_body=body)

    def _request(self, method: str, path: str, params: dict | None = None, json_body: Any = None) -> Any:
        for attempt in (1, 2):
            response = self._send(
                method, path, params=params, json=json_body,
                headers={"Authorization": f"Bearer {self.jwt()}"},
            )
            # A 401 means the request wasn't processed, so retrying is safe even for POSTs.
            if response.status_code == 401 and attempt == 1:
                log.info("401 from %s, getting a new token and retrying.", path)
                self.invalidate_jwt()
                continue
            break

        try:
            body = response.json()
        except ValueError:
            body = response.text

        if not response.ok:
            raise KeplerAPIError(f"{method} {path} -> HTTP {response.status_code}", response.status_code, body)
        return body

    # ------------------------------------------------------- profile / account

    @endpoint("Profile & account", aliases=('get_user_info', 'get_profile'))
    def get_personal_info(self) -> dict:
        """Name, faculty, department, phone, emails. `GET /api/ogrenci/KisiselBilgiler/`"""
        return self.get("/api/ogrenci/KisiselBilgiler/")

    @endpoint("Profile & account")
    def get_identities(self) -> dict:
        """Student identities/roles (student no, program level, active). `GET /api/ogrenci/OgrenciYetkiListesi`"""
        return self.get("/api/ogrenci/OgrenciYetkiListesi")

    @endpoint("Profile & account")
    def get_programs(self) -> dict:
        """Student programs with `ogrenciProgramId`. `GET /api/ogrenci/OgrenciProgamListesi/`"""
        return self.get("/api/ogrenci/OgrenciProgamListesi/")

    @endpoint("Profile & account")
    def get_photo(self) -> dict:
        """Student photo as base64. `GET /api/ogrenci/OgrenciFotograf`"""
        return self.get("/api/ogrenci/OgrenciFotograf")

    @endpoint("Profile & account")
    def get_contact_info(self) -> dict:
        """Phone numbers, emails, addresses. `GET /api/ogrenci/IletisimBilgileri`"""
        return self.get("/api/ogrenci/IletisimBilgileri")

    @endpoint("Profile & account")
    def get_contact_types(self) -> dict:
        """Available contact types. `GET /api/ogrenci/Iletisim/IletisimTipleri/`"""
        return self.get("/api/ogrenci/Iletisim/IletisimTipleri/")

    @endpoint("Profile & account", write=True)
    def save_contact(self, contact_type_id: int, value: str, primary: bool = False, contact_id: int = 0) -> dict:
        """
        Add a contact entry (contact_id=0) or edit an existing one. `POST /api/ogrenci/Iletisim/IletisimBilgisiDuzenle`

        contact_type_id comes from get_contact_types() (`iletisimTipiList[].id`).
        Adding (contact_id=0) is confirmed. Editing with a real contact_id is a guess: the UI hasn't been captured doing it.
        Success: resultCode "SCCIletisimBilgisiDuzenle".
        """
        body = {"Id": contact_id, "IletisimTipiId": contact_type_id, "Degeri": value, "BirincilMi": primary}
        return self._check_result(self.post("/api/ogrenci/Iletisim/IletisimBilgisiDuzenle", body), "IletisimBilgisiDuzenle")

    @endpoint("Profile & account", write=True)
    def delete_contact(self, contact_id: int) -> dict:
        """
        Delete a contact entry. `POST /api/ogrenci/Iletisim/IletisimBilgisiSil`

        contact_id is the entry's `id` from get_contact_info(). Success: resultCode "SCCIletisimBilgisiSil".
        """
        return self._check_result(self.post("/api/ogrenci/Iletisim/IletisimBilgisiSil", {"id": contact_id}), "IletisimBilgisiSil")

    @endpoint("Profile & account")
    def get_advisors(self) -> dict:
        """Academic advisor(s). `GET /api/ogrenci/DanismanBilgi`"""
        return self.get("/api/ogrenci/DanismanBilgi")

    @endpoint("Profile & account")
    def get_internships(self) -> dict:
        """Internship records and required/completed days. `GET /api/ogrenci/StajBilgi`"""
        return self.get("/api/ogrenci/StajBilgi")

    @endpoint("Profile & account")
    def get_debt_info(self, semester_id: int) -> dict:
        """Tuition/fee debt for a semester. `GET /api/ogrenci/BorcBilgisi/{semester_id}`"""
        return self.get(f"/api/ogrenci/BorcBilgisi/{semester_id}")

    # ------------------------------------------------ academic status / graduation

    @endpoint("Academic status & graduation")
    def get_semesters(self) -> dict:
        """Semesters the student has been enrolled in, with `akademikDonemId`. `GET /api/ogrenci/DonemListesi/`"""
        return self.get("/api/ogrenci/DonemListesi/")

    @endpoint("Academic status & graduation")
    def get_academic_status(self, semester_id: int) -> dict:
        """Class level, credits, GPA for a semester. `GET /api/ogrenci/AkademikDurum/{semester_id}`"""
        return self.get(f"/api/ogrenci/AkademikDurum/{semester_id}")

    @endpoint("Academic status & graduation")
    def get_registration_status(self) -> dict:
        """Enrollment status plus GPA history per semester. `GET /api/ogrenci/KayitDurumu`"""
        return self.get("/api/ogrenci/KayitDurumu")

    @endpoint("Academic status & graduation")
    def get_course_registration_status(self) -> dict:
        """Course registration status per semester. `GET /api/ogrenci/DersKayitDurumu`"""
        return self.get("/api/ogrenci/DersKayitDurumu")

    @endpoint("Academic status & graduation")
    def get_graduation_progress(self, program_id: int) -> dict:
        """'Mezuniyetime ne kaldı': completed/missing courses, credits, GPA. `GET /api/ogrenci/MezuniyetimeNeKaldi/{program_id}`"""
        return self.get(f"/api/ogrenci/MezuniyetimeNeKaldi/{program_id}")

    @endpoint("Academic status & graduation")
    def get_primary_graduation_progress(self) -> dict:
        """Primary program graduation progress (404 for single-program students). `GET /api/ogrenci/BirincilMezuniyetimeNeKaldi`"""
        return self.get("/api/ogrenci/BirincilMezuniyetimeNeKaldi")

    @endpoint("Academic status & graduation")
    def get_secondary_graduation_progress(self) -> dict:
        """Secondary program graduation progress (404 for single-program students). `GET /api/ogrenci/IkincilMezuniyetimeNeKaldi`"""
        return self.get("/api/ogrenci/IkincilMezuniyetimeNeKaldi")

    @endpoint("Academic status & graduation")
    def get_group_course_info(self, group_id: int) -> dict:
        """Courses that count for an elective group (`grupId` from get_graduation_progress). `GET /api/ogrenci/GrupDersBilgi/{group_id}`"""
        return self.get(f"/api/ogrenci/GrupDersBilgi/{group_id}")

    # ------------------------------------------------ courses, grades, attendance

    @endpoint("Courses, grades & attendance")
    def get_registered_classes(self, semester_id: int) -> dict:
        """Classes registered in a semester, with `sinifId` and CRN. `GET /api/ogrenci/sinif/KayitliSinifListesi/{semester_id}`"""
        return self.get(f"/api/ogrenci/sinif/KayitliSinifListesi/{semester_id}")

    @endpoint("Courses, grades & attendance", aliases=('get_grades',))
    def get_letter_grades(self, semester_id: int) -> dict:
        """Final letter grades for a semester. `GET /api/ogrenci/Sinif/SinifHarfNotuListesi/{semester_id}`"""
        return self.get(f"/api/ogrenci/Sinif/SinifHarfNotuListesi/{semester_id}")

    @endpoint("Courses, grades & attendance")
    def get_term_grades(self, class_id: int) -> dict:
        """In-term grades (midterms, homework) with class average and rank. `GET /api/ogrenci/Sinif/SinifDonemIciNotListesi/{class_id}`"""
        return self.get(f"/api/ogrenci/Sinif/SinifDonemIciNotListesi/{class_id}")

    @endpoint("Courses, grades & attendance")
    def get_grade_distribution(self, semester_id: int, crn: str) -> dict:
        """Letter grade distribution of a class. `GET /api/ogrenci/Sinif/SinifNotDagilimi/{semester_id}/{crn}`"""
        return self.get(f"/api/ogrenci/Sinif/SinifNotDagilimi/{semester_id}/{crn}")

    @endpoint("Courses, grades & attendance")
    def get_attendance(self, class_id: int) -> dict:
        """Weekly attendance for a class. `GET /api/ogrenci/Sinif/SinifOgrenciYoklama/{class_id}`"""
        return self.get(f"/api/ogrenci/Sinif/SinifOgrenciYoklama/{class_id}")

    @endpoint("Courses, grades & attendance")
    def get_surveys(self, semester_id: int) -> dict:
        """Course evaluation survey links. `GET /api/ogrenci/sinif/SinifAnketBilgileri/{semester_id}`"""
        return self.get(f"/api/ogrenci/sinif/SinifAnketBilgileri/{semester_id}")

    @endpoint("Course registration & drafts")
    def get_registration_request_history(self) -> dict:
        """History of course add/drop requests and their results. `GET /api/ogrenci/Sinif/DersKayitIstekleri`"""
        return self.get("/api/ogrenci/Sinif/DersKayitIstekleri")

    # --------------------------------------------------------------- calendars

    @endpoint("Calendars", aliases=('get_schedule',))
    def get_weekly_schedule(self, semester_id: int) -> dict:
        """Weekly class schedule with days, hours, buildings, rooms. `GET /api/ogrenci/Takvim/DersTakvimi/{semester_id}`"""
        return self.get(f"/api/ogrenci/Takvim/DersTakvimi/{semester_id}")

    @endpoint("Calendars")
    def get_final_exams(self, semester_id: int) -> dict:
        """Final exam dates and rooms. `GET /api/ogrenci/Takvim/FinalTakvimi?donemId={semester_id}`"""
        return self.get("/api/ogrenci/Takvim/FinalTakvimi", params={"donemId": semester_id})

    @endpoint("Calendars")
    def get_academic_calendar_types(self) -> dict:
        """Academic calendar types, with `takvimTipiId`. `GET /api/ogrenci/Takvim/AkademikTakvimTipiListesi`"""
        return self.get("/api/ogrenci/Takvim/AkademikTakvimTipiListesi")

    @endpoint("Calendars")
    def get_academic_calendar_semesters(self, calendar_type_id: int) -> dict:
        """Semesters available for a calendar type. `GET /api/ogrenci/Takvim/DonemListesi/{calendar_type_id}`"""
        return self.get(f"/api/ogrenci/Takvim/DonemListesi/{calendar_type_id}")

    @endpoint("Calendars")
    def get_academic_calendar(self, semester_id: int) -> dict:
        """Academic calendar entries (empty for recent semesters on ITU's side). `GET /api/ogrenci/Takvim/AkademikTakvimDetay/{semester_id}`"""
        return self.get(f"/api/ogrenci/Takvim/AkademikTakvimDetay/{semester_id}")

    # ------------------------------------------------------ course registration

    @endpoint("Course registration & drafts")
    def get_registration_time(self) -> dict:
        """Whether course registration (add/drop) is open right now. `GET /api/ogrenci/Takvim/KayitZamaniKontrolu`"""
        return self.get("/api/ogrenci/Takvim/KayitZamaniKontrolu")

    @endpoint("Course registration & drafts", write=True)
    def register_courses(self, add: list[str] | None = None, drop: list[str] | None = None) -> list[CRNResult]:
        """
        Add and/or drop courses by CRN in one request. `POST /api/ders-kayit/v21`

        ⚠️ This really registers you for (or drops you from) courses. Check get_registration_time() first.
        Body: {"ECRN": [CRNs to add], "SCRN": [CRNs to drop]}, at most 12 CRNs in total.
        Kepler may answer with an HTML 503 page right when registration opens; that raises KeplerAPIError(status_code=503).
        Hammering this endpoint gets you VAL21, a 1-hour registration ban.
        """
        add = [str(c).strip() for c in (add or []) if str(c).strip()]
        drop = [str(c).strip() for c in (drop or []) if str(c).strip()]
        if not add and not drop:
            raise ValueError("Give at least one CRN to add or drop.")
        if len(add) + len(drop) > MAX_CRNS_PER_REQUEST:
            raise ValueError(f"At most {MAX_CRNS_PER_REQUEST} CRNs per request.")

        response = self.post("/api/ders-kayit/v21", {"ECRN": add, "SCRN": drop})
        if not isinstance(response, dict):
            raise KeplerAPIError("ders-kayit/v21 did not return JSON.", None, response)

        results = []
        for action, key in (("add", "ecrnResultList"), ("drop", "scrnResultList")):
            for item in response.get(key) or []:
                code = item.get("resultCode")
                message, retriable = REGISTRATION_RESULT_CODES.get(code, (f"Unknown result code: {code}", False))
                results.append(CRNResult(
                    crn=str(item.get("crn")), action=action, result_code=code,
                    success=code in REGISTRATION_SUCCESS_CODES, retriable=retriable, message=message, raw=item,
                ))
        return results

    @endpoint("Course registration & drafts")
    def get_draft_time(self) -> dict:
        """Whether registration drafts can be created right now. `GET /api/ogrenci/DersKayitTaslak/KayitZamaniKontrolu`"""
        return self.get("/api/ogrenci/DersKayitTaslak/KayitZamaniKontrolu")

    @endpoint("Course registration & drafts")
    def get_draft(self, semester_id: int) -> dict:
        """Registration draft info. `GET /api/ogrenci/DersKayitTaslak/TaslakBilgisi/{semester_id}`"""
        return self.get(f"/api/ogrenci/DersKayitTaslak/TaslakBilgisi/{semester_id}")

    @endpoint("Course registration & drafts")
    def get_draft_crns(self, semester_id: int) -> dict:
        """CRNs saved in the registration draft. `GET /api/ogrenci/DersKayitTaslak/KayitliTaslakCRNListesi/{semester_id}`"""
        return self.get(f"/api/ogrenci/DersKayitTaslak/KayitliTaslakCRNListesi/{semester_id}")

    @endpoint("Course registration & drafts")
    def get_draft_schedule(self, semester_id: int) -> dict:
        """Weekly schedule of the registration draft. `GET /api/ogrenci/DersKayitTaslak/TaslakTakvimi/{semester_id}`"""
        return self.get(f"/api/ogrenci/DersKayitTaslak/TaslakTakvimi/{semester_id}")

    @endpoint("Course registration & drafts")
    def check_draft(self, semester_id: int) -> dict:
        """Validation results for the registration draft. `GET /api/ogrenci/DersKayitTaslak/TaslakKontrol/{semester_id}`"""
        return self.get(f"/api/ogrenci/DersKayitTaslak/TaslakKontrol/{semester_id}")

    # --------------------------------------------------------------- documents

    @endpoint("Documents")
    def get_transcript_tr(self) -> dict:
        """Turkish transcript preview; `belgeAsByteArray` is a base64 PDF. `GET /api/ogrenci/Belgeler/TranskriptOnizleme`"""
        return self.get("/api/ogrenci/Belgeler/TranskriptOnizleme")

    @endpoint("Documents")
    def get_transcript_en(self) -> dict:
        """English transcript preview (base64 PDF). `GET /api/ogrenci/Belgeler/TranskriptIngilizceOnizleme`"""
        return self.get("/api/ogrenci/Belgeler/TranskriptIngilizceOnizleme")

    @endpoint("Documents")
    def get_micro_credential_preview(self) -> dict:
        """Micro-credential document preview (base64 PDF; null without micro-credentials). `GET /api/ogrenci/Belgeler/MikroKrediOnizleme`"""
        return self.get("/api/ogrenci/Belgeler/MikroKrediOnizleme")

    # ----------------------------------------------------------- announcements

    @endpoint("Announcements")
    def get_announcements(self, lang: str = "tr-tr", kind: str = "duyuru") -> dict:
        """Announcement list. The UI uses lang="tr-tr", kind="duyuru". `GET /api/ogrenci/Duyuru/Liste/{lang}/{kind}`"""
        return self.get(f"/api/ogrenci/Duyuru/Liste/{lang}/{kind}")

    @endpoint("Announcements")
    def get_announcement(self, announcement_id: int) -> dict:
        """A single announcement. `GET /api/ogrenci/Duyuru/Detay/{announcement_id}`"""
        return self.get(f"/api/ogrenci/Duyuru/Detay/{announcement_id}")

    # ------------------------------------------------------- graduation ceremony

    @endpoint("Graduation ceremony")
    def get_ceremony_application_period(self) -> dict:
        """Graduation ceremony application period. `GET /api/ogrenci/MezuniyetToreni/BasvuruDonemi`"""
        return self.get("/api/ogrenci/MezuniyetToreni/BasvuruDonemi")

    @endpoint("Graduation ceremony")
    def get_ceremony_attendance(self) -> dict:
        """Whether the student registered for the ceremony. `GET /api/ogrenci/MezuniyetToreni/KatilimDurumu`"""
        return self.get("/api/ogrenci/MezuniyetToreni/KatilimDurumu")

    @endpoint("Graduation ceremony")
    def get_ceremony_guests(self) -> dict:
        """Registered ceremony guests. `GET /api/ogrenci/MezuniyetToreni/MisafirListesi`"""
        return self.get("/api/ogrenci/MezuniyetToreni/MisafirListesi")

    @endpoint("Graduation ceremony")
    def get_ceremony_venues(self) -> dict:
        """Ceremony venues. `GET /api/ogrenci/MezuniyetToreni/MekanListesi`"""
        return self.get("/api/ogrenci/MezuniyetToreni/MekanListesi")

    @endpoint("Graduation ceremony")
    def get_ceremony_guest_ticket(self, guest_id: int) -> dict:
        """A guest's ceremony ticket; parameter meaning unconfirmed. `GET /api/ogrenci/MezuniyetToreni/MisafirBilet/{guest_id}`"""
        return self.get(f"/api/ogrenci/MezuniyetToreni/MisafirBilet/{guest_id}")

    # ----------------------------------------------------------------- UI/meta

    # Left out on purpose: only greys out Kepler's sidebar. Features have their own, more precise checks
    # (get_registration_time, get_draft_time, get_ceremony_application_period). Documented in docs/kepler-api.md.
    # def get_closed_menus(self) -> dict:
    #     """Sidebar menus that are currently disabled. `GET /api/ogrenci/KapaliMenuListesi`"""
    #     return self.get("/api/ogrenci/KapaliMenuListesi")

    @endpoint("UI / meta")
    def get_process_permissions(self) -> dict:
        """Links/permissions for other process-management apps. `GET /api/ogrenci/SurecYonetimiYetkiKontrol`"""
        return self.get("/api/ogrenci/SurecYonetimiYetkiKontrol")

    # ----------------------------------------------------------------- helpers

    def current_semester_id(self) -> int:
        """The newest `akademikDonemId` the student is enrolled in."""
        semesters = self.get_semesters().get("ogrenciDonemListesi") or []
        if not semesters:
            raise KeplerAPIError("No semesters returned by DonemListesi.")
        return max(s["akademikDonemId"] for s in semesters)

    @staticmethod
    def _check_result(response: Any, operation: str) -> dict:
        """Kepler answers HTTP 200 with statusCode 0 and resultCode "SCC<operation>" on success."""
        if not isinstance(response, dict) or response.get("statusCode") not in (0, None) or \
                not str(response.get("resultCode", "")).startswith("SCC"):
            message = response.get("resultMessage") if isinstance(response, dict) else None
            raise KeplerAPIError(f"{operation} failed: {message or response}", None, response)
        return response

    @staticmethod
    def decode_pdf(response: dict) -> bytes:
        """Turn a document response (`belgeAsByteArray`) into PDF bytes."""
        return base64.b64decode(response["belgeAsByteArray"])


def _decode_jwt_payload(jwt: str) -> dict:
    """Decode a JWT's payload without verifying it. Returns {} if it isn't a JWT."""
    parts = jwt.split(".")
    if len(parts) != 3:
        return {}
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, json.JSONDecodeError):
        return {}
