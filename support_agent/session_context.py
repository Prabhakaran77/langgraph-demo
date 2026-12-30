"""Browser-session context shared by NEXUS Studio document stores."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Optional

DEFAULT_SESSION_ID = "default"
STUDIO_SESSION_HEADER = "X-Studio-Session-Id"
STUDIO_MODULE_HEADER = "X-Studio-Module-Id"

_STUDIO_SESSION_ID: ContextVar[str] = ContextVar(
    "studio_session_id", default=DEFAULT_SESSION_ID
)


def normalize_session_id(value: object) -> str:
    text = str(value or "").strip()
    return text[:128] if text else DEFAULT_SESSION_ID


def normalize_module_id(value: object, default: str = "default") -> str:
    text = str(value or "").strip()
    return text[:80] if text else default


def set_studio_session_id(value: object) -> str:
    session_id = normalize_session_id(value)
    _STUDIO_SESSION_ID.set(session_id)
    return session_id


def current_studio_session_id() -> str:
    return normalize_session_id(_STUDIO_SESSION_ID.get())


def scoped_storage_key(
    access_fingerprint: str, session_id: Optional[str] = None
) -> str:
    session = normalize_session_id(
        session_id if session_id is not None else current_studio_session_id()
    )
    return f"{session}:{str(access_fingerprint or '').strip()}"
