"""
Client for ITU Helper's public data (https://github.com/itu-helper/sdk).

ITU Helper periodically scrapes ITU's public pages and publishes the results as pipe-separated files
in https://github.com/itu-helper/data. No login is needed. Files are downloaded on first use and
kept in memory. Field order follows ITU Helper's own JS SDK (js/src/itu_helper.js, course.js, lesson.js).

    helper = ItuHelper()
    helper.course_title("YZV 406E")    # "Robotics"
    helper.course_label("YZV 406E")    # "YZV 406E | Robotics"
    helper.lesson("12329").instructor  # lesson = one section (CRN) of a course
    helper.search_courses("robot")     # search by code or title
    helper.search_lessons(course="YZV", day="Tuesday", available_only=True)
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from dataclasses import dataclass, field

import requests

from itu_sdk._endpoint import endpoint

log = logging.getLogger(__name__)

DATA_URL = "https://raw.githubusercontent.com/itu-helper/data/main"


@dataclass
class HelperCourse:
    """A course from courses.psv (one per course code)."""
    code: str               # "YZV 406E"
    title: str              # "Robotics"
    language: str           # "English" / "Türkçe"
    credits: float | None
    ects: float | None
    requirements: str       # prerequisite text as ITU writes it, e.g. "(MAT 102 MIN DD veya ...)"
    class_restrictions: str # "Yok" when there are none
    description: str


@dataclass
class HelperLesson:
    """A lesson (one CRN / section) from lessons.psv, for the current term."""
    crn: str
    course_code: str
    teaching_method: str    # "Physical (Face to face)", "Virtual (Online)", ...
    instructor: str
    buildings: list[str]    # building codes, see building()
    day: str                # e.g. "Tuesday"; several sessions are space-separated
    time: str               # e.g. "09:30/12:29"; several sessions are space-separated
    room: str
    capacity: int | None
    enrolled: int | None
    majors: list[str] = field(default_factory=list)  # programme codes allowed to take it, e.g. "YZVE_LS"

    @property
    def sessions(self) -> list[dict]:
        """
        One dict per weekly session: {day, start, end, room, building}.
        ITU Helper stores several sessions as parallel space-separated lists in day/time/room/buildings.
        Times are "HH:MM"; day is "-" (and times empty) for lessons with no fixed slot.
        """
        days, times, rooms = self.day.split(), self.time.split(), self.room.split()
        out = []
        for i, day in enumerate(days):
            start, _, end = (times[i] if i < len(times) else "").partition("/")
            out.append({
                "day": day,
                "start": start if ":" in start else "",
                "end": end if ":" in end else "",
                "room": rooms[i] if i < len(rooms) else "",
                "building": self.buildings[i] if i < len(self.buildings) else "",
            })
        return out

    @property
    def seats_left(self) -> int | None:
        if self.capacity is None or self.enrolled is None:
            return None
        return self.capacity - self.enrolled


@dataclass
class Building:
    code: str
    name: str
    campus: str


@dataclass
class Programme:
    code: str
    name: str
    faculty: str
    level: str              # "LS" (bachelor), "OL" (associate), ...


@dataclass
class CoursePlan:
    """One version of a programme's course plan from course_plans.txt."""
    faculty: str            # "Bilgisayar ve Bilişim Fakültesi"
    programme: str          # "Yapay Zeka ve Veri Mühendisliği (İngilizce) Lisans"
    version: str            # "2021-2022 / Güz Dönemi Sonrası"
    semesters: list[list[dict]]  # per semester: {"code"} or {"group", "options": [codes]}


