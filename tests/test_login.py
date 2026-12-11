import base64
import json
import time

import pytest
import responses

from itu_sdk import ItuSDK, ITULoginError

LOGIN_PAGE = "https://girisv3.itu.edu.tr/Login.aspx?subSessionId=1"
FORM = """<html><body><form method="post" action="./Login.aspx?subSessionId=1">
<input type="hidden" name="__VIEWSTATE" value="vs">
<input type="text" name="ctl00$ContentPlaceHolder1$tbUserName">
<input type="password" name="ctl00$ContentPlaceHolder1$tbPassword">
<input type="submit" name="ctl00$ContentPlaceHolder1$btnLogin" value="Giriş">
<span id="lblHata">{error}</span>
</form></body></html>"""


def jwt():
    payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600, "display_name": "Ata"}).encode()).decode().rstrip("=")
    return f"h.{payload}.s"


@responses.activate
def test_login_and_jwt():
    responses.get("https://obs.itu.edu.tr/ogrenci/", status=302, headers={"Location": LOGIN_PAGE})
    responses.get(LOGIN_PAGE, body=FORM.format(error=""))
    responses.post(LOGIN_PAGE, status=302, headers={"Location": "https://obs.itu.edu.tr/ogrenci/home"})
    responses.get("https://obs.itu.edu.tr/ogrenci/home", body="ok")
    responses.get("https://obs.itu.edu.tr/ogrenci/auth/jwt", body=jwt())
    responses.get("https://obs.itu.edu.tr/api/ogrenci/DonemListesi/", json={"ogrenciDonemListesi": [{"akademikDonemId": 3}, {"akademikDonemId": 7}]})

    sdk = ItuSDK("ata", "pw")
    sdk.kepler.login()
    assert sdk.kepler.claims["display_name"] == "Ata"
    assert sdk.kepler.current_semester_id() == 7

    posted = [c.request for c in responses.calls if c.request.method == "POST"][0]
    assert "tbPassword=pw" in posted.body and "tbUserName=ata" in posted.body
    api = [c.request for c in responses.calls if "DonemListesi" in c.request.url][0]
    assert api.headers["Authorization"].startswith("Bearer h.")


@responses.activate
def test_wrong_password_is_posted_once():
    responses.get("https://obs.itu.edu.tr/ogrenci/", status=302, headers={"Location": LOGIN_PAGE})
    responses.get(LOGIN_PAGE, body=FORM.format(error=""))
    responses.post(LOGIN_PAGE, body=FORM.format(error="Kullanıcı adı veya şifre hatalı"))

    with pytest.raises(ITULoginError, match="hatalı"):
        ItuSDK("ata", "wrong").kepler.login()
    assert sum(c.request.method == "POST" for c in responses.calls) == 1
