# ITU Yardım (yardim.itu.edu.tr)

The university help desk. Students search each unit's frequently asked questions (SSS) and send
help tickets (yardım biletleri) to a unit; the unit answers on the ticket and by e-mail.

All pages are ASP.NET WebForms (server-rendered HTML, `__VIEWSTATE` / `__EVENTVALIDATION` postbacks).
The SDK client is `itu_sdk.sites.yardim.YardimAPI` (`itu yardim ...`).

## Login

FAQ pages are public. Ticket pages redirect `/Biletlerim.aspx` → `/Login.aspx?ReturnUrl=...` → girisv3
SSO, then back. The SDK's `login_url` is `/Biletlerim.aspx`.

## Page map

| Page | What | SDK |
|---|---|---|
| `GET /search.aspx?s=<text>` | FAQ search. Each hit is a `div.panel` with `h3` title, `div.row` summary, `sss.aspx?id=<guid>` link and `birim.aspx?birim=<id>` unit link. The side menu lists all units. | `search_faq`, `get_units` |
| `GET /sss.aspx?id=<guid>` | One FAQ: `h1.text-info` title (uppercased by the site), answer paragraphs, star rating | `get_faq` |
| `GET /birim.aspx?birim=<id>` | A unit's FAQs (same panel markup) | `get_unit_faqs` |
| `GET /Biletlerim.aspx` | Your tickets: `table.table-bordered` (Bilet No, Soru, Durumu, Son İşlem Tarihi, Bilet Tarihi), 5 per page. Filters (unit, category, status, date range) and paging are postbacks (`...$lbNext`, `...$rptUserTalepList$ctlNN$lbPagination`). Dates are `MM/DD/YYYY HH:MM:SS`. | `get_tickets` |
| `GET /bilet.aspx?id=<n>` | 302 → `/itubilet.aspx?id=<n>` | |
| `GET /itubilet.aspx?id=<n>` | Ticket detail: "Yardım Bileti Bilgileri" table (Bilet No, İlgili Birim, Kategori, Alt Kategori, Durumu) and "Yapılan İşlemler" (newest first; author `<strong>` + `@date`, message; status changes read "Yardım bileti X birimi tarafından @date tarihinde Kapandı."). Open tickets also have a reply form: `CtrlDescription` textarea, `FileUpload1`, `btnSubmit` "Gönder". | `get_ticket`, `reply_ticket` ⚠️ |
| `/birimsec.aspx` | "Pick a unit" list; each unit is a postback that redirects to the form below | |
| `GET /biletolustur.aspx?birim=<id>&kid=<category>&akid=<sub>` | New ticket form: `CtrlTalepKonusuId` category select (postback on change fills `CtrlTalepAltKonusuId`), `CtrlTitle`, `CtrlDescription`, `FileUpload1`, `btnSubmit` "Yardım Biletini Oluştur". Shows the e-mail the answer goes to. | `get_ticket_categories`, `create_ticket` ⚠️ |
| `/biletolusturuldu.aspx` | Success page: "Bilet numaranız <n>'dır" | |
| `GET /biletolustur.aspx/GetBirimIstatistik?birimid=<id>` | Unit statistics (page method called by the form) | not in SDK |

Ticket statuses: Yeni, Cevap Bekleniyor, Teslim Edilebilir, Yeniden Açıldı, Kapandı, Arşiv.

## Notes

- `create_ticket` and `reply_ticket` are write methods (`--yes` required in the CLI, hidden in the
  explorer). They never attach files. They were checked against the live forms but only tested with
  mocks, so a real ticket isn't sent by the test suite.
- The ticket creation POST itself wasn't captured in the network log (the page navigated); the SDK
  submits the form's own fields plus `btnSubmit`, the way the browser does.
