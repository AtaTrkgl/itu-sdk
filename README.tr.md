# itu-sdk

[🇬🇧 English](https://github.com/AtaTrkgl/itu-sdk/blob/main/README.md)

İstanbul Teknik Üniversitesi'nin web sitelerine erişim için Python SDK'sı, komut satırı aracı ve yapay zekâ ajanı becerisi (agent skill):

| Servis | Site | Neler alınabilir |
|---|---|---|
| `kepler` | Kepler / OBS (obs.itu.edu.tr) | kişisel bilgiler, ortalama, harf notları ve dönem içi notlar, haftalık ders programı, final sınavları, devamsızlık, transkript, mezuniyet durumu, ders kaydı |
| `ninova` | Ninova (ninova.itu.edu.tr) | dersler, duyurular, ödevler, dosyalar, notlar, yoklama |
| `yardim` | [İTÜ Yardım](https://yardim.itu.edu.tr) | yardım masası: SSS arama, yardım biletleriniz, bilet açma ve yanıtlama |
| `portal` | [ITU Portal](https://portal.itu.edu.tr) | yemekhane menüsü, kampüs kart bakiyesi ve hareketleri, bildirimler, internet kotası, yurt, burs, staj, otopark |
| `helper` | [ITU Helper](https://github.com/itu-helper/data) açık verisi | ders kataloğu, önkoşullar, bölüm ders planları, bu dönemin CRN'leri, öğretim üyeleri, derslikler, boş kontenjan (giriş gerekmez) |

Giriş, İTÜ'nün tek oturum açma sistemi (girisv3) üzerinden düz HTTP istekleriyle yapılır; tarayıcı gerekmez.

## Kurulum

Python 3.10 veya üstü gerekir. Kurulum betikleri paketi kullanıcınız için kurar **ve `itu` komutunu PATH'e ekler**:

```powershell
# Windows (PowerShell), reponun bir kopyasından
.\install.ps1 -Source . -Skills        # -Skills yapay zekâ ajanı becerisini de kurar
```

```bash
# macOS / Linux
./install.sh . --skills
```

`-Source` / yol verilmezse `itu-sdk` PyPI'dan kurulur (yayınlandığında).

Doğrudan pip ile de kurabilirsiniz, ancak pip PATH'i değiştiremez. Kurulumdan sonra şunu çalıştırın:

```bash
pip install --user itu-sdk             # veya: pip install --user -e .
python -m itu_sdk setup                # `itu` komutunun bulunduğu klasörü PATH'e ekler
```

`itu setup`, Windows'ta klasörü kullanıcı PATH'ine (kayıt defteri `HKCU\Environment`) ekler; macOS/Linux'ta
`~/.profile`, `~/.bashrc` ve `~/.zshrc` dosyalarına bir `export PATH=...` satırı ekler. Sanal ortam (venv)
içinde hiçbir şey yapmaz, çünkü ortamı etkinleştirmek `itu`'yu zaten PATH'e koyar. `itu setup --check` yalnızca
durumu gösterir. Ardından yeni bir terminal açın (ve yapay zekâ ajanı uygulamalarını yeniden başlatın).
`python -m itu_sdk ...` komutu PATH ayarlanmadan da çalışır.

[pipx](https://pipx.pypa.io) ile de kurulabilir: `pipx install itu-sdk`, ardından `pipx ensurepath`.

## Komut satırı: `itu`

```bash
itu login                                  # kullanıcı adı ve şifre sorar; şifre işletim sisteminin anahtarlığına kaydedilir
itu whoami
itu identity                               # bölüm değiştirdiyseniz / çift anadal: hangi kimliğin kullanılacağı
itu                                        # etkileşimli gezgin (menüler, seçim listeleri)

itu list                                   # tüm metotlar, gruplar halinde
itu kepler getPersonalInfo                 # camelCase, snake_case ve kebab-case yazımlarının hepsi çalışır
itu kepler get_letter_grades               # semester_id verilmezse içinde bulunulan dönem kullanılır
itu kepler get_term_grades --class-id 123456
itu kepler get_transcript_en --save      # PDF'i İndirilenler klasörüne yazar
itu ninova get_assignments "BLG 101E"      # ders kodu, CRN veya /Sinif/... yolu ile
itu helper search_lessons --course BLG --day salı --available-only
itu portal get_food_menu --meal akşam             # yemekhane menüsü
itu yardim search_faq transkript                 # yardım masası SSS
itu helper prerequisites "BLG 456E"         # bir dersin önkoşulları
itu helper course_plan YZVE                # bir bölümün dönem dönem ders planı
itu helper building Bilgisayar             # kod veya isim: "BBB" de çalışır
itu kepler get_final_exams --help          # bir metodun parametreleri ve açıklaması
itu logout
```

Seçenekler (herhangi bir konumda): `--json` stdout'a ham JSON · `--save` sonuçları/PDF'leri dosyaya yaz (başka klasör için `--save=KLASÖR`) ·
`--full` base64 verileri (PDF, fotoğraf) çıktıda tut · `-y/--yes` veri değiştiren metotları onayla · `-v` ayrıntılı log.

Çıkış kodları: `0` başarılı, `1` İTÜ/API hatası, `2` kullanım hatası, `3` giriş yapılmamış.

Veri değiştiren metotlar (`kepler register_courses`, `save_contact`, `delete_contact`) yalnızca `--yes` ile çalışır.

İndirilen ve kaydedilen dosyalar, `--save=KLASÖR` verilmedikçe veya `ITU_DOWNLOAD_DIR` ayarlanmadıkça İndirilenler
klasörünüze gider (örn. `C:\Users\siz\Downloads`). Var olan dosyaların üzerine yazılmaz
(`dosya (1).pdf`). Yazdırılan yol, bağlantıları destekleyen terminallerde (Windows Terminal, VS Code, iTerm2, çoğu
Linux terminali) tıklanabilir bir bağlantıdır.
`register_courses` gerçekten ders ekler/bırakır; dikkatli kullanın.

### Giriş bilgileri nerede saklanır

- Kullanıcı adı: kullanıcı yapılandırma klasöründeki `config.json` (`platformdirs`; Windows'ta örn. `%LOCALAPPDATA%\itu-sdk`).
- Şifre: işletim sisteminin anahtarlığı (Windows Kimlik Bilgileri Yöneticisi, macOS Anahtar Zinciri, Secret Service). Hiçbir zaman dosyaya yazılmaz.
- Oturum çerezleri ve Kepler token'ı: kullanıcı önbellek klasöründeki `session.json`; böylece her komutta yeniden giriş yapılmaz.
- `ITU_USERNAME` / `ITU_PASSWORD` ortam değişkenleri kayıtlı girişin yerine geçer (CI veya anahtarlığı olmayan sunucular için).
- `ITU_SDK_HOME` iki dosyayı da tek bir klasöre koyar.

### Bölüm mü değiştirdiniz? Birden fazla kimlik

Hesabınızda birden fazla öğrenci kaydı varsa (yatay geçiş, çift anadal), Kepler girişten sonra hangi kimlikle
devam edileceğini sorar (Kimlik Seçim). `itu login` ve gezgin listeyi gösterip sorar; seçim kaydedilir.
Sonradan `itu identity <öğrenci-no>` ile değiştirebilir, `itu identity` ile listeyi görebilirsiniz.
`ITU_STUDENT_NO` ortam değişkeni kaydı geçersiz kılar. Python'da: `ItuSDK(kullanici, sifre, student_no="...")` ya da
`choose_identity=lambda identities: ...`. Seçim yapılmamışsa giriş `IdentityChoiceRequired` hatası verir
(`.identities` seçenekleri listeler; `--json` ile `"error": "identity_choice_required"` olarak yazdırılır).

## Python

```python
from itu_sdk import ItuSDK

sdk = ItuSDK("kullanici_adi", "sifre")
sdk.kepler.get_personal_info()
sdk.kepler.get_letter_grades(sdk.kepler.current_semester_id())
sdk.ninova.get_all_assignments()
sdk.helper.search_courses("robot")
```

`itu login` yaptıktan sonra (veya ortam değişkenleri ayarlıysa) modül düzeyinde kısayollar kullanılabilir:

```python
import itu_sdk

itu_sdk.kepler.get_weekly_schedule(itu_sdk.kepler.current_semester_id())
itu_sdk.ninova.get_grades("BLG 101E")
itu_sdk.helper.lesson("21345")          # ITU Helper giriş gerektirmez

itu_sdk.login("kullanici_adi", "sifre") # `itu login` ile aynı
ItuSDK.from_saved()                     # kayıtlı girişle bir istemci
```

Hatalar: `ITULoginError`, `KeplerAPIError` (`status_code`, `body`), `NinovaAPIError`, `NotLoggedInError`; hepsi `ItuError`'dan türer.

`from itu_sdk import registry` tüm metotları parametreleriyle listeler; komut satırı aracı, gezgin ve ajan becerisi buradan üretilir.

## Yapay zekâ ajanları (Claude, GPT/Codex, Gemini)

Paket bir [Agent Skill](https://agentskills.io) (`SKILL.md` + her servis için metot referansları) içerir. Bu beceri
ajana `itu` komutunu nasıl kullanacağını öğretir: girişi kontrol etmek, metotları `--json` ile çağırmak,
ID'leri bulmak, Türkçe alan adlarını anlamak ve veri değiştiren her işlemden önce onay istemek.

Beceri İngilizce yazılmıştır, ancak ajanlar Türkçe sorulara Türkçe cevap verir; "Bu dönemki notlarım ne?" gibi
sorular doğrudan çalışır.

```bash
itu login                                  # şifrenizi ajan hiçbir zaman görmez
itu skills install                         # Claude Code, Codex ve Gemini CLI (kullanıcı düzeyi)
itu skills install --target claude         # ~/.claude/skills/itu-sdk
itu skills install --target codex          # ~/.agents/skills/itu-sdk
itu skills install --target gemini         # ~/.gemini/skills/itu-sdk
itu skills install --project               # yalnızca mevcut proje klasörüne
itu skills install --target ./bir/klasor   # başka bir yere
itu skills path                            # paketle gelen becerinin yeri
```

- **Claude Code**: `~/.claude/skills` klasöründen otomatik yüklenir. **Claude.ai / Claude Desktop**: `itu skills path` ile gösterilen klasörü zip'leyip Ayarlar → Yetenekler → Beceriler (Settings → Capabilities → Skills) altından yükleyin (ajanın `itu` kurulu bir kabuğa erişimi olmalıdır).
- **OpenAI Codex**: `~/.agents/skills` klasöründen yüklenir.
- **Gemini CLI**: `~/.gemini/skills` klasöründen yüklenir (becerilerin ayarlardan etkinleştirilmesi gerekebilir).
- **Kendi ajan döngünüz**: `SKILL.md`'yi sistem istemine koyun ve modele bir kabuk aracı verin ya da Python SDK'sını
  doğrudan çağırın; `itu list --json` tüm metotların ve parametrelerin makine tarafından okunabilir kataloğunu verir.

Beceriyi kurduktan sonra ajanınıza normal şekilde sorun, örneğin:

- "Final sınavlarım ne zaman?"
- "Bu hafta teslim edilecek Ninova ödevlerim hangileri?"
- "BLG 101E vizesinden kaç aldım?"
- "Salı öğleden sonra boş kontenjanı olan BLG derslerini bul."

## Geliştirme

```bash
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux'ta: source .venv/bin/activate
pip install -e ".[dev]"
pytest
python scripts/gen_skills.py                        # bir metot ekledikten veya değiştirdikten sonra
```

Metot eklemek: metodu site istemcisine yazın ve `@endpoint("Grup adı")` ile işaretleyin
(veri değiştiriyorsa `write=True`). Böylece `itu list`'te, gezginde ve beceri referanslarında görünür.
Site eklemek: `SiteClient`'tan türetin (bkz. `src/itu_sdk/sites/`), `client.py` içindeki `SITES`'e ve
`registry.py` içindeki `SERVICES`'e ekleyin.

Tersine mühendislik notları [docs/](https://github.com/AtaTrkgl/itu-sdk/tree/main/docs) klasöründedir: giriş akışı, Kepler uç nokta kataloğu ve Ninova sayfa haritası (İngilizce).

## Lisans

MIT
