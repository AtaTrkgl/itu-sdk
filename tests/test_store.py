import base64
import json
import time

import pytest

from itu_sdk import ItuSDK, NotLoggedInError
from itu_sdk.auth import store


def fake_jwt(exp):
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp, "display_name": "Test"}).encode()).decode().rstrip("=")
    return f"x.{payload}.y"


def test_credentials_roundtrip(fake_keyring):
    with pytest.raises(NotLoggedInError):
        store.load_credentials()
    store.save_credentials("ata", "secret")
    assert store.load_credentials() == ("ata", "secret")
    assert "secret" not in store.config_file().read_text()
    assert store.clear_credentials() == "ata"
    with pytest.raises(NotLoggedInError):
        store.load_credentials()
    assert fake_keyring == {}


def test_env_overrides(monkeypatch, fake_keyring):
    store.save_credentials("ata", "secret")
    monkeypatch.setenv("ITU_USERNAME", "env")
    monkeypatch.setenv("ITU_PASSWORD", "envpass")
    assert store.load_credentials() == ("env", "envpass")


def test_session_roundtrip():
    sdk = ItuSDK("ata", "pw")
    sdk.session.http.cookies.set("ASP.NET_SessionId", "abc", domain="obs.itu.edu.tr", path="/")
    sdk.session._logged_in.add("kepler")
    jwt = fake_jwt(time.time() + 3600)
    sdk.kepler.load_jwt(jwt)
    store.save_session(sdk)

    again = ItuSDK("ata", "pw")
    assert store.load_session(again)
    assert again.session.http.cookies.get("ASP.NET_SessionId", domain="obs.itu.edu.tr") == "abc"
    assert again.session.is_logged_in(again.kepler)
    assert again.kepler.jwt() == jwt  # cached token reused, no network

    other = ItuSDK("someone-else", "pw")
    assert not store.load_session(other)


def test_expired_jwt_is_ignored():
    sdk = ItuSDK("ata", "pw")
    assert not sdk.kepler.load_jwt(fake_jwt(time.time() - 10))
