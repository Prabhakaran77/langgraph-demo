"""Fail-closed retrieval authorization primitives.

The retrieval layer never authenticates a caller.  A trusted boundary (web
middleware, CLI bootstrap, or a test fixture) constructs :class:`RetrievalAccess`
and passes it through ``RunnableConfig.configurable``.  Every retriever then
applies the same deterministic tenant/ACL policy before content can reach a
prompt, a tool message, a citation, or a log line.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence, Tuple

from langchain_core.runnables import RunnableConfig

RETRIEVAL_POLICY_VERSION = "p0-2.1"

_TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,127}$")
_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,63}$")
_WILDCARD_VALUES = {"*", "all", "any"}


class RetrievalError(RuntimeError):
    """Base class for sanitized retrieval failures."""

    code = "retrieval_error"

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(message or self.code)


class AccessContextError(RetrievalError):
    """The request has no valid authenticated tenant/principal/ACL context."""

    code = "retrieval_access_context_invalid"


class RetrievalAuthorizationError(RetrievalError):
    """A document or request failed tenant/ACL authorization."""

    code = "retrieval_not_authorized"


class RetrievalConfigurationError(RetrievalError):
    """Retrieval configuration is missing or unsafe."""

    code = "retrieval_configuration_invalid"


class RetrievalSchemaError(RetrievalError):
    """The backend schema or returned row shape is invalid."""

    code = "retrieval_schema_invalid"


class RetrievalValidationError(RetrievalError):
    """A request or candidate failed validation."""

    code = "retrieval_validation_failed"


class RetrievalTransientError(RetrievalError):
    """A retryable/fallback-eligible backend failure."""

    code = "retrieval_transient_failure"


class RetrievalTimeoutError(RetrievalTransientError):
    """A timeout, which is a subclass of transient failure."""

    code = "retrieval_timeout"


class RetrievalPermanentError(RetrievalError):
    """A non-retryable backend failure."""

    code = "retrieval_permanent_failure"


class RetrievalProgrammingError(RetrievalError):
    """An unexpected internal/programming failure."""

    code = "retrieval_internal_error"


def _clean(value: Any, field: str, *, max_length: int) -> str:
    if not isinstance(value, str):
        raise AccessContextError(f"{field} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise AccessContextError(f"{field} must not be empty")
    if len(cleaned) > max_length:
        raise AccessContextError(f"{field} is too long")
    if any(ord(char) < 32 or ord(char) == 127 for char in cleaned):
        raise AccessContextError(f"{field} contains control characters")
    return cleaned


def _clean_tenant(value: Any) -> str:
    tenant = _clean(value, "tenant_id", max_length=64)
    if tenant.casefold() in _WILDCARD_VALUES or not _TENANT_RE.fullmatch(tenant):
        raise AccessContextError("tenant_id is malformed")
    return tenant


def _clean_principal(value: Any) -> str:
    principal = _clean(value, "principal_id", max_length=128)
    if principal.casefold() in _WILDCARD_VALUES or not _PRINCIPAL_RE.fullmatch(
        principal
    ):
        raise AccessContextError("principal_id is malformed")
    return principal


def _clean_tag(value: Any) -> str:
    if not isinstance(value, str):
        raise AccessContextError("acl tag must be a string")
    tag = value.strip().casefold()
    if not tag or tag in _WILDCARD_VALUES or not _TAG_RE.fullmatch(tag):
        raise AccessContextError("acl tag is malformed")
    return tag


def _clean_tags(values: Any, field: str) -> Tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise AccessContextError(f"{field} must be a sequence of tags")
    cleaned: list[str] = []
    for value in values:
        cleaned.append(_clean_tag(value))
    if not cleaned:
        raise AccessContextError(f"{field} must contain at least one tag")
    if len(cleaned) > 32:
        raise AccessContextError(f"{field} contains too many tags")
    return tuple(dict.fromkeys(cleaned))


@dataclass(frozen=True)
class RetrievalAccess:
    """Authenticated request identity and access tags.

    Construction is deliberately strict and there is no anonymous/default
    instance.  A caller that cannot supply this value must fail before
    retrieval rather than fall back to a demo identity.
    """

    tenant_id: str
    principal_id: str
    acl_tags: Tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "tenant_id", _clean_tenant(self.tenant_id))
        object.__setattr__(self, "principal_id", _clean_principal(self.principal_id))
        object.__setattr__(self, "acl_tags", _clean_tags(self.acl_tags, "acl_tags"))

    def fingerprint(self) -> str:
        """Return a stable, non-reversible access fingerprint for traces."""

        material = "|".join(
            (
                RETRIEVAL_POLICY_VERSION,
                self.tenant_id,
                self.principal_id,
                ",".join(sorted(self.acl_tags)),
            )
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True)
class DocumentAccess:
    """Authorization metadata attached to a retrieved document/chunk."""

    tenant_id: str
    acl_tags: Tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "tenant_id", _clean_tenant(self.tenant_id))
        object.__setattr__(self, "acl_tags", _clean_tags(self.acl_tags, "acl_tags"))


@dataclass(frozen=True)
class AuthorizationDecision:
    allowed: bool
    reason: str


def authorize_document(
    document: DocumentAccess,
    access: RetrievalAccess,
) -> AuthorizationDecision:
    """Apply the exact tenant/ACL decision used by every backend.

    ACL tags use set-intersection (OR) semantics.  A missing or malformed
    document metadata value is denied; it is never treated as public.
    """

    if not isinstance(access, RetrievalAccess):
        raise AccessContextError("a validated RetrievalAccess is required")
    if not isinstance(document, DocumentAccess):
        return AuthorizationDecision(False, "missing_document_access")
    if document.tenant_id != access.tenant_id:
        return AuthorizationDecision(False, "tenant_mismatch")
    if not document.acl_tags:
        return AuthorizationDecision(False, "missing_document_acl")
    if not set(document.acl_tags).intersection(access.acl_tags):
        return AuthorizationDecision(False, "no_tag_overlap")
    return AuthorizationDecision(True, "allowed")


def ensure_retrieval_access(value: Any) -> RetrievalAccess:
    """Validate a value that should already be a :class:`RetrievalAccess`."""

    if not isinstance(value, RetrievalAccess):
        raise AccessContextError("authenticated retrieval access is required")
    return value


def require_access(config: Optional[RunnableConfig]) -> RetrievalAccess:
    """Extract and validate access from a LangChain run configuration."""

    if not isinstance(config, Mapping):
        raise AccessContextError("retrieval access context is missing")
    configurable = config.get("configurable") or {}
    if not isinstance(configurable, Mapping):
        raise AccessContextError("retrieval access context is malformed")
    return ensure_retrieval_access(configurable.get("access_context"))


def optional_access(config: Optional[RunnableConfig]) -> Optional[RetrievalAccess]:
    """Return validated access, or ``None`` when the config has none."""

    try:
        return require_access(config)
    except AccessContextError:
        return None


def with_access(
    config: Optional[RunnableConfig],
    access: RetrievalAccess,
) -> RunnableConfig:
    """Return a copy of ``config`` with a trusted access context attached."""

    ensure_retrieval_access(access)
    merged: dict[str, Any] = dict(config or {})
    configurable = dict(merged.get("configurable") or {})
    configurable["access_context"] = access
    merged["configurable"] = configurable
    return merged  # type: ignore[return-value]


def ensure_k(value: Any) -> int:
    try:
        k = int(value)
    except (TypeError, ValueError) as exc:
        raise RetrievalValidationError("k must be an integer") from exc
    if not 1 <= k <= 20:
        raise RetrievalValidationError("k must be between 1 and 20")
    return k


def ensure_query(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RetrievalValidationError("query must be a non-empty string")
    return value


_TRANSIENT_TOKENS = (
    "timeout",
    "timed out",
    "temporar",
    "unavailable",
    "connection reset",
    "connection refused",
    "connection aborted",
    "broken pipe",
    "too many connections",
    "pool exhausted",
    "rate limit",
    "429",
    "500",
    "502",
    "503",
    "504",
    "try again",
)
_CONFIGURATION_TOKENS = (
    "not configured",
    "missing configuration",
    "unsupported backend",
    "unsupported provider",
    "api key",
    "database_url",
    "embedding_dim",
    "embedding model",
)
_SCHEMA_TOKENS = (
    "does not exist",
    "undefined table",
    "undefined column",
    "relation",
    "schema",
    "dimension",
    "migration",
)
_VALIDATION_TOKENS = ("invalid", "must be", "expected", "malformed")
_PERMANENT_TOKENS = (
    "permission denied",
    "authentication failed",
    "password authentication",
    "forbidden",
    "not authorized",
)


def classify_backend_exception(
    exc: BaseException,
    *,
    backend: str,
) -> RetrievalError:
    """Convert a backend exception into a sanitized retrieval failure.

    Unknown exceptions become programming failures and therefore never
    trigger fallback.  The original exception is retained as ``__cause__`` for
    local debugging; its text is not copied into the user-facing error.
    """

    if isinstance(exc, RetrievalError):
        return exc
    if isinstance(exc, (TimeoutError,)):
        error = RetrievalTimeoutError(f"retrieval timed out ({backend})")
        error.__cause__ = exc
        return error

    text = f"{type(exc).__name__}: {exc}".casefold()
    if any(token in text for token in _TRANSIENT_TOKENS):
        error = RetrievalTransientError(f"retrieval temporarily unavailable ({backend})")
    elif any(token in text for token in _CONFIGURATION_TOKENS):
        error = RetrievalConfigurationError(f"retrieval is misconfigured ({backend})")
    elif any(token in text for token in _PERMANENT_TOKENS):
        error = RetrievalPermanentError(f"retrieval permission denied ({backend})")
    elif any(token in text for token in _SCHEMA_TOKENS):
        error = RetrievalSchemaError(f"retrieval schema invalid ({backend})")
    elif any(token in text for token in _VALIDATION_TOKENS):
        error = RetrievalValidationError(f"retrieval validation failed ({backend})")
    else:
        error = RetrievalProgrammingError(f"retrieval internal failure ({backend})")
    error.__cause__ = exc
    return error
