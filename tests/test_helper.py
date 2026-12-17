import pytest

from itu_sdk.itu_helper import ItuHelper, parse_course_plans, parse_requirements

FILES = {
    "courses.psv": "\n".join([
        "MAT 103E|Mathematics I|English|4|6|Yok|Yok|desc",
        "MAT 103|Matematik I|Türkçe|4|6|Yok|Yok|desc",
        "FIZ 101|Fizik I|Türkçe|3|5|Yok|Yok|desc",
        "YZV 104E|Intro|English|3|5|(MAT 103 MIN DDveya MAT 103E MIN DD)ve FIZ 101 MIN DD|Yok|desc",
    ]),
    "lessons.psv": "",
    "building_codes.psv": "BBB|Bilgisayar ve Bilişim Binası|\nEEB|Elektrik Elektronik Fakültesi|Ayazağa",
    "programme_codes.psv": "YZVE|Yapay Zeka ve Veri Mühendisliği (İngilizce) Lisans|Bilgisayar ve Bilişim Fakültesi|LS\n"
                           "BLG|Bilgisayar Mühendisliği Lisans|Bilgisayar ve Bilişim Fakültesi|LS",
    "course_plans.txt": "\n".join([
        "# Bilgisayar ve Bilişim Fakültesi",
        "## Yapay Zeka ve Veri Mühendisliği (İngilizce) Lisans",
        "### 2021-2022 / Güz Dönemi Öncesi",
        "MAT 103E=FIZ 101",
        "### 2024-2025 / Güz Dönemi Sonrası",
        "MAT 103E=[ITB Elective I*(ITB 101|ITB 102)]",
        "YZV 104E",
        "",
        "## Bilgisayar Mühendisliği Lisans",
        "### 2020",
        "MAT 103",
    ]),
}


@pytest.fixture
def helper(monkeypatch):
    h = ItuHelper()
    monkeypatch.setattr(h, "_text", lambda name: FILES[name])
    return h


@pytest.mark.parametrize("query", ["BBB", "bbb", "Bilgisayar", "bilgisayar ve bilisim"])
def test_building_by_code_or_name(helper, query):
    assert helper.building(query).code == "BBB"


@pytest.mark.parametrize("query", ["YZVE", "YZVE_LS", "Yapay Zeka", "yapay zeka ve veri"])
def test_programme_by_code_or_name(helper, query):
    assert helper.programme(query).code == "YZVE"


def test_search_ranks_exact_code_first(helper):
    assert [b.code for b in helper.search_buildings("bbb")] == ["BBB"]
    assert helper.search_programmes("bilgisayar")[0].code in ("BLG", "YZVE")


def test_parse_requirements():
    groups, note = parse_requirements("(MAT 103 MIN DDveya MAT 103E MIN DD)ve FIZ 101 MIN DD")
    assert groups == [[("MAT 103", "DD"), ("MAT 103E", "DD")], [("FIZ 101", "DD")]] and note is None
    assert parse_requirements("Yok") == ([], None)
    assert parse_requirements("(IEB 322e MIN DDveya IEB 322E MIN DD)")[0] == [[("IEB 322E", "DD")]]


def test_prerequisites_and_required_for(helper):
    pre = helper.prerequisites("yzv104e")
    assert [[r["code"] for r in g] for g in pre["all_of"]] == [["MAT 103", "MAT 103E"], ["FIZ 101"]]
    assert pre["all_of"][0][1]["title"] == "Mathematics I"
    assert helper.required_for("MAT 103E") == [{"code": "YZV 104E", "title": "Intro"}]
    assert helper.prerequisites("MAT 103")["has_prerequisites"] is False


def test_parse_course_plans():
    plans = parse_course_plans(FILES["course_plans.txt"])
    assert [(p.programme[:4], p.version, len(p.semesters)) for p in plans] == [
        ("Yapa", "2021-2022 / Güz Dönemi Öncesi", 1), ("Yapa", "2024-2025 / Güz Dönemi Sonrası", 2), ("Bilg", "2020", 1)]
    assert plans[1].semesters[0][1] == {"group": "ITB Elective I", "options": ["ITB 101", "ITB 102"]}


def test_course_plan(helper):
    plan = helper.course_plan("YZVE")
    assert plan["version"] == "2024-2025 / Güz Dönemi Sonrası"
    assert plan["semesters"][0]["courses"][0] == {"code": "MAT 103E", "title": "Mathematics I", "credits": 4.0, "ects": 6.0}
    assert plan["semesters"][1]["required_credits"] == 3.0
    assert helper.course_plan("yapay zeka", version="2021")["version"].startswith("2021")
    assert helper.course_plan("Bilgisayar Mühendisliği Lisans")["programme"] == "Bilgisayar Mühendisliği Lisans"
    with pytest.raises(ValueError):
        helper.course_plan("YZVE", version="1999")