class ItuHelper:
    def __init__(self, base_url: str = DATA_URL, timeout: float = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._lock = threading.Lock()
        self._courses: dict[str, HelperCourse] | None = None
        self._lessons: dict[str, HelperLesson] | None = None
        self._buildings: dict[str, Building] | None = None
        self._programmes: dict[str, Programme] | None = None
        self._plans: list[CoursePlan] | None = None
        self.available: bool | None = None  # None = not tried yet, False = last download failed

    def connect(self) -> bool:
        """
        Download the course and lesson lists now. Returns False (and logs a warning) instead of raising
        if ITU Helper can't be reached; course_label() then falls back to plain codes without retrying.
        """
        try:
            courses, lessons = len(self.courses()), len(self.lessons())
        except Exception as e:
            self.available = False
            log.warning("Could not connect to ITU Helper, course names won't be shown: %s", e)
            return False
        self.available = True
        log.info("Connected to ITU Helper (%d courses, %d lessons).", courses, lessons)
        return True

    # ------------------------------------------------------------------ lookups

    @endpoint("Lookup", path="courses.psv")
    def course(self, code: str) -> HelperCourse | None:
        """Course by code, e.g. "YZV 406E" (spacing and case don't matter)."""
        return self.courses().get(_norm_code(code))

    def course_title(self, code: str, default: str = "") -> str:
        course = self.course(code)
        return course.title if course else default

    def course_label(self, code: str) -> str:
        """'YZV 406E' -> 'YZV 406E | Robotics'. Just the code if ITU Helper doesn't know it or can't be reached."""
        title = ""
        if self.available is not False:  # don't keep retrying (and waiting on timeouts) once it failed
            try:
                title = self.course_title(code)
            except Exception as e:
                self.available = False
                log.warning("Could not load course names from ITU Helper: %s", e)
        code = _norm_code(code)
        return f"{code} | {title}" if title else code

    @endpoint("Lookup", path="lessons.psv")
    def lesson(self, crn: str | int) -> HelperLesson | None:
        """One lesson (section) of this term by CRN: instructor, days/times, room, capacity, enrolled."""
        return self.lessons().get(str(crn).strip())

    @endpoint("Lookup", path="lessons.psv")
    def lessons_of(self, code: str) -> list[HelperLesson]:
        """Every section (CRN) of a course this term."""
        code = _norm_code(code)
        return [l for l in self.lessons().values() if _norm_code(l.course_code) == code]

    @endpoint("Lookup", path="building_codes.psv")
    def building(self, query: str) -> Building | None:
        """
        A building by code or name: "BBB", "Bilgisayar", "bilgisayar ve bilisim" all find the same building.
        An exact code wins; otherwise the best name match (see search_buildings for every match).
        """
        exact = self.buildings().get(query.strip().upper())
        if exact:
            return exact
        found = self.search_buildings(query)
        return found[0] if found else None

    @endpoint("Lookup", path="programme_codes.psv")
    def programme(self, query: str) -> Programme | None:
        """
        A programme by code or name: "YZVE", "YZVE_LS", "Yapay Zeka" find the same programme.
        An exact code wins; otherwise the best name match (see search_programmes for every match).
        """
        code = query.strip().upper()
        exact = self.programmes().get(code) or self.programmes().get(code.rsplit("_", 1)[0])
        if exact:
            return exact
        found = self.search_programmes(query)
        return found[0] if found else None

    # ------------------------------------------------------------------- search

    @endpoint("Search", path="courses.psv")
    def search_courses(
        self,
        query: str = "",
        language: str | None = None,
        min_credits: float | None = None,
        max_credits: float | None = None,
        offered_only: bool = False,
        limit: int | None = 25,
    ) -> list[HelperCourse]:
        """
        Search courses by code or title, best matches first.

        query:        "YZV" (all YZV courses), "YZV 4" (code prefix), "robot", "deep learn". Case and
                      Turkish characters don't matter ("ataturk" finds "Atatürk").
        language:     "English", "Türkçe", ... (also matches "turkce", "en" = English, "tr" = Türkçe)
        offered_only: only courses that have at least one lesson (CRN) this term
        """
        q = _fold(query)
        lang = _language(language)
        offered = {_norm_code(l.course_code) for l in self.lessons().values()} if offered_only else None
        scored = []
        for key, c in self.courses().items():
            if lang and _fold(c.language) != lang:
                continue
            if min_credits is not None and (c.credits is None or c.credits < min_credits):
                continue
            if max_credits is not None and (c.credits is None or c.credits > max_credits):
                continue
            if offered is not None and key not in offered:
                continue
            score = _match_score(q, _fold(c.code), _fold(c.title))
            if score:
                scored.append((score, c.code, c))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [c for _, _, c in scored[:limit]]

    @endpoint("Search", path="lessons.psv")
    def search_lessons(
        self,
        query: str = "",
        course: str | None = None,
        instructor: str | None = None,
        day: str | None = None,
        start_after: str | None = None,
        end_before: str | None = None,
        building: str | None = None,
        major: str | None = None,
        method: str | None = None,
        available_only: bool = False,
        limit: int | None = 50,
    ) -> list[HelperLesson]:
        """
        Search this term's lessons (CRNs). Every filter is optional and they combine with AND.

        query:        free text over CRN, course code, course title and instructor
        course:       course code or prefix: "YZV 406E", "YZV 4", "YZV"
        instructor:   part of the instructor's name
        day:          "Tuesday" / "Salı" / "tue"; matches if any session is on that day
        start_after:  "09:00": every session starts at or after this time
        end_before:   "17:00": every session ends at or before this time
        building:     building code, e.g. "BBB" (see search_buildings)
        major:        programme code that may take it, e.g. "YZVE" or "YZVE_LS"
        method:       "physical", "online", ... (part of the teaching method)
        available_only: only lessons with free seats (enrolled < capacity)
        """
        q = _fold(query)
        course_q = _fold(_norm_code(course)) if course else ""
        instructor_q = _fold(instructor or "")
        day_q = _day(day)
        building_q = (building or "").strip().upper()
        major_q = (major or "").strip().upper()
        method_q = _fold(method or "")
        courses = self.courses()

        found = []
        for l in self.lessons().values():
            code = _fold(l.course_code)
            if course_q and not code.startswith(course_q):
                continue
            if instructor_q and instructor_q not in _fold(l.instructor):
                continue
            if method_q and method_q not in _fold(l.teaching_method):
                continue
            if major_q and not any(m == major_q or m.split("_")[0] == major_q for m in l.majors):
                continue
            if available_only and not (l.seats_left or 0) > 0:
                continue
            sessions = l.sessions
            if day_q and not any(s["day"].lower() == day_q for s in sessions):
                continue
            if building_q and building_q not in l.buildings:
                continue
            if start_after and not (sessions and all(s["start"] and s["start"] >= start_after for s in sessions)):
                continue
            if end_before and not (sessions and all(s["end"] and s["end"] <= end_before for s in sessions)):
                continue
            if q:
                title = courses.get(_norm_code(l.course_code))
                score = _match_score(q, code, _fold(title.title) if title else "", _fold(l.instructor))
                if not score and q != l.crn:
                    continue
            found.append(l)
        found.sort(key=lambda l: (_norm_code(l.course_code), l.crn))
        return found[:limit]

    @endpoint("Search", path="building_codes.psv")
    def search_buildings(self, query: str = "") -> list[Building]:
        """Buildings by code, name or campus, best matches first: "BBB", "bilgisayar", "maçka"."""
        q = _fold(query)
        scored = []
        for b in self.buildings().values():
            score = _match_score(q, _fold(b.code), _fold(b.name), _fold(b.campus))
            if score:
                scored.append((score, b.code, b))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [b for _, _, b in scored]

    @endpoint("Search", path="programme_codes.psv")
    def search_programmes(self, query: str = "", level: str | None = None) -> list[Programme]:
        """
        Programmes by code, name or faculty, best matches first: "YZVE", "yapay zeka", "bilgisayar".
        level: "LS" (bachelor), "OL" (associate), ...
        """
        q = _fold(query.rsplit("_", 1)[0] if "_" in query else query)
        scored = []
        for p in self.programmes().values():
            if level and p.level.upper() != level.strip().upper():
                continue
            score = _match_score(q, _fold(p.code), _fold(p.name), _fold(p.faculty))
            if score:
                scored.append((score, p.code, p))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [p for _, _, p in scored]

    # ------------------------------------------------------------ prerequisites

    @endpoint("Prerequisites", path="courses.psv")
    def prerequisites(self, code: str) -> dict:
        """
        A course's prerequisites, parsed from ITU's text.

        `all_of` is a list of groups; you need one course from **every** group (AND of ORs), each with its
        minimum grade. Example for "(MAT 103 MIN DD veya MAT 103E MIN DD) ve FIZ 101 MIN DD":
        all_of = [[MAT 103 ≥DD, MAT 103E ≥DD], [FIZ 101 ≥DD]]. `text` is ITU's original wording, `note` is set when
        ITU states a condition that isn't a course list (e.g. a programme or credit requirement).
        """
        course = self.course(code)
        if course is None:
            raise ValueError(f"Unknown course {code!r}.")
        groups, note = parse_requirements(course.requirements)
        titles = self.courses()
        all_of = [
            [{"code": c, "min_grade": g, "title": titles[c].title if c in titles else ""} for c, g in group]
            for group in groups
        ]
        return {
            "course": course.code, "title": course.title, "has_prerequisites": bool(all_of) or bool(note),
            "all_of": all_of, "note": note, "text": course.requirements,
        }

    @endpoint("Prerequisites", path="courses.psv")
    def required_for(self, code: str) -> list[dict]:
        """Courses that list this course as a prerequisite (what taking it unlocks): [{code, title}]."""
        wanted = _norm_code(code)
        out = []
        for c in self.courses().values():
            groups, _ = parse_requirements(c.requirements)
            if any(req == wanted for group in groups for req, _ in group):
                out.append({"code": c.code, "title": c.title})
        out.sort(key=lambda d: d["code"])
        return out

    # ------------------------------------------------------------- course plans

    @endpoint("Course plans", path="course_plans.txt")
    def search_course_plans(self, query: str = "", faculty: str | None = None) -> list[dict]:
        """
        Programmes that have a course plan (ders planı), best matches first: [{faculty, programme, versions}].
        query matches the programme name or code ("yapay zeka", "YZVE"); faculty filters by faculty name.
        `versions` are the plan versions (e.g. "2021-2022 / Güz Dönemi Sonrası"), oldest first.
        """
        q = _fold(query)
        code_name = self.programme(query).name if q and self._is_programme_code(query) else None
        fq = _fold(faculty or "")
        by_programme: dict[tuple[str, str], list[str]] = {}
        for plan in self.course_plans():
            by_programme.setdefault((plan.faculty, plan.programme), []).append(plan.version)
        scored = []
        for (fac, prog), versions in by_programme.items():
            if fq and fq not in _fold(fac):
                continue
            score = 100 if code_name and prog == code_name else _match_score(q, "", _fold(prog))
            if score:
                scored.append((score, prog, {"faculty": fac, "programme": prog, "versions": versions}))
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [d for _, _, d in scored]

    @endpoint("Course plans", path="course_plans.txt")
    def course_plan(self, programme: str, version: str | None = None) -> dict:
        """
        A programme's course plan, semester by semester.

        programme: name or code ("Yapay Zeka ve Veri Mühendisliği", "YZVE", "bilgisayar mühendisliği (ingilizce)").
        version:   part of a plan version name ("2021"); default = the newest version.
        Each semester lists required courses ({code, title, credits, ects}) and elective groups
        ({group, options: [course codes]}): pick one course from each group's options.
        """
        matches = self.search_course_plans(programme)
        if not matches:
            raise ValueError(f"No course plan matches {programme!r}. Try search_course_plans.")
        best = matches[0]
        exact = [m for m in matches if _fold(m["programme"]) == _fold(programme)]
        if not exact and len(matches) > 1 and _match_score(_fold(programme), "", _fold(matches[1]["programme"])) == \
                _match_score(_fold(programme), "", _fold(best["programme"])) and not self._is_programme_code(programme):
            names = "; ".join(m["programme"] for m in matches[:8])
            raise ValueError(f"{programme!r} matches several programmes: {names}. Use the full name or the code.")
        best = exact[0] if exact else best

        plans = [p for p in self.course_plans() if p.faculty == best["faculty"] and p.programme == best["programme"]]
        if version:
            chosen = [p for p in plans if _fold(version) in _fold(p.version)]
            if not chosen:
                raise ValueError(f"No version matching {version!r}. Versions: {'; '.join(p.version for p in plans)}")
            plan = chosen[-1]
        else:
            plan = plans[-1]

        courses = self.courses()
        semesters = []
        for i, items in enumerate(plan.semesters, 1):
            out, credits = [], 0.0
            for item in items:
                if "group" in item:
                    out.append(dict(item))
                    continue
                c = courses.get(_norm_code(item["code"]))
                out.append({"code": item["code"], "title": c.title if c else "", "credits": c.credits if c else None,
                            "ects": c.ects if c else None})
                credits += (c.credits or 0) if c else 0
            semesters.append({"semester": i, "courses": out, "required_credits": credits})
        return {
            "faculty": plan.faculty, "programme": plan.programme, "version": plan.version,
            "versions": [p.version for p in plans], "semesters": semesters,
        }

    def course_plans(self) -> list[CoursePlan]:
        """Every plan version of every programme, parsed from course_plans.txt."""
        with self._lock:
            if self._plans is None:
                self._plans = parse_course_plans(self._text("course_plans.txt"))
            return self._plans

    def _is_programme_code(self, text: str) -> bool:
        code = text.strip().upper()
        return bool(code) and " " not in code and (code in self.programmes() or code.rsplit("_", 1)[0] in self.programmes())

    # -------------------------------------------------------------- whole files

    def courses(self) -> dict[str, HelperCourse]:
        with self._lock:
            if self._courses is None:
                self._courses = {}
                for f in self._rows("courses.psv", min_fields=8):
                    # The description is last and may itself contain "|".
                    c = HelperCourse(
                        code=f[0].strip(), title=_clean(f[1]), language=f[2].strip(),
                        credits=_num(f[3]), ects=_num(f[4]), requirements=f[5].strip(),
                        class_restrictions=f[6].strip(), description=_clean("|".join(f[7:])),
                    )
                    self._courses[_norm_code(c.code)] = c
            return self._courses

    def lessons(self) -> dict[str, HelperLesson]:
        with self._lock:
            if self._lessons is None:
                self._lessons = {}
                for f in self._rows("lessons.psv", min_fields=11):
                    majors = [] if f[10].strip() == "-" else [m.strip() for m in f[10].split(",") if m.strip()]
                    lesson = HelperLesson(
                        crn=f[0].strip(), course_code=f[1].strip(), teaching_method=f[2].strip(),
                        instructor=f[3].strip(), buildings=f[4].split(), day=f[5].strip(), time=f[6].strip(),
                        room=f[7].strip(), capacity=_int(f[8]), enrolled=_int(f[9]), majors=majors,
                    )
                    self._lessons[lesson.crn] = lesson
            return self._lessons

    def buildings(self) -> dict[str, Building]:
        with self._lock:
            if self._buildings is None:
                self._buildings = {f[0].strip(): Building(f[0].strip(), f[1].strip(), f[2].strip())
                                   for f in self._rows("building_codes.psv", min_fields=3)}
            return self._buildings

    def programmes(self) -> dict[str, Programme]:
        with self._lock:
            if self._programmes is None:
                self._programmes = {f[0].strip(): Programme(f[0].strip(), f[1].strip(), f[2].strip(), f[3].strip())
                                    for f in self._rows("programme_codes.psv", min_fields=4)}
            return self._programmes

    # ----------------------------------------------------------------- private

    def _text(self, filename: str) -> str:
        log.debug("Downloading ITU Helper %s...", filename)
        for attempt in (1, 2, 3):  # raw.githubusercontent.com sometimes stalls; a retry usually goes through
            try:
                response = requests.get(f"{self.base_url}/{filename}", timeout=self.timeout)
                response.raise_for_status()
                break
            except (requests.ConnectionError, requests.Timeout):
                if attempt == 3:
                    raise
                log.info("ITU Helper download of %s failed, retrying (%d/3)...", filename, attempt + 1)
        response.encoding = "utf-8"
        return response.text

    def _rows(self, filename: str, min_fields: int) -> list[list[str]]:
        rows = []
        for line in self._text(filename).splitlines():
            fields = line.split("|")
            if len(fields) >= min_fields:
                rows.append(fields)
        return rows


_REQ_RE = re.compile(r"([A-Za-zÇĞİÖŞÜçğıöşü]{2,4})\s*(\d{3}[A-Za-z]{0,3})\s+MIN\s+([A-Z]{2})")


def parse_requirements(text: str) -> tuple[list[list[tuple[str, str]]], str | None]:
    """
    ITU prerequisite text -> (AND-groups of OR-alternatives as (course code, min grade), note).

        "(MAT 103 MIN DDveya MAT 103E MIN DD)ve FIZ 101 MIN DD"
        -> ([[("MAT 103", "DD"), ("MAT 103E", "DD")], [("FIZ 101", "DD")]], None)

    Courses joined by "veya" (or) share a group; "ve" (and) starts a new one. Text that isn't a
    course list (e.g. "Yok", programme or credit conditions) comes back as `note`.
    """
    text = " ".join((text or "").split())
    if not text or _fold(text) in ("yok", "-"):
        return [], None
    groups: list[list[tuple[str, str]]] = []
    last_end = None
    for match in _REQ_RE.finditer(text):
        code = _norm_code(f"{match[1]} {match[2]}")
        between = _fold(text[last_end:match.start()]) if last_end is not None else ""
        if groups and "veya" in between:
            if all(code != c for c, _ in groups[-1]):
                groups[-1].append((code, match[3]))
        else:
            groups.append([(code, match[3])])
        last_end = match.end()
    rest = _REQ_RE.sub("", text)
    rest = re.sub(r"\b(ve|veya)\b|ve(?=\s*\()|veya(?=\s*\()|[()]", " ", rest)
    leftover = " ".join(rest.split()).strip()
    note = text if (leftover and len(leftover) > 3) or not groups else None
    return groups, note


def parse_course_plans(text: str) -> list[CoursePlan]:
    """
    course_plans.txt -> CoursePlan list. Layout: "# faculty", "## programme", "### plan version", then one line
    per semester with items separated by "=": a course code, or "[Group title*(CODE|CODE|...)]" for electives.
    """
    plans: list[CoursePlan] = []
    faculty = programme = ""
    current: CoursePlan | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            title = line[level:].strip()
            if level == 1:
                faculty, current = title, None
            elif level == 2:
                programme, current = title, None
            elif level == 3:
                current = CoursePlan(faculty, programme, title, [])
                plans.append(current)
            continue
        if current is None:
            continue
        semester = []
        for item in (part.strip() for part in line.split("=")) if line else []:
            if not item:
                continue
            if item.startswith("["):
                title, _, options = item[1:-1 if item.endswith("]") else None].partition("*")
                codes = [o.strip() for o in options.strip().strip("()").split("|") if o.strip()]
                semester.append({"group": title.strip(), "options": codes})
            else:
                semester.append({"code": item})
        current.semesters.append(semester)
    for plan in plans:  # blank lines at the end are not semesters
        while plan.semesters and not plan.semesters[-1]:
            plan.semesters.pop()
    return [p for p in plans if any(p.semesters)]


def _norm_code(code: str) -> str:
    """'yzv406e' / 'YZV  406E' -> 'YZV 406E'."""
    code = "".join(code.split()).upper()
    i = next((i for i, ch in enumerate(code) if ch.isdigit()), len(code))
    return f"{code[:i]} {code[i:]}".strip()


def _fold(text: str) -> str:
    """Lowercase and strip Turkish/accented characters so "Atatürk", "ATATURK" and "ataturk" compare equal."""
    text = (text or "").replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    text = unicodedata.normalize("NFKD", text)
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).split())


