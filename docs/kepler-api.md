# ITU Kepler (OBS) API catalog

Reverse-engineered on 2026-12-10 from `https://obs.itu.edu.tr/ogrenci/` (Kepler Beta ÖBS, a Vue SPA).

Sources:
- **bundle**: the frontend's API service object (`js/app.*.js`), which lists every method name, HTTP verb and path.
- **live**: requests actually made while clicking around, or fetched once to see the response shape.

Response schemas list key names and types only; no real values are stored here.
Every JSON response also has `statusCode:int, resultCode:str, resultMessage:str` (left out below).

## Auth

| Step | Request | Notes |
|---|---|---|
| Login | `GET /ogrenci/Auth/Login` | Redirects to `girisv3.itu.edu.tr` (username/password form). An account with several identities (yatay geçiş) gets a `SelectIdentity` step. Sets session cookies on `obs.itu.edu.tr`. |
| Get token | `GET /ogrenci/auth/jwt` | Uses the session cookies and returns the **raw JWT** as the body. No need to sniff it from other requests. |
| Use token | header `Authorization: Bearer <jwt>` | Required on every `/api/...` call. |
| Logout | `GET /ogrenci/auth/logout` | |

JWT claims: `unique_name, display_name, session, role, identity, nbf, exp, iat`. Lifetime is about **5.4 h** (`exp - iat`).
Implication: once we have the session cookies, a plain `requests.Session` can refresh the token by calling `/ogrenci/auth/jwt`. Selenium is only needed for the girisv3 login itself, and maybe not even then; that's worth testing.

## Common IDs

| Name | Where it comes from | Example use |
|---|---|---|
| `donemId` (semester) | `DonemListesi` → `ogrenciDonemListesi[].akademikDonemId`. The newest ID is the current semester. `sonAkademikDurumDonemId: true` marks the last semester with academic status, which is the previous one. | most per-semester endpoints |
| `sinifId` (class section) | `KayitliSinifListesi/{donemId}` → `kayitSinifResultList[].sinifId` | in-term grades, attendance |
| `ogrenciProgramId` | `OgrenciProgamListesi` (sic, typo is in the API) | `MezuniyetimeNeKaldi` |
| `takvimTipiId` | `Takvim/AkademikTakvimTipiListesi` | academic calendar |
| `crn` | course section number (string) | course registration, `SinifNotDagilimi` |
| `grupId` (elective group) | `MezuniyetimeNeKaldi` → `checkMetMezuniyetList[].grupId` | `GrupDersBilgi` |
| `akademikDonemId` (calendar) | `Takvim/DonemListesi/{takvimTipiId}` | `AkademikTakvimDetay` |

## Endpoints

