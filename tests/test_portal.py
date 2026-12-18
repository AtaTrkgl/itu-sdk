import json

import responses
from bs4 import BeautifulSoup

from itu_sdk import ItuSDK
from itu_sdk.sites.portal import _parse_day, page_sections

PAGE = """<html><body><div class="content-wrapper">
<h3>Aktif Abonelikler</h3>
<table><thead><tr><th>Plaka</th><th>Abonelik Tipi</th></tr></thead>
<tbody><tr><td>34 ABC 123</td><td>Öğrenci</td></tr></tbody></table>
<h3>Yurt Bilgileri</h3>
<table><tr><td>Dönem</td><td>2026 Güz</td></tr><tr><td>Yurt :</td><td>Gölet</td></tr></table>
<h3>Boş</h3><table><tr><th>Fakülte</th><th>Durum</th></tr><tr><td colspan="2">Kayıt bulunamadı</td></tr></table>
</div></body></html>"""


def test_page_sections():
    assert page_sections(BeautifulSoup(PAGE, "html.parser")) == [
        {"title": "Aktif Abonelikler", "rows": [{"Plaka": "34 ABC 123", "Abonelik Tipi": "Öğrenci"}]},
        {"title": "Yurt Bilgileri", "fields": {"Dönem": "2026 Güz", "Yurt": "Gölet"}},
        {"title": "Boş", "rows": [{"note": "Kayıt bulunamadı"}]},
    ]


def test_parse_day():
    assert _parse_day("17.12.2026").isoformat() == "2026-12-17"
    assert _parse_day("2026-12-17").isoformat() == "2026-12-17"


@responses.activate
def test_food_menu():
    responses.get(
        "https://portal.itu.edu.tr/apps/default/service/service.aspx/GetFoodMenu2",
        json={"d": {"FoodList": [{"FoodName": "Mercimek Çorbası", "FoodType": "Çorba", "TotalWeight": "114,14",
                                  "FoodSideEffectInformationList": [
                                      {"SideEffectName": "Gluten", "SideEffectNameEN": "Gluten "},
                                      {"SideEffectName": "Gluten", "SideEffectNameEN": "Gluten"}]}],
                    "MenuTotalKcal": "976,84", "StatusCode": 0}},
    )
    sdk = ItuSDK("ata", "pw")
    sdk.session._logged_in.add("portal")
    menu = sdk.portal.get_food_menu(day="2026-12-17", meal="akşam")
    assert menu["meal"] == "dinner" and menu["total_kcal"] == 976.84
    assert menu["foods"][0] == {"name": "Mercimek Çorbası", "type": "Çorba", "weight_g": 114.14,
                                "allergens": ["Gluten"], "allergens_tr": ["Gluten"]}
    query = responses.calls[0].request.params
    assert json.loads(query["ogunKey"]) == "itu-aksam-yemegi-genel" and json.loads(query["date"]) == "17.12.2026"


STAJ = """<html><body><form action="./staj-bilgileri.aspx" method="post">
<input type="hidden" name="__VIEWSTATE" value="vs">
<input type="hidden" name="ctl00$MainContent$hfStajBelgeTuruId" value="">
<input type="hidden" name="ctl00$MainContent$hfStajId" value="">
<input type="submit" name="ctl00$MainContent$btnBelgeIndir" value="indir" style="display:none">
<div class="staj-container" data-object-id="555"><h4>Acme Stajı Genel Bilgileri</h4>
<table><tr><td>SGK</td><td><a class="sgkBelgeIndir" href="javascript:__doPostBack('ctl00$MainContent$rp$ctl00$lbSGKIseGirisBelgesiIndir','')">İndir</a></td></tr>
<tr class="staj-belge-container" data-staj-belge-turu-id="2"><td></td><td>Ek-2 Appendix-2 01.01.2026 10:00 tarihinde yüklediğiniz formu
<a class="aDownloadFormLink" href="#">buradan</a></td>
<td><a class="file-upload-button" data-staj-belge-turu-id="2" href="javascript:__doPostBack('ctl00$MainContent$rp$ctl02$btnTurkceForm','')">Türkçe Form</a></td></tr></table>
<a href="javascript:__doPostBack('ctl00$MainContent$lbBelgeYukle','')">Yükle</a>
</div></form></body></html>"""


def test_internship_documents():
    from itu_sdk.sites.portal import _internship_documents

    docs = _internship_documents(BeautifulSoup(STAJ, "html.parser"))
    assert [(d["kind"], d["target"]) for d in docs] == [
        ("sgk", "ctl00$MainContent$rp$ctl00$lbSGKIseGirisBelgesiIndir"),
        ("uploaded", "uploaded|2|555"),
        ("form", "ctl00$MainContent$rp$ctl02$btnTurkceForm|2|555"),
    ]
    assert docs[1]["uploaded_at"] == "01.01.2026 10:00" and docs[0]["internship"] == "Acme Stajı"


@responses.activate
def test_download_uploaded_document_posts_hidden_fields():
    url = "https://portal.itu.edu.tr/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx"
    responses.get(url, body=STAJ)
    responses.post(url, body=b"%PDF-1.4", headers={"Content-Type": "application/pdf",
                                                    "Content-Disposition": "attachment; filename=rapor.pdf"})
    sdk = ItuSDK("ata", "pw")
    sdk.session._logged_in.add("portal")
    assert sdk.portal.download_internship_document("uploaded|2|555") == ("rapor.pdf", b"%PDF-1.4")
    body = responses.calls[1].request.body
    assert "hfStajBelgeTuruId=2" in body and "hfStajId=555" in body and "btnBelgeIndir=indir" in body
    assert "lbBelgeYukle" not in body


def test_401_error_page_means_session_expired():
    from unittest.mock import Mock

    sdk = ItuSDK("ata", "pw")
    r = Mock(url="https://portal.itu.edu.tr/public/error.aspx?type=401")
    assert sdk.portal.session_expired(r)
