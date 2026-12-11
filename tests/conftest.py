import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep config/session files and credentials out of the real user folders."""
    monkeypatch.setenv("ITU_SDK_HOME", str(tmp_path / "itu-home"))
    monkeypatch.delenv("ITU_USERNAME", raising=False)
    monkeypatch.delenv("ITU_PASSWORD", raising=False)
    return tmp_path / "itu-home"


@pytest.fixture
def fake_keyring(monkeypatch):
    import keyring

    store = {}
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(keyring, "delete_password", lambda s, u: store.pop((s, u), None))
    return store
