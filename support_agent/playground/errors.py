"""HTTP-facing errors for the AI Engineering Playground."""

from __future__ import annotations

from fastapi import HTTPException


class PlaygroundError(HTTPException):
    """Base error with a stable machine-readable code."""

    code = "playground_error"

    def __init__(self, detail: str, *, status_code: int = 400) -> None:
        super().__init__(status_code=status_code, detail=detail)


class PlaygroundNotFoundError(PlaygroundError):
    code = "playground_not_found"

    def __init__(self, detail: str = "Playground resource not found.") -> None:
        super().__init__(detail, status_code=404)


class PlaygroundValidationError(PlaygroundError):
    code = "playground_validation_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail, status_code=422)


class PlaygroundConflictError(PlaygroundError):
    code = "playground_conflict"

    def __init__(self, detail: str) -> None:
        super().__init__(detail, status_code=409)


class PlaygroundUnavailableError(PlaygroundError):
    code = "playground_unavailable"

    def __init__(self, detail: str) -> None:
        super().__init__(detail, status_code=503)
