from urllib.parse import parse_qs

import pytest
import responses
from bs4 import BeautifulSoup

from itu_sdk import ItuSDK
from itu_sdk.errors import YardimAPIError
from itu_sdk.sites.yardim import _faq_list, _message, _ticket_rows

BASE = "https://yardim.itu.edu.tr"

SEARCH = """<html><body>
<div class="panel panel-custom"><div class="panel-body">
<span class="pull-right"><a href="sss.aspx?id=35dfad7a-cbc3&amp;s=staj"><i></i></a></span>
<h3 class="text-info">Öğrenci belgesi nasıl alınır?</h3>
<div class="col-lg-11"><div class="row">Portal üzerinden   alabilirsiniz.</div></div></div>
<div class="panel-footer"><span>Birim:</span><a href="birim.aspx?birim=2">Öğrenci İşleri Daire Başkanlığı</a></div></div>
</body></html>"""

TICKETS = """<form action="./Biletlerim.aspx"><input type="hidden" name="__VIEWSTATE" value="v"/>
<table class="table table-bordered"><thead><tr><th>Bilet No</th><th>Soru</th><th>Durumu</th>
<th>Son İşlem Tarihi</th><th>Bilet Tarihi</th></tr></thead><tbody>
<tr><td><a href="bilet.aspx?id=906563">906563</a></td><td><a>Seçmeli dersler</a></td><td>Arşiv</td>
<td>09/22/2025 10:49:58</td><td>09/20/2025 12:05:17</td></tr></tbody></table></form>"""

TICKET = """<html><body><form method="post" action="./itubilet.aspx?id=1075220">
<input type="hidden" name="__VIEWSTATE" value="vs"/><input type="hidden" name="__EVENTVALIDATION" value="ev"/>
<h1 class="text-info">Öğrenci Belgesi</h1>
<table><tr><th>Yardım Bileti Bilgileri</th></tr><tr><td>Bilet No</td><td>1075220</td></tr>
<tr><td>İlgili Birim</td><td>Öğrenci İşleri Daire Başkanlığı</td></tr><tr><td>Durumu</td><td>Yeni</td></tr></table>
<table><thead><tr><th>Yapılan İşlemler</th></tr></thead><tbody>
<tr><td><strong>Ata</strong><br/>@12/18/2026 02:54:55</td><td>Merhaba</td></tr></tbody></table>
<textarea name="ctl00$ctl00$x$CtrlDescription"></textarea><input type="file" name="ctl00$ctl00$x$FileUpload1"/>
<input type="submit" name="ctl00$ctl00$x$btnSubmit" value="Gönder"/></form></body></html>"""

NEW = """<form method="post" action="./biletolustur.aspx?birim=2&amp;kid=22&amp;akid=0">
<input type="hidden" name="__VIEWSTATE" value="vs"/>
<select name="ctl00$p$CtrlTalepKonusuId"><option value="0">Kategori Seçimi</option><option selected value="22">Askerlik</option></select>
<select name="ctl00$p$CtrlTalepAltKonusuId"><option value="0">Alt</option><option value="673">Lisans</option></select>
<input type="text" name="ctl00$p$CtrlTitle"/><textarea name="ctl00$p$CtrlDescription"></textarea>
<input type="file" name="ctl00$p$FileUpload1"/><input type="submit" name="ctl00$p$btnSubmit" value="Yardım Biletini Oluştur"/></form>"""


def sdk():
    s = ItuSDK("ata", "pw")
    s.session._logged_in.add("yardim")
    return s.yardim


def test_faq_list():
    assert _faq_list(BeautifulSoup(SEARCH, "html.parser")) == [{
        "id": "35dfad7a-cbc3", "title": "Öğrenci belgesi nasıl alınır?", "summary": "Portal üzerinden alabilirsiniz.",
        "unit": "Öğrenci İşleri Daire Başkanlığı", "unit_id": 2}]


def test_ticket_rows():
    assert _ticket_rows(BeautifulSoup(TICKETS, "html.parser")) == [{
        "id": 906563, "subject": "Seçmeli dersler", "status": "Arşiv",
        "last_action": "2025-09-22T10:49:58", "created": "2025-09-20T12:05:17"}]


def test_status_message():
    tr = BeautifulSoup("<table><tr><td><strong>Kapandı</strong></td><td>Yardım bileti Öğrenci İşleri birimi "
                       "tarafından @09/22/2025 10:49:58 tarihinde Kapandı.</td></tr></table>", "html.parser").tr
    assert _message(tr) == {"type": "status", "status": "Kapandı", "by": "Öğrenci İşleri",
                            "date": "2025-09-22T10:49:58"}


@responses.activate
def test_get_ticket():
    responses.get(f"{BASE}/itubilet.aspx", body=TICKET)
    t = sdk().get_ticket(1075220)
    assert t["status"] == "Yeni" and t["can_reply"] is True
    assert t["messages"] == [{"type": "message", "author": "Ata", "date": "2026-12-18T02:54:55", "text": "Merhaba"}]


@responses.activate
def test_reply_posts_message_without_file():
    responses.get(f"{BASE}/itubilet.aspx", body=TICKET)
    post = responses.post(f"{BASE}/itubilet.aspx", body=TICKET)
    assert sdk().reply_ticket(1075220, "Teşekkürler") == {"id": 1075220, "sent": True}
    sent = parse_qs(post.calls[0].request.body)
    assert sent["ctl00$ctl00$x$CtrlDescription"] == ["Teşekkürler"]
    assert sent["ctl00$ctl00$x$btnSubmit"] == ["Gönder"]
    assert "ctl00$ctl00$x$FileUpload1" not in sent


@responses.activate
def test_create_ticket():
    responses.get(f"{BASE}/biletolustur.aspx", body=NEW)
    post = responses.post(f"{BASE}/biletolustur.aspx", status=200,
                          body="<p>Yardım Biletiniz Oluşturuldu. Bilet numaranız 1075221'dır</p>")
    assert sdk().create_ticket(2, 22, 673, "Başlık", "Soru metni") == {"id": 1075221, "created": True}
    sent = parse_qs(post.calls[0].request.body)
    assert sent["ctl00$p$CtrlTalepAltKonusuId"] == ["673"] and sent["ctl00$p$CtrlTitle"] == ["Başlık"]


@responses.activate
def test_create_ticket_rejects_unknown_subcategory():
    responses.get(f"{BASE}/biletolustur.aspx", body=NEW)
    with pytest.raises(YardimAPIError):
        sdk().create_ticket(2, 22, 999, "Başlık", "Soru")
    assert not [c for c in responses.calls if c.request.method == "POST"]
