import pytest

from itu_sdk.cli import explorer as explorer_mod
from itu_sdk.cli.explorer import Explorer

TOP = [
    {"name": "VideoLectures", "size": "0 Bayt", "date": "14 Ekim 2026 13:43", "url": "/Sinif/1.2/SinifDosyalari?g10", "is_folder": True},
    {"name": "syllabus.pdf", "size": "120 KB", "date": "1 Ekim 2026", "url": "/Sinif/1.2/SinifDosyalari?g11", "is_folder": False},
]
VIDEOS = [
    {"name": "Week1", "size": "0 Bayt", "date": "", "url": "/Sinif/1.2/SinifDosyalari?g20", "is_folder": True},
    {"name": "lecture1.mp4", "size": "50 MB", "date": "", "url": "/Sinif/1.2/SinifDosyalari?g21", "is_folder": False},
]
WEEK1 = [{"name": "notes.pdf", "size": "1 MB", "date": "", "url": "/Sinif/1.2/SinifDosyalari?g30", "is_folder": False}]


class FakeNinova:
    def __init__(self):
        self.listed = []

    def get_files(self, course, folder=None, class_files=False):
        self.listed.append(folder)
        return {None: TOP, "/Sinif/1.2/SinifDosyalari?g10": VIDEOS, "/Sinif/1.2/SinifDosyalari?g20": WEEK1}[folder]


class FakeSDK:
    def __init__(self):
        self.kepler = object()
        self.ninova = FakeNinova()
        self.helper = object()


@pytest.fixture
def answers(monkeypatch):
    queue = []
    monkeypatch.setattr(explorer_mod.Prompt, "ask", lambda *a, **k: queue.pop(0))
    return queue


def test_open_folder_go_back_and_pick_file(answers):
    ex = Explorer(FakeSDK())
    answers += ["1", "1", "b", "2"]  # into VideoLectures, into Week1, back up, pick lecture1.mp4
    row = ex.browse_files({"path": "/Sinif/1.2"}, class_files=True)
    assert row["name"] == "lecture1.mp4"
    assert ex.ninova.listed == [None, "/Sinif/1.2/SinifDosyalari?g10", "/Sinif/1.2/SinifDosyalari?g20", "/Sinif/1.2/SinifDosyalari?g10"]


def test_back_to_top_and_pick(answers):
    ex = Explorer(FakeSDK())
    answers += ["1", "0", "2"]  # into folder, 0 = back, pick syllabus.pdf
    assert ex.browse_files({"path": "/Sinif/1.2"}, class_files=True)["name"] == "syllabus.pdf"


def test_choose_folder_for_get_files(answers):
    ex = Explorer(FakeSDK())
    answers += ["1", ""]  # open VideoLectures, Enter = list this folder
    assert ex.browse_files({"path": "/Sinif/1.2"}, class_files=True, want="folder") == "/Sinif/1.2/SinifDosyalari?g10"
    answers += [""]       # Enter at the top = top level
    assert ex.browse_files({"path": "/Sinif/1.2"}, class_files=True, want="folder") is None


def test_bad_input_reprompts_and_q_cancels(answers):
    ex = Explorer(FakeSDK())
    answers += ["9", "q"]
    with pytest.raises(ValueError):
        ex.browse_files({"path": "/Sinif/1.2"}, class_files=False)
