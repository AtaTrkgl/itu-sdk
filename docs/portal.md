# ITU Portal (portal.itu.edu.tr)

Page map, collected from the browser. Implemented in `src/itu_sdk/sites/portal.py` (`itu portal ...`).

## Login
- `https://portal.itu.edu.tr/` → girisv3 `Login.aspx?...&currentURL=https://portal.itu.edu.tr/login.aspx?ReturnUrl=/apps/default/`
- Same girisv3 SSO as Kepler/Ninova → a `SiteClient` with `login_url = https://portal.itu.edu.tr/apps/default/`.

## Pages (menu links, mostly ASP.NET WebForms `.aspx`)
Profile
- `/apps/profil/itu-giris/hesap.aspx` — ITU account
- `/apps/profil/rehber-bilgileri.aspx` — directory (rehber) info
- `/apps/profil/kart-secimi.aspx` — card selection
- `/apps/profil/acil-durum-iletisim-formu/` — emergency contact form

Internship (staj)
- `/apps/ogrenci/staj-islemleri/{staj-bilgilendirme, belgeler, staj-is-guvenligi-egitim, staj-bilgileri, staj-duyuru, staj-esaslari, staj-kayit}.aspx`

Other student
- `/apps/ogrenci/burs-islemleri/` — scholarships
- `/apps/yurt` — dormitory

Club management (MVC app, has XHR endpoints) — **not in the SDK yet**, documented only
- `/apps/kulup-yonetim-sistemi` (home)
- `/Kulup`, `/Kulup/Kuluplerim`, `/Kulup/KulupMesajOlustur`, `/Kulup/KulupOlustur`
- `/Etkinlik/YaklasanEtkinlik`, `/Yarisma/YaklasanYarisma`, `/Kisi/UyelikOnay`
- XHR: `/Takvim/TakvimZamaniniGetir`, `/Toplanti/GuncelToplantiBilgisiGetir`

Services (hizmetler)
- wireless sponsor accounts, `kart-hizmetleri/kart-islemleri.aspx`, `kovan-hizmeti.aspx`,
  `otopark-hizmetleri/otopark-aboneligi.aspx`, `sms-ile-sifre-degistirme.aspx`,
  `vpn-hizmeti/vpn-hesabi-olustur.aspx`, `isg-egitim/is-guvenligi-egitimi.aspx`

EBYS (documents): `/apps/ebys/birim`, `/apps/ebys/kisi/yetkilerim.aspx`, `/apps/ebys/yardim/ebys-sss.aspx`

Apps list: `/apps/uygulamalar/default.aspx`

## Home page JSON API (in the SDK)
`GET /apps/default/service/service.aspx/<Method>?k=<JSON-encoded value>` with `Content-Type: application/json`;
the answer is `{"d": {..., "StatusCode", "ResultMessage", "Time"}}`.

| Method | Params | Returns | SDK |
|---|---|---|---|
| `GetFoodMenu2` | `notIncludeKey=""`, `ogunKey="itu-ogle-yemegi-genel"` / `"itu-aksam-yemegi-genel"`, `date="17.12.2026"` | `FoodList[{FoodName, FoodType, TotalWeight, FoodSideEffectInformationList[{SideEffectName(EN)}]}]`, `MenuTotalKcal` | `get_food_menu` |
| `GetBalance` | – | `BalanceInformation{Balance, ITUNumber, BalanceGetDate, Transitions[]}` | `get_card_balance` |
| `GetNotification` | `all=false` | `NotificationInformationList[{Title, SummaryText, ContentText, CreateDate, IsRead}]` | `get_notifications` |
| `GetEtkinlik` | – | `EtkinlikInformationList[{EtkinlikAdi, EtkinlikAciklamasi, URL}]` | `get_events` |
| `GetQuota` / `GetQuotaEski` | – | `KotaInformation{KotaKullanilan, KotaTotal, KotaYuzde}` | `get_internet_quota` |
| `GetYardim` | – | `YardimInformationList[{Title, TicketStateName, URL}]` | `get_help_tickets` |
| `GetMobileAgreement`, `GetHavaDurumu` | – | mobile agreement flag; weather | – |

The vegetarian/vegan menu checkbox on the home page did not change the results of `GetFoodMenu2` in testing.

## HTML pages (in the SDK, parsed into `[{title, rows | fields}]`)
`get_card_transactions` (kart-islemleri), `get_account_info` (hesap), `get_directory_info` (rehber-bilgileri),
`get_id_cards` (kart-secimi), `get_dormitory` (yurt), `get_scholarship_applications` (burs-islemleri),
`get_internships` (staj-bilgileri), `get_internship_announcements` (staj-duyuru),
`get_parking_subscriptions` (otopark-aboneligi).

Not in the SDK, kept here for reference: any other Portal page can be read the same way with the internal parser,
`page_sections(BeautifulSoup(html))` in `sites/portal.py` (a generic `get_page(path)` endpoint was considered
and left out: agents would have to guess paths and get unlabeled sections).

Internship pages have no XHR: plain server-rendered HTML.

### Internship document downloads (in the SDK: `get_internship_documents`, `download_internship_document`)
All are POSTs of the whole Staj Bilgileri form back to `staj-bilgileri.aspx`; the response is the file.
- **SGK** entry/exit (`a.sgkBelgeIndir`): `__EVENTTARGET=...$lbSGKIseGirisBelgesiIndir` / `...$lbSGKIstenCikisBelgesiIndir`.
- **Blank forms** (`btnTurkceForm` / `btnIngilizceForm`, class `file-upload-button`): `__EVENTTARGET` = the button, plus
  `hfStajBelgeTuruId` = `data-staj-belge-turu-id` and `hfStajId` = the `.staj-container`'s `data-object-id`.
  The page's JS also opens the "… Yükle" upload dialog on click, but the postback itself only downloads the template;
  the upload is a separate `lbBelgeYukle` postback with a file, which the SDK never sends.
- **Uploaded files** (`a.aDownloadFormLink`, "buradan"/"here"): same two hidden fields, then the hidden
  `btnBelgeIndir` submit button.

Writes (uploads, deleting an internship, applications, subscriptions, VPN/sponsor accounts) are not implemented.
