---
name: itu-sdk
description: Access a student's Istanbul Technical University (ITU / İTÜ) accounts through the `itu` CLI — Kepler/OBS (profile, GPA, letter and in-term grades, weekly schedule, final exams, attendance, transcript PDFs, graduation progress, course registration), Ninova (courses, announcements, assignments, files, grades), Portal (cafeteria menu, campus card balance, notifications, dormitory, scholarships, internships, parking), Yardım (help desk: FAQ search, help tickets to university units) and ITU Helper (public course catalog, prerequisites, programme course plans, CRNs, instructors, rooms, free seats). Use whenever the user asks about their ITU courses, grades, exams, schedule, homework, Ninova, Kepler, OBS, CRNs or course registration, in English or Turkish (not, notlarım, harf notu, vize, ortalama, GNO, ders programı, final sınavı, sınav takvimi, ödev, duyuru, devamsızlık, yoklama, transkript, ders kaydı, kontenjan, mezuniyet, danışman, dönem, ders planı, önkoşul, bina, yemekhane, yemek menüsü, kampüs kart bakiyesi, yurt, burs, staj, otopark, yardım, sıkça sorulan sorular, SSS, yardım bileti, öğrenci işleri'ne sor).
---

# ITU SDK

The `itu` command (pip package `itu-sdk`) talks to ITU's websites with the user's own login.
Always add `--json`: results go to stdout as JSON, errors go to stderr as `{"error", "message", ...}`.

**Language:** most users are Turkish students. Answer in the language the user writes in. ITU's data is in
Turkish (course names, field names, announcements): keep course codes and names as they are, and translate
field meanings (see the glossary) only when answering in English.

```bash
itu <service> <method> [positional args] [--param value ...] --json
```

Services:

| Service | What | Login | Reference |
|---|---|---|---|
| `kepler` | Student information system (OBS): profile, grades, GPA, schedule, exams, documents, registration | yes | [references/kepler.md](references/kepler.md) |
| `ninova` | Course site: courses, announcements, assignments, files, grades | yes | [references/ninova.md](references/ninova.md) |
| `portal` | Campus services: cafeteria menu (yemekhane), campus card balance/transactions, notifications, internet quota, dormitory, scholarships, internships (staj), parking | yes | [references/portal.md](references/portal.md) |
| `yardim` | Help desk: search FAQs (SSS) of every unit (no login), your help tickets and their answers, open/answer tickets | tickets only | [references/yardim.md](references/yardim.md) |
| `helper` | Public data: course catalog, prerequisites, programme course plans (ders planı), this term's lessons/CRNs, buildings, programmes | no | [references/helper.md](references/helper.md) |

Read the reference file of a service before calling methods you haven't used yet: it lists every method,
its parameters and defaults. `itu list --json` prints the same catalog, and `itu <service> <method> --help --json` one method.

## 1. Check the login first

```bash
itu whoami --json
```

- Exit code 0 → logged in.
- Exit code 3 / `"error": "not_logged_in"` → ask the user to run `itu login` **themselves** in their terminal.
  Never ask for, type, or store the user's ITU password yourself, and never put it on a command line.
- `"error": "login_failed"` → the saved password was rejected (changed password?); ask the user to run `itu login` again.
- `"error": "identity_choice_required"` → the account has several majors/student records (changed major, double
  major) and none is chosen. Show the user the `identities` from the error (programme, student no, status; the
  `Aktif` one is usually current), ask which major to use, then run `itu identity <student_no>` and retry.
  `itu identity --json` shows the saved choice; the user can switch any time the same way.

## 2. Call methods

Parameter names accept `--kebab-case`, `--snake_case` or `--camelCase`; method names too (`getPersonalInfo` = `get_personal_info`).
Positional values fill parameters in order. Lists are comma-separated. Booleans are flags (`--available-only`, `--no-class-files`).

```bash
itu kepler get_personal_info --json
itu kepler get_letter_grades --json                 # semester_id omitted -> current semester
itu kepler get_letter_grades --semester-id 225 --json
itu kepler get_weekly_schedule --json
itu kepler get_final_exams --json
itu ninova get_all_assignments --json               # every course's assignments with deadlines
itu ninova get_announcements "BLG 101E" --json      # course by code, CRN or /Sinif/... path
itu helper search_lessons --course "BLG 101E" --available-only --json
itu portal get_food_menu --meal dinner --json        # cafeteria menu (today; --day 2026-12-17)
itu portal get_card_balance --json                  # campus card balance
itu yardim search_faq "öğrenci belgesi" --json       # help-desk FAQs (then get_faq <id>)
itu yardim get_tickets --json                       # your help tickets (get_ticket <id> for answers)
itu helper course "MAT 103" --json
itu helper prerequisites "BLG 456E" --json         # all_of = AND of OR-groups, with minimum grades
itu helper course_plan YZVE --json                 # programme by code or name; newest plan version
itu helper building Bilgisayar --json              # buildings/programmes: code or name both work
```

