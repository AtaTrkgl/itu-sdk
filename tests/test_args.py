import pytest

from itu_sdk import registry
from itu_sdk.cli.args import UsageError, missing_required, parse_call


def m(service, name):
    return registry.find(service, name)


@pytest.mark.parametrize("name", ["getPersonalInfo", "get-personal-info", "GET_PERSONAL_INFO", "get_user_info", "getUserInfo"])
def test_method_name_forms(name):
    assert registry.find("kepler", name).name == "get_personal_info"


def test_suggestions():
    assert "get_letter_grades" in registry.suggest("kepler", "get_leter_grades")


def test_positional_and_named():
    assert parse_call(m("kepler", "get_letter_grades"), ["225"]) == {"semester_id": 225}
    assert parse_call(m("kepler", "get_letter_grades"), ["--semester-id", "225"]) == {"semester_id": 225}
    assert parse_call(m("kepler", "get_letter_grades"), ["--semesterId=225"]) == {"semester_id": 225}
    assert parse_call(m("kepler", "get_grade_distribution"), ["225", "21345"]) == {"semester_id": 225, "crn": "21345"}


def test_bool_flags():
    method = m("helper", "search_lessons")
    assert parse_call(method, ["--available-only"])["available_only"] is True
    assert parse_call(m("ninova", "get_files"), ["BLG 101E", "--no-class-files"]) == {"course": "BLG 101E", "class_files": False}
    assert parse_call(m("kepler", "save_contact"), ["1", "x@y.z", "--primary=yes"])["primary"] is True


def test_lists_and_optional():
    method = m("kepler", "register_courses")
    assert parse_call(method, ["--add", "1,2", "--add", "3"]) == {"add": ["1", "2", "3"]}
    assert parse_call(m("helper", "search_courses"), ["robot", "--limit", "all"]) == {"query": "robot", "limit": None}
    assert parse_call(m("helper", "search_courses"), ["--min-credits", "3,5"]) == {"min_credits": 3.5}


def test_errors():
    with pytest.raises(UsageError):
        parse_call(m("kepler", "get_letter_grades"), ["abc"])
    with pytest.raises(UsageError):
        parse_call(m("kepler", "get_letter_grades"), ["--nope", "1"])
    with pytest.raises(UsageError):
        parse_call(m("kepler", "get_personal_info"), ["extra"])


def test_missing_required():
    method = m("kepler", "get_term_grades")
    assert [p.name for p in missing_required(method, {})] == ["class_id"]
