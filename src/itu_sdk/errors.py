"""Exceptions raised by itu_sdk."""

from __future__ import annotations

from typing import Any


class ItuError(RuntimeError):
    """Base class for every itu_sdk error."""


class ITULoginError(ItuError):
    """Raised when logging in to an ITU site fails."""


class NotLoggedInError(ItuError):
    """No saved credentials: run `itu login` or set ITU_USERNAME / ITU_PASSWORD."""


class KeplerAPIError(ItuError):
    def __init__(self, message: str, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class NinovaAPIError(ItuError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
