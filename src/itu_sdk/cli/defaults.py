"""Values the CLI fills in when a Kepler ID parameter is left out."""

from __future__ import annotations

from typing import Any

from itu_sdk.errors import KeplerAPIError
from itu_sdk.sites.kepler import KeplerAPI

AUTO_PARAMS = {
    "semester_id": "the current semester (newest akademikDonemId from get_semesters)",
    "program_id": "your first program (ogrenciProgramId from get_programs)",
    "calendar_type_id": "the first calendar type (takvimTipiId from get_academic_calendar_types)",
}


class Defaults:
    """Looks each default up once per process."""

    def __init__(self, kepler: KeplerAPI) -> None:
        self.kepler = kepler
        self._cache: dict[str, Any] = {}

    def get(self, param: str) -> Any:
        if param not in AUTO_PARAMS:
            return None
        if param not in self._cache:
            try:
                self._cache[param] = self._lookup(param)
            except KeplerAPIError:
                self._cache[param] = None
        return self._cache[param]

    def _lookup(self, param: str) -> Any:
        if param == "semester_id":
            return self.kepler.current_semester_id()
        if param == "program_id":
            programs = self.kepler.get_programs().get("ogrenciProgramBilgiListesi") or []
            return programs[0]["ogrenciProgramId"] if programs else None
        if param == "calendar_type_id":
            types = self.kepler.get_academic_calendar_types().get("akademikTakvimTipiList") or []
            return types[0]["takvimTipiId"] if types else None
        return None
