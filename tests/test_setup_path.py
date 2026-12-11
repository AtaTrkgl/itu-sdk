import os
from pathlib import Path

from itu_sdk import setup_path
from itu_sdk.cli.main import main


def test_append_entry_is_idempotent():
    sep = ";"
    folder = r"C:\Users\x\AppData\Roaming\Python\Python311\Scripts"
    base = r"C:\Windows;C:\Tools"
    once = setup_path.append_entry(base, folder, sep)
    assert once == base + ";" + folder
    if os.name == "nt":  # case/slash differences count as the same folder on Windows
        assert setup_path.append_entry(once.upper(), folder, sep) == once.upper()
    assert setup_path.append_entry(once, folder, sep) == once


def test_ensure_adds_once(monkeypatch, tmp_path):
    added = []
    monkeypatch.setattr(setup_path, "in_virtualenv", lambda: False)
    monkeypatch.setattr(setup_path, "scripts_folder", lambda: tmp_path)
    monkeypatch.setattr(setup_path, "status", lambda: setup_path.PathStatus(tmp_path, bool(added), False))
    monkeypatch.setattr(setup_path, "_add_windows", lambda f: added.append(f) or ["user PATH"])
    monkeypatch.setattr(setup_path, "_add_posix", lambda f: added.append(f) or ["~/.profile"])
    monkeypatch.setenv("PATH", "")

    st, changed = setup_path.ensure_on_path()
    assert st.on_path and changed and added == [tmp_path]
    assert str(tmp_path) in os.environ["PATH"]
    assert setup_path.ensure_on_path()[1] == []  # second run changes nothing


def test_virtualenv_is_never_made_permanent(monkeypatch, tmp_path):
    monkeypatch.setattr(setup_path, "in_virtualenv", lambda: True)
    monkeypatch.setattr(setup_path, "status", lambda: setup_path.PathStatus(tmp_path, False, False))
    monkeypatch.setattr(setup_path, "_add_windows", lambda f: (_ for _ in ()).throw(AssertionError("changed PATH")))
    monkeypatch.setattr(setup_path, "_add_posix", lambda f: (_ for _ in ()).throw(AssertionError("changed PATH")))
    assert setup_path.ensure_on_path()[1] == []


def test_setup_check_reports(capsys):
    assert main(["setup", "--check", "--json"]) in (0, 1)
    assert '"on_path"' in capsys.readouterr().out
