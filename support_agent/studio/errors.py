"""Small HTTP-facing exceptions shared by AI Agent Studio modules."""

from __future__ import annotations

from fastapi import HTTPException


class StudioNotFoundError(HTTPException):
    """A Studio resource is unknown or owned by a different caller."""

    def __init__(self, detail: str = "Studio resource not found.") -> None:
        super().__init__(status_code=404, detail=detail)


class StudioRequestError(HTTPException):
    """A Studio request failed validation."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=422, detail=detail)


class StudioBackendError(HTTPException):
    """An underlying retrieval/backend operation failed safely."""

    def __init__(self, detail: str = "Studio backend operation failed.") -> None:
        super().__init__(status_code=502, detail=detail)
