"""Accounts with several majors: Kepler's /login/SelectIdentity page (made-up data, real page structure)."""

import io
import json

import pytest
import responses
from bs4 import BeautifulSoup

from itu_sdk import IdentityChoiceRequired, ItuSDK
from itu_sdk.auth import store
from itu_sdk.cli.main import main
from itu_sdk.session import parse_identities
from test_login import FORM, LOGIN_PAGE, jwt

SELECT = "https://obs.itu.edu.tr/login/SelectIdentity?returnURL=%2Fogrenci%2F"


def card(programme, no, status, uid):
    return f"""<div class="card identity-card mx-3 mb-4"><div class="card-body d-flex">
<table><tr><th>Seviye:</th><td>Lisans</td></tr><tr><th>Bölüm:</th><td>{programme}</td></tr>
<tr><th>Öğrenci No:</th><td>{no}</td></tr><tr><th>Durum:</th><td>{status}</td></tr></table>
<a class="stretched-link" href="/login/SetIdentity?id={uid}&amp;returnURL=%2Fogrenci%2F&amp;yetkiAnahtari=ogrenci&amp;ogrNo={no}"></a>
</div></div>"""


PAGE = f"""<html><head><title>OBS - Kimlik Seçim</title></head><body><div class="identity-list">
{card("Endüstri Mühendisliği (Ing.)", "070000001", "Aktif", "aaa")}
{card("Makine Mühendisliği (Ing.)", "040000002", "Transfer-Merkezi.Y.aynı ünv.", "bbb")}
</div></body></html>"""


def test_parse_identities():
    ids = parse_identities(BeautifulSoup(PAGE, "html.parser"), SELECT)
    assert [(i.student_no, i.programme, i.level, i.active, i.role) for i in ids] == [
        ("070000001", "Endüstri Mühendisliği (Ing.)", "Lisans", True, "ogrenci"),
        ("040000002", "Makine Mühendisliği (Ing.)", "Lisans", False, "ogrenci"),
    ]
    assert ids[1].href.startswith("https://obs.itu.edu.tr/login/SetIdentity?id=bbb")


def mock_login():
    responses.get("https://obs.itu.edu.tr/ogrenci/", status=302, headers={"Location": LOGIN_PAGE})
    responses.get(LOGIN_PAGE, body=FORM.format(error=""))
    responses.post(LOGIN_PAGE, status=302, headers={"Location": SELECT})
    responses.get(SELECT, body=PAGE)
    responses.get("https://obs.itu.edu.tr/login/SetIdentity", status=302,
                  headers={"Location": "https://obs.itu.edu.tr/ogrenci/home"})
    responses.get("https://obs.itu.edu.tr/ogrenci/home", body="ok")
    responses.get("https://obs.itu.edu.tr/ogrenci/auth/jwt", body=jwt())


def set_identity_calls():
    return [c.request.url for c in responses.calls if "SetIdentity" in c.request.url]


@responses.activate
def test_without_a_choice_login_asks():
    mock_login()
    with pytest.raises(IdentityChoiceRequired) as e:
        ItuSDK("ata", "pw").kepler.login()
    assert [i.student_no for i in e.value.identities] == ["070000001", "040000002"]
    assert "Endüstri" in str(e.value) and "itu identity" in str(e.value)
    assert not set_identity_calls()


@responses.activate
def test_student_no_picks_the_identity():
    mock_login()
    sdk = ItuSDK("ata", "pw", student_no="040000002")
    sdk.kepler.login()
    assert sdk.session.identity.programme == "Makine Mühendisliği (Ing.)"
    assert "ogrNo=040000002" in set_identity_calls()[0]
    assert sdk.export_state()["student_no"] == "040000002"


@responses.activate
def test_unknown_student_no_is_an_error():
    mock_login()
    with pytest.raises(IdentityChoiceRequired, match="999"):
        ItuSDK("ata", "pw", student_no="999").kepler.login()


@responses.activate
def test_chooser_callback():
    mock_login()
    sdk = ItuSDK("ata", "pw", choose_identity=lambda ids: next(i for i in ids if i.active))
    sdk.kepler.login()
    assert sdk.student_no == "070000001"


def test_cached_session_of_another_identity_is_ignored():
    state = ItuSDK("ata", "pw", student_no="070000001").export_state()
    assert ItuSDK("ata", "pw", student_no="070000001").load_state(state)
    assert not ItuSDK("ata", "pw", student_no="040000002").load_state(state)


@responses.activate
def test_cli_json_reports_choices(fake_keyring, capsys):
    mock_login()
    assert main(["login", "ata", "pw", "--json"]) == 3
    error = json.loads(capsys.readouterr().err)
    assert error["error"] == "identity_choice_required"
    assert [i["student_no"] for i in error["identities"]] == ["070000001", "040000002"]
    assert "itu identity" in error["fix"]


@responses.activate
def test_cli_login_with_student_no_then_identity_command(fake_keyring, capsys):
    mock_login()
    assert main(["login", "ata", "pw", "--student-no", "070000001", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["student_no"] == "070000001"
    assert store.saved_student_no() == "070000001"
    assert [d["student_no"] for d in store.saved_identities()] == ["070000001", "040000002"]

    assert main(["identity", "2", "--json"]) == 0        # the list number works too
    assert json.loads(capsys.readouterr().out)["student_no"] == "040000002"
    assert store.saved_student_no() == "040000002"
    assert not store.session_file().exists()             # the old identity's cookies are dropped
    assert main(["identity", "123", "--json"]) == 2      # not one of the account's identities
    assert main(["identity", "--clear", "--json"]) == 0
    assert store.saved_student_no() is None


def test_interactive_prompt(monkeypatch):
    from rich.console import Console

    from itu_sdk.cli import identity

    ids = parse_identities(BeautifulSoup(PAGE, "html.parser"), SELECT)
    monkeypatch.setattr(identity.Prompt, "ask", lambda *a, **k: k["default"])  # Enter = the active one
    assert identity.ask_identity(Console(file=io.StringIO()), ids) is ids[0]