Legend: **R** = read-only · **W** = changes state (don't call casually) · ✅ = verified live · 📦 = seen only in the bundle.

### Profile / account

| Method | Path | Bundle name | Kind | Response (main keys) |
|---|---|---|---|---|
| GET | `/api/ogrenci/KisiselBilgiler/` | getUserInfo | R ✅ | `kisiselBilgiler{adSoyad, kimlikNo, cinsiyet, fakulteTR/EN, bolumAdiTR/EN, telefon, ePosta, ituePosta, ikincil*…, ikincilProgramiVar}` |
| GET | `/api/ogrenci/OgrenciYetkiListesi` | getStudentIdentity | R ✅ | `kisiYetkiListesi[]{yetkiId, ogrenciNo, programSeviyesiTR/EN, yetkiAdiTR/EN, yetkiKodu, aktif, aktifOgrenci}` |
| GET | `/api/ogrenci/OgrenciProgamListesi/` | getStudentProgramList | R ✅ | `ogrenciProgramBilgiListesi[]{ogrenciProgramId, programAdi, ogrenciNo}` |
| GET | `/api/ogrenci/OgrenciFotograf` | getStudentPhoto | R ✅ | `base64Fotograf` |
| GET | `/api/ogrenci/FotografSync` | getSyncStudentPhoto | W? 📦 | not called (sounds like it triggers a sync) |
| GET | `/api/ogrenci/IletisimBilgileri` | getContactInfo | R ✅ | `iletisimBilgiList[]{grupAdiTR/EN, iletisimBilgiList[]{id, iletisimTipiId, iletisimTipiAdiTR/EN, degeri, birincilMi}}` |
| GET | `/api/ogrenci/Iletisim/IletisimTipleri/` | getContactTypeList | R ✅ | `iletisimTipiList[]{id, iletisimTipiAdiTR/EN, grupAnahtari, iletisimTipiAnahtari}` |
| POST | `/api/ogrenci/Iletisim/IletisimBilgisiDuzenle` | addEditContact | W ✅ | body `{"Id": 0, "IletisimTipiId": int, "Degeri": str, "BirincilMi": bool}` → `resultCode: "SCCIletisimBilgisiDuzenle"`. `Id: 0` adds a new entry. |
| POST | `/api/ogrenci/Iletisim/IletisimBilgisiSil` | deleteContact | W ✅ | body `{"id": int}` (lowercase `id`, the entry's `id` from `IletisimBilgileri`) → `resultCode: "SCCIletisimBilgisiSil"` |
| GET | `/api/ogrenci/DanismanBilgi` | getConsultantInfo | R ✅ | `ogrenciDanismanBilgiList[]{adi, soyadi, unvanAdiTR/EN, akademikBirimAdiTR/EN, danismanTipiTR/EN, danismanTipiAnahtari}` |
| GET | `/api/ogrenci/StajBilgi` | getInternshipInfo | R ✅ | `ogrenciStajBilgiList[]{stajTipi, gerekliGunSayisi, tamamlananGunSayisi, baslangicTarihi, bitisTarihi, stajYeri, durumu}` |
| GET | `/api/ogrenci/BorcBilgisi/{donemId}` | getDebtInfo | R ✅ | `ogrenciBorcList[]` (empty in sample) |

> **❓ Partly unknown: editing an existing contact with `IletisimBilgisiDuzenle`**
> - Adding (`Id: 0`) and deleting were captured on 2026-12-10. Both captured `Duzenle` calls were adds.
> - Editing an existing entry probably sends the same body with `Id` set to the entry's `id` (guess, not captured).
> - `IletisimTipiId` values come from `Iletisim/IletisimTipleri` (e.g. 1 and 4 were used in the captures).
> - How to find out: edit an existing entry in the UI and record the request.

### Academic status / graduation

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/DonemListesi/` | getSemesterList | R ✅ | `ogrenciDonemListesi[]{akademikDonemId, donemKodu, akademikDonemAdi/EN, sonAkademikDurumDonemId}` |
| GET | `/api/ogrenci/AkademikDurum/{donemId}` | getAcademicStatus | R ✅ | `akademikDurum{sinifSeviye, verilenKredi, alinanKredi, genelNotOrtalamasi, donemlikNotOrtalamasi, toplamVerilenKredi, mezuniyet}` |
| GET | `/api/ogrenci/KayitDurumu` | getRegistrationStatus | R ✅ | `kayitDurumuList[]{durum, durumKodu, program/bolum/fakulte names, kayitDurumuDonemList[]{sinifSeviye, akademikDonemKodu, verilenKredi, donemlikNotOrtalamasi, genelNotOrtalamasi}}`. **GPA history per semester.** |
| GET | `/api/ogrenci/MezuniyetimeNeKaldi/{ogrenciProgramId}` | getUntilMyGraduation | R ✅ | `mezuniyetimeNeKaldiBilgi{gpa, akts, metKrediTotal, toplamDersSayisi, tamamlananDersSayisi, ogrenciTamamlananStaj, dersPlaniVM{gerekliMezuniyetKredisi, gerekliStajGunu, gerekliMinGPA, …}, checkMetMezuniyetList[]{isMet, donemNo, bransKodu, dersAdi, harfNotu, kredisi, grupName, crn, sinifId, dersId…}, unusedSinifOgrenciList[]{…}}` |
| GET | `/api/ogrenci/BirincilMezuniyetimeNeKaldi` | getPrimaryGraduation | R | **404** for this account (probably double-major only) |
| GET | `/api/ogrenci/IkincilMezuniyetimeNeKaldi` | getSecondaryGraduation | R | **404** for this account |
| GET | `/api/ogrenci/GrupDersBilgi/{grupId}` | getGrupDersBilgi | R ✅ | `grupDersBilgiList[]{dersKodu, dersAdi, aktsKredisi, kredisi, teorik, uygulama, lab}`. **Courses that count for an elective group.** `grupId` comes from `MezuniyetimeNeKaldi` → `checkMetMezuniyetList[].grupId`. |

### Courses, grades, attendance

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/sinif/KayitliSinifListesi/{donemId}` | getLessonList | R ✅ | `kayitSinifResultList[]{sinifId, crn, bransKodu, dersKodu, dersAdiTR/EN, dersDilKodu, yerZamanBilgiTR/EN, …}` |
| GET | `/api/ogrenci/Sinif/SinifHarfNotuListesi/{donemId}` | getGradeList | R ✅ | `sinifHarfNotuResultList[]{crn, bransKodu, dersNo, dersKodu, dersAdiTR/EN, harfNotu, dersDilKodu}`. **Final letter grades.** |
| GET | `/api/ogrenci/Sinif/SinifDonemIciNotListesi/{sinifId}` | getActiveSemesterGradeList | R ✅ | `sinifDonemIciNotListesi[]{degerlendirmeOlcutuAdi, not, degerlendirmeKatkisi, ortalama, standartSapma, sinifSirasi, ogrenciSayisi, aciklama}, ortalama`. **In-term grades with class stats.** |
| GET | `/api/ogrenci/Sinif/SinifNotDagilimi/{donemId}/{crn}` | SinifNotDagilimi | R ✅ | `sinifNotDagilimList[]{harfNotu, sayi}`. **Letter-grade distribution of a class.** The second param is the CRN (matches `SinifHarfNotuListesi[].crn`). |
| GET | `/api/ogrenci/Sinif/SinifOgrenciYoklama/{sinifId}` | SinifOgrenciYoklama | R ✅ | `sinifOgrenciYoklama{genelKatilim, katilim, yoklamaHaftaListe[]{hafta, yoklamaSinifZamanListe[]{gunId, gunAdiTR/EN, yoklamaSaatListesi[]{saat, katildiMi}}}}`. The UI also calls it with `-1`. |
| GET | `/api/ogrenci/sinif/SinifAnketBilgileri/{donemId}` | getSurveyList | R ✅ | `sinifAnketList[]{sinifId, crn, anketAdi, anketURL}`. Course evaluation survey links. |

### Calendars

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/Takvim/DersTakvimi/{donemId}` | getLessonCalendarList | R ✅ | `kayitSinifResultList[]{crn, dersKodu, dersAdiTR/EN, donemBaslangicTarihi, donemBitisTarihi, sinifYerZaman[]{gunKodu, gunAdiTR/EN, baslangicSaati, bitisSaati, kampusAdi, binaAdi, binaKodu, mekanAdi, mekanKapiTabelasi, mekanTipiAdi}}`. **Weekly schedule.** |
| GET | `/api/ogrenci/Takvim/FinalTakvimi?donemId={donemId}` | getFinalCalendarList | R ✅ | `finalBilgiList[]{crn, dersKodu, dersAdiTR/EN, baslangicTarihi, bitisTarihi, finalMekanList[]{binaAdi, derslikKodu}}`. **Final exams.** |
| GET | `/api/ogrenci/Takvim/AkademikTakvimTipiListesi` | getAcademicCalendarTypeList | R ✅ | `akademikTakvimTipiList[]{takvimTipiId, takvimTipAdiTR/EN}` |
| GET | `/api/ogrenci/Takvim/DonemListesi/{takvimTipiId}` | getAcademicCalendarSemesterList | R ✅ | same shape as `/DonemListesi/` |
| GET | `/api/ogrenci/Takvim/AkademikTakvimDetay/{akademikDonemId}` | getAcademicCalendarList | R ✅ | `akademikTakvimDetayList[]{yilAdi, baslik, baslikEn, baslangicTarihi, bitisTarihi}`. ID comes from `Takvim/DonemListesi/{takvimTipiId}`. ⚠️ **Empty for every recent semester** (checked 817, 806, 795); only an old one (145) returned items. That's why the Akademik Takvim page looks broken: ITU hasn't filled it in. |

### Course registration (ders kayıt)

| Method | Path | Bundle name | Kind | Response / body |
|---|---|---|---|---|
| GET | `/api/ogrenci/Takvim/KayitZamaniKontrolu` | checkRegistrationTime | R ✅ | `kayitZamanKontrolResult{ogrenciSinifaKayitOlabilir, ogrenciSiniftanAyrilabilir, ogrenciSinifiTerkEdebilir, danismanIle*, baslangicTarihi, bitisTarihi, akademikDonemId, aciklamaKod, kayitZamanListesi[]}` |
| POST | `/api/ders-kayit/v21` | addLesson | **W** ✅ | Add and drop courses in one call. See "Course add/drop (`ders-kayit/v21`)" below. |
| GET | `/api/ogrenci/Sinif/DersKayitIstekleri` | DersKayitIstekleri | R ✅ | `dersKayitIstekListesi[]{timeStamp, identityNumber, requestBody{ecrn[], scrn[]}, responseBody{ecrnResultList[]{crn, operationFinished, statusCode, resultCode, resultData}, scrnResultList[]}, duration}`. **Registration request history, which also shows the v21 response shape.** |
| GET | `/api/ogrenci/DersKayitDurumu` | getLessonRegistrationStatus | R ✅ | `dersKayitDurumuList[]{durum, durumKodu, program info, dersKayitDurumuDonemList[]{akademikDonemKodu, akademikDonemAdi, dersKayitDurumu}}` |

#### Course add/drop (`ders-kayit/v21`)

Source: the working code in [itu-ders-secici](https://github.com/AtaTrkgl/itu-ders-secici) (`src/request_manager.py`), plus the history in `Sinif/DersKayitIstekleri`. It can't be tried outside the registration period.

**Request**
```
POST https://obs.itu.edu.tr/api/ders-kayit/v21
Authorization: Bearer <jwt>
Content-Type: application/json

{"ECRN": ["21345", "21346"], "SCRN": ["20111"]}
```
- `ECRN` = CRNs to **add**, `SCRN` = CRNs to **drop**. Either can be `[]`. Both are strings.
- At most 12 CRNs (`VAL15`).

**Before calling:** `GET /api/ogrenci/Takvim/KayitZamaniKontrolu` → `ogrenciSinifaKayitOlabilir` (can add) / `ogrenciSiniftanAyrilabilir` (can drop).
That check, and v21 itself, can return an HTML **503 "Service Unavailable"** page right when registration opens. itu-ders-secici treats that as "registration has started".

**Response**
```json
{
  "ecrnResultList": [{"crn": "21345", "operationFinished": true, "statusCode": 0, "resultCode": "successResult", "resultData": null}],
  "scrnResultList": [{"crn": "20111", "operationFinished": true, "statusCode": 0, "resultCode": "...", "resultData": null}]
}
```

**`resultCode` values** (from [itu-ders-secici](https://github.com/AtaTrkgl/itu-ders-secici), which took most of them from [MustafaKrc/ITU-CRN-Picker](https://github.com/MustafaKrc/ITU-CRN-Picker)):

| Code | Meaning | itu-ders-secici treats it as |
|---|---|---|
| `successResult`, `Ekleme İşlemi Başarılı`, `Silme İşlemi Başarılı` | success (add / drop) | done |
| `errorResult`, `error`, `null` | operation failed | give up |
| `VAL01` | failed because of a problem | retry |
| `VAL02`, `NULLParam-CheckOgrenciKayitZamaniKontrolu` | outside the registration window | retry |
| `VAL03` | already taken this semester | give up |
| `VAL04` | not in your course plan | give up |
| `VAL05` | over the semester credit limit | give up |
| `VAL06`, `Kontenjan Dolu` | quota full | retry / switch to backup CRN |
| `VAL07` | already passed with AA | give up |
| `VAL08` | program requirement not met | give up |
| `VAL09` | time conflict with another course | give up |
| `VAL10` | not registered to that CRN (on drop) | give up |
| `VAL11` | prerequisites not met | give up |
| `VAL12` | not offered this semester | give up |
| `VAL13` | temporarily blocked | retry |
| `VAL14`, `ERRLoad` | system not responding | retry |
| `VAL15` | max 12 CRNs | give up |
| `VAL16` | another operation in progress | retry |
| `VAL18` | CRN blocked | give up |
| `VAL19` | associate-degree course | give up |
| `VAL20` | only 1 course can be dropped per semester | give up |
| `VAL21` | **rate limit hit, 1-hour registration ban** | stop, wait an hour |
| `VAL22` | already passed with CC or better, can't retake to raise the grade | give up |
| `CRNListEmpty`, `CRNNotFound` | empty list / unknown CRN | give up |

**Rate limiting:** itu-ders-secici waits 3 s between attempts and adds random delays after 30 requests. `VAL21` means a 1-hour ban.

### Registration drafts (taslak)

| Method | Path | Bundle name | Kind | Response / body |
|---|---|---|---|---|
| GET | `/api/ogrenci/DersKayitTaslak/KayitZamaniKontrolu` | checkDraftTime | R ✅ | `kayitZamanKontrolResult{ogrenciTaslakOlusturabilir, akademikDonemId, akademikDonemKodu, …}` |
| GET | `/api/ogrenci/DersKayitTaslak/TaslakBilgisi/{donemId}` | getDraftInfo | R ✅ | `taslakBilgi` (null when there's no draft) |
| GET | `/api/ogrenci/DersKayitTaslak/KayitliTaslakCRNListesi/{donemId}` | getDraftInfoCRN | R ✅ | `kayitliTaslakCRNListesi[]` |
| GET | `/api/ogrenci/DersKayitTaslak/TaslakTakvimi/{donemId}` | getDraftSchedule | R ✅ | `kayitSinifResultList[]` (same shape as DersTakvimi) |
| GET | `/api/ogrenci/DersKayitTaslak/TaslakKontrol/{donemId}` | checkDraft | R ✅ | `taslakKontrolResultList` |
| POST | `/api/TaslakKontrolAPI/v1/` | checkCRNInputsForDraft | R? 📦 | validates CRNs for a draft; body unknown, TODO capture |
| POST | `/api/ogrenci/DersKayitTaslak/TaslakOlustur/` | createDraft | **W** 📦 | body unknown, TODO capture |
| GET | `/api/ogrenci/DersKayitTaslak/TaslakSil/{id}` | deleteDraft | **W** 📦 | ⚠️ a GET that deletes; never call it while probing |

> **❓ Unknown: `POST /api/TaslakKontrolAPI/v1/`** (checkCRNInputsForDraft)
> - Request body: unknown. Probably a CRN list, maybe shaped like the v21 `{"ECRN": [...], "SCRN": [...]}` (guess).
> - Response: unknown.
> - Side effects: unclear. The name says "check", but it hasn't been confirmed read-only.
> - How to find out: type CRNs into the draft page during the draft period (before the semester starts) and record the request. Not possible on 2026-12-10.

> **❓ Unknown: `POST /api/ogrenci/DersKayitTaslak/TaslakOlustur/`** (createDraft)
> - Request body: unknown. Probably `donemId` plus a CRN list (guess).
> - Response: unknown.
> - When: only works while `DersKayitTaslak/KayitZamaniKontrolu` returns `ogrenciTaslakOlusturabilir: true` (currently false).
> - How to find out: save a draft in the UI during the draft period (before the semester starts) and record the request. Not possible on 2026-12-10.

### Documents

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/Belgeler/TranskriptOnizleme` | transcriptPreviewTr | R ✅ | `belgeAsByteArray` (base64 PDF) |
| GET | `/api/ogrenci/Belgeler/TranskriptIngilizceOnizleme` | transcriptPreviewEn | R ✅ | `belgeAsByteArray` (base64 PDF) |
| GET | `/api/ogrenci/Belgeler/MikroKrediOnizleme` | mikroKrediOnizleme | R ✅ | `belgeAsByteArray`, which is **null** for students without micro-credentials |

The Öğrenci Belgesi page (`/ogrenci/BelgeIslemleri/OgrenciBelgesi`) makes no API calls. It's a static information page.

### Announcements

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/Duyuru/Liste/{lang}/{type}` | getAnnouncementList | R ✅ | `duyuruOzetList[]` (empty right now). UI uses `tr-tr/duyuru`. |
| GET | `/api/ogrenci/Duyuru/Detay/{id}` | getAnnouncementDetail | R 📦 | not tested with a real id |

### Graduation ceremony

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/MezuniyetToreni/BasvuruDonemi` | getGraduationCeremonyPeriod | R ✅ | `mezuniyetToreniBasvuruDonemi` (null) |
| GET | `/api/ogrenci/MezuniyetToreni/KatilimDurumu` | getGraduationCeremonyStatus | R ✅ | `mezuniyetToreniKatilimDurumu: bool` |
| GET | `/api/ogrenci/MezuniyetToreni/MisafirListesi` | getGraduationCeremonyGuestList | R ✅ | `mezuniyetMisafirListesi` |
| GET | `/api/ogrenci/MezuniyetToreni/MekanListesi` | getGraduationPlaceList | R ✅ | `mezuniyetMekanBilgisiList` |
| GET | `/api/ogrenci/MezuniyetToreni/MisafirBilet/{id}` | getGraduationGuestTicket | R 📦 | |
| POST | `/api/ogrenci/MezuniyetToreni/KatilimBildir` | graduationCeremonyRegister | W 📦 | |
| POST | `/api/ogrenci/MezuniyetToreni/MisafirEkle` | graduationCeremonyAddGuest | W 📦 | |
| POST | `/api/ogrenci/MezuniyetToreni/MisafirSil` | graduationDeleteGuest | W 📦 | |

> **❓ Unknown: `POST /api/ogrenci/MezuniyetToreni/KatilimBildir`** (graduationCeremonyRegister)
> - Request body: unknown. Probably a yes/no attendance answer and maybe a venue ID from `MekanListesi` (guess).
> - Response: unknown.
> - When: only during the ceremony application period (`BasvuruDonemi` is null right now), and probably only for graduating students.

> **❓ Unknown: `POST /api/ogrenci/MezuniyetToreni/MisafirEkle`** (graduationCeremonyAddGuest)
> - Request body: unknown. Probably the guest's details (guess).
> - Response: unknown.
> - When: same as above.

> **❓ Unknown: `POST /api/ogrenci/MezuniyetToreni/MisafirSil`** (graduationDeleteGuest)
> - Request body: unknown. Probably a guest ID from `MisafirListesi` (guess).
> - Response: unknown.
> - When: same as above.

### UI / meta

| Method | Path | Bundle name | Kind | Response |
|---|---|---|---|---|
| GET | `/api/ogrenci/KapaliMenuListesi` | closedSidebarMenuItem | R ✅ | `kapaliMenuListesi[]` (menus disabled right now) |
| GET | `/api/ogrenci/SurecYonetimiYetkiKontrol` | getSYYKontrol | R ✅ | `surecYetkiList[]{yetkiAdi, yetkiAnahtari, surecYetkiUrl}`. Links to other process-management apps. |

## Suggested first agent tools

Read-only and high value: weekly schedule (`DersTakvimi`), final exams (`FinalTakvimi`), in-term grades with class average/rank (`SinifDonemIciNotListesi`), letter grades plus distribution, attendance (`SinifOgrenciYoklama`), GPA history (`KayitDurumu`), graduation progress (`MezuniyetimeNeKaldi`), registration window (`KayitZamaniKontrolu`), transcript PDF.
Actions: register or drop CRNs (`ders-kayit/v21`, needs confirmation), registration drafts.

## Open TODOs
- Capture request bodies for `TaslakOlustur` and `TaslakKontrolAPI/v1` during the next draft period (before the semester starts).
- Capture an *edit* of an existing contact (`IletisimBilgisiDuzenle` with a non-zero `Id`).
- Graduation ceremony POSTs: only possible for graduating students during the application period.
- `Duyuru/Detay/{id}`: needs a real announcement to exist.
- Semester IDs: `DonemListesi` marks the last semester *with academic status* (`sonAkademikDurumDonemId`, 795), not the current one. The newest ID (806) is the semester in progress.
- Check whether `/ogrenci/auth/jwt` works with only the cookies in a plain `requests` session (that would let us skip Selenium for token refresh).
- Other ITU sites (Ninova, the course schedule at obs.itu.edu.tr/public, the cafeteria menu, etc.) aren't covered here.
