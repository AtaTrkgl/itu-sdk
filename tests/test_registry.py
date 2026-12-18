import inspect

from itu_sdk import registry
from itu_sdk.itu_helper import ItuHelper
from itu_sdk.sites.kepler import KeplerAPI
from itu_sdk.sites.ninova import NinovaAPI
from itu_sdk.sites.portal import PortalAPI
from itu_sdk.sites.yardim import YardimAPI

INTERNAL = {"login", "jwt", "invalidate_jwt", "export_jwt", "load_jwt", "get", "post", "current_semester_id",
            "decode_pdf", "page", "course_path", "login_done", "session_expired", "ensure_logged_in", "url",
            "connect", "course_title", "course_label", "courses", "lessons", "buildings", "programmes", "course_plans"}


def public_methods(cls):
    return {n for n, v in cls.__dict__.items() if not n.startswith("_") and inspect.isfunction(v)} - INTERNAL


def test_every_public_method_is_registered():
    for service, cls in (("kepler", KeplerAPI), ("ninova", NinovaAPI), ("portal", PortalAPI), ("yardim", YardimAPI), ("helper", ItuHelper)):
        assert {m.name for m in registry.services()[service]} == public_methods(cls), service


def test_write_methods():
    writes = {(m.service, m.name) for m in registry.all_methods() if m.write}
    assert writes == {("kepler", "register_courses"), ("kepler", "save_contact"), ("kepler", "delete_contact"),
                      ("yardim", "create_ticket"), ("yardim", "reply_ticket")}


def test_methods_are_documented():
    for m in registry.all_methods():
        assert m.summary, m.name
        assert m.path, m.name