Exit codes: 0 ok · 1 ITU/API error · 2 bad usage (or a write method without `--yes`) · 3 not logged in / login problem.

## 3. Finding IDs (Kepler)

`semester_id`, `program_id` and `calendar_type_id` are filled in automatically when omitted. Other IDs:

| Need | Get it from |
|---|---|
| `semester_id` of a past term | `get_semesters` → `ogrenciDonemListesi[].akademikDonemId` |
| `class_id` (`sinifId`) | `get_registered_classes` → `kayitSinifResultList[].sinifId` (also has `crn`, `bransKodu`, `dersKodu`) |
| `crn` for `get_grade_distribution` | `get_letter_grades` / `get_registered_classes` → `crn` |
| `group_id` | `get_graduation_progress` → `checkMetMezuniyetList[].grupId` |
| `announcement_id` | `get_announcements` → list items' `id` |

Typical chains:
- In-term grades of a course: `get_registered_classes` → pick `sinifId` by `bransKodu + dersKodu` → `get_term_grades --class-id <sinifId>`.
- Attendance: same `sinifId` → `get_attendance --class-id <sinifId>`.
- Ninova: `get_courses` → use `code`, `crn` or `path` as `course`; `get_assignments <course>` → `get_assignment --path <path>`.

## 4. Turkish field glossary

| Field | Meaning | Field | Meaning |
|---|---|---|---|
| `akademikDonemId` / `donemId` | semester id | `sinifId` | class (section) id |
| `bransKodu` + `dersKodu` | course code (e.g. BLG + 101E) | `dersAdiTR` / `dersAdiEN` | course name |
| `harfNotu` | letter grade | `not` | grade/score |
| `ortalama` | average | `standartSapma` | standard deviation |
| `sinifSirasi` | rank in class | `ogrenciSayisi` | number of students |
| `degerlendirmeOlcutuAdi` | assessment (Vize = midterm, Ödev = homework, Final) | `degerlendirmeKatkisi` | weight (%) |
| `kredi` / `kredisi` | credits | `akts` | ECTS |
| `gpa` | grade point average | `donem` | semester / term |
| `gunAdiTR/EN`, `baslangicSaati`, `bitisSaati` | day, start, end time | `binaKodu`, `mekanAdi` | building, room |
| `baslangicTarihi` / `bitisTarihi` | start / end date | `duyuru` | announcement |
| `odev` | assignment | `yoklama` | attendance |
| `danisman` | advisor | `staj` | internship |
| `mezuniyet` | graduation | `borc` | debt / fees |

Ninova dates are Turkish text (`"22 Ekim 2026 11:00"`) plus an ISO field (`date_iso`, `end_iso`, ...): use the ISO one.

## 5. Documents and files

Transcripts (`get_transcript_tr`, `get_transcript_en`) contain a base64 PDF that is elided from the output.
Add `--save` to write the PDF (and the JSON) to the user's Downloads folder, or `--save=<folder>`
for another folder; the saved paths are printed on stderr.
Ninova file areas can contain folders (`is_folder: true` in `get_files`). Open one with
`itu ninova get_files <course> --folder <its url> [--class-files] --json` and go deeper the same way; only files can be
downloaded.
`itu ninova download_file --url <url> --json` saves a Ninova file to the user's Downloads folder (never overwriting) and returns
`{"file", "bytes"}`. Tell the user the full `file` path so they can open it.

## 6. Safety rules

Methods marked ⚠️ in the references change real data: `kepler register_courses` (adds/drops courses),
`kepler save_contact`, `kepler delete_contact`, `yardim create_ticket` and `yardim reply_ticket` (send a
message to university staff in the student's name).

- Only call them when the user explicitly asked for that exact change.
- First show the user exactly what will happen (CRNs to add/drop, contact value, the
  ticket's unit, category, title and full text) and get a clear "yes".
- They refuse to run without `--yes`; add it only after that confirmation.
- Course registration: check `itu kepler get_registration_time --json` first and never retry in a loop
  (repeated requests get the student a 1-hour registration ban, result code VAL21).

Everything else is read-only. Treat the results as the user's private data: don't send them anywhere the
user didn't ask for.

## 7. Python alternative

When writing Python instead of shelling out:

```python
import itu_sdk                       # uses the login saved by `itu login`
itu_sdk.kepler.get_letter_grades(itu_sdk.kepler.current_semester_id())
itu_sdk.ninova.get_all_assignments()
itu_sdk.helper.search_lessons(course="BLG 101E", available_only=True)
```
