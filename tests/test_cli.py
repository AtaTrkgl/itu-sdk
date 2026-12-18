import json
from types import SimpleNamespace

import pytest

import itu_sdk.client
from itu_sdk.cli.main import main


class FakeSite:
    def ensure_logged_in(self):
        pass

    def jwt(self):
        return "jwt"


class FakeKepler(FakeSite):
    def __init__(self):
        self.calls = []

    def current_semester_id(self):
        return 42

    def get_letter_grades(self, semester_id):
        self.calls.append(("get_letter_grades", semester_id))
        return {"sinifHarfNotuResultList": [{"crn": "1", "harfNotu": "AA"}]}

    def get_transcript_en(self):
        return {"belgeAsByteArray": "JVBERi0" * 100}

    def register_courses(self, add=None, drop=None):
        self.calls.append(("register_courses", add, drop))
        return []


class FakeSDK:
    def __init__(self):
        self.kepler = FakeKepler()
        self.saved = 0
        self.session = SimpleNamespace(identities=[], student_no=None)

    def site(self, name):
        return self.kepler

    def save_session(self):
        self.saved += 1


@pytest.fixture
def sdk(monkeypatch):
    fake = FakeSDK()
    monkeypatch.setattr(itu_sdk.client.ItuSDK, "from_saved", classmethod(lambda cls, use_cache=True: fake))
    return fake


def test_call_with_auto_default(sdk, capsys):
    assert main(["kepler", "getLetterGrades", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sinifHarfNotuResultList"][0]["harfNotu"] == "AA"
    assert sdk.kepler.calls == [("get_letter_grades", 42)]
    assert sdk.saved == 1


def test_blobs_are_elided_and_saved(sdk, capsys, tmp_path):
    assert main(["kepler", "get_transcript_en", "--json", "--save", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["belgeAsByteArray"].startswith("<base64 PDF")
    assert len(list(tmp_path.glob("*.pdf"))) == 1


def test_write_needs_yes(sdk, capsys):
    assert main(["kepler", "register_courses", "--add", "12345", "--json"]) == 2
    assert sdk.kepler.calls == []
    assert main(["kepler", "register_courses", "--add", "12345", "--yes", "--json"]) == 0
    assert sdk.kepler.calls == [("register_courses", ["12345"], None)]


def test_not_logged_in(capsys):
    assert main(["kepler", "get_semesters", "--json"]) == 3
    assert json.loads(capsys.readouterr().err)["error"] == "not_logged_in"


def test_unknown_method_suggests(capsys):
    assert main(["kepler", "get_leter_grades", "--json"]) == 2
    assert "get_letter_grades" in capsys.readouterr().err


def test_list_json(capsys):
    assert main(["list", "--json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert set(catalog) == {"kepler", "ninova", "portal", "yardim", "helper"}
    grades = next(m for m in catalog["kepler"] if m["name"] == "get_letter_grades")
    assert grades["params"][0]["auto_default"]


def test_method_help(capsys):
    assert main(["ninova", "get_files", "--help"]) == 0
    assert "--class-files" in capsys.readouterr().out


def test_helper_needs_no_login(monkeypatch, capsys):
    from itu_sdk import itu_helper as helper_mod

    monkeypatch.setattr(helper_mod.ItuHelper, "search_buildings", lambda self, query="": [helper_mod.Building("BBB", "Bilgisayar", "Ayazağa")])
    assert main(["helper", "search_buildings", "bilgisayar", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"code": "BBB", "name": "Bilgisayar", "campus": "Ayazağa"}]


class FakeNinova(FakeSite):
    def download_file(self, url):
        return "Ödev 1: rapor.pdf", b"%PDF-1.4 test"


@pytest.fixture
def ninova_sdk(monkeypatch):
    fake = FakeSDK()
    fake.site = lambda name: FakeNinova()
    monkeypatch.setattr(itu_sdk.client.ItuSDK, "from_saved", classmethod(lambda cls, use_cache=True: fake))
    return fake


def test_download_goes_to_downloads_without_overwriting(ninova_sdk, capsys, tmp_path):
    first = json.loads((main(["ninova", "download_file", "--url", "/x?g1", "--json"]), capsys.readouterr().out)[1])
    second = json.loads((main(["ninova", "download_file", "--url", "/x?g1", "--json"]), capsys.readouterr().out)[1])
    downloads = tmp_path / "downloads"
    assert first["file"] == str((downloads / "Ödev 1_ rapor.pdf").resolve())
    assert second["file"] == str((downloads / "Ödev 1_ rapor (1).pdf").resolve())
    assert (downloads / "Ödev 1_ rapor.pdf").read_bytes() == b"%PDF-1.4 test"


def test_save_without_folder_uses_downloads(sdk, capsys, tmp_path):
    assert main(["kepler", "get_transcript_en", "--save", "--json"]) == 0
    assert len(list((tmp_path / "downloads").glob("kepler_get_transcript_en_*.pdf"))) == 1


def test_file_link_markup(tmp_path):
    from itu_sdk.cli.output import file_link

    path = tmp_path / "a b.pdf"
    markup = file_link(path)
    assert markup.startswith("[link=file:///") and "a%20b.pdf" in markup


def test_banner_only_on_terminals(capsys):
    from rich.console import Console

    from itu_sdk.cli.banner import LOGO, print_banner

    print_banner(Console(file=open(__import__("os").devnull, "w"), force_terminal=False), "0.0.0")
    term = Console(force_terminal=True, width=100, legacy_windows=False)
    with term.capture() as cap:
        print_banner(term, "9.9.9")
    assert "|_____|" in cap.get() and "v9.9.9" in cap.get()
    assert len(LOGO) == 6
    assert main(["--help"]) == 0
    assert "|_____|" not in capsys.readouterr().out  # pytest output isn't a terminal: plain help, no logo