def _match_score(q: str, code: str, *texts: str) -> int:
    """How well a folded query matches a folded course code and other texts. 0 = no match."""
    if not q:
        return 1
    compact_q, compact_code = q.replace(" ", ""), code.replace(" ", "")
    if compact_q == compact_code:
        return 100
    if compact_code.startswith(compact_q):
        return 80
    best = 0
    for text in texts:
        if not text:
            continue
        if text == q:
            best = max(best, 70)
        elif text.startswith(q):
            best = max(best, 60)
        elif any(word.startswith(q) for word in text.split()):
            best = max(best, 50)
        elif q in text:
            best = max(best, 40)
        elif all(any(w.startswith(part) for w in text.split()) for part in q.split()):
            best = max(best, 30)  # every query word starts some word: "deep learn", "int mach learn"
    if not best and q in code:
        best = 20
    return best


_DAYS = {
    "monday": ("mon", "pazartesi", "pzt"), "tuesday": ("tue", "sali", "sal"), "wednesday": ("wed", "carsamba", "car"),
    "thursday": ("thu", "persembe", "per"), "friday": ("fri", "cuma", "cum"), "saturday": ("sat", "cumartesi", "cmt"),
    "sunday": ("sun", "pazar", "paz"),
}
_LANGUAGES = {"en": "english", "eng": "english", "ingilizce": "english", "tr": "turkce", "turkish": "turkce"}


def _day(day: str | None) -> str:
    """'Salı' / 'tue' / 'Tuesday' -> 'tuesday'. Empty string if no day given."""
    d = _fold(day or "")
    if not d:
        return ""
    for name, aliases in _DAYS.items():
        if d == name or d in aliases:
            return name
    raise ValueError(f"Unknown day: {day!r}")


def _language(language: str | None) -> str:
    lang = _fold(language or "")
    return _LANGUAGES.get(lang, lang)


def _clean(text: str) -> str:
    return text.replace("&amp;", "&").strip()


def _num(text: str) -> float | None:
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _int(text: str) -> int | None:
    try:
        return int(text.strip())
    except ValueError:
        return None
