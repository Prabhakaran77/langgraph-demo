"""OIDC authorization-code login with signed, fail-closed session cookies.

The module is intentionally dependency-light: JWT signatures are verified with
``cryptography`` (already required by the live provider stack), and the OIDC
discovery/token calls use a small injectable transport.  No anonymous or
demo-identity fallback exists:

* the issuer, client id, redirect URI, and session secret are explicit;
* ID tokens must be signed (``none``/HMAC are rejected), unexpired, issued by
  the configured issuer, and addressed to this client;
* the authorization-code flow uses state + nonce + PKCE (S256);
* tenant and roles are mapped from explicit claims; unknown roles yield no ACL
  tags and therefore fail ``RetrievalAccess`` construction;
* the session cookie is HMAC-signed and carries only the validated access
  context, never raw tokens or claims.

Stateless session cookies are revocable by expiry/logout and are intentionally
documented as such.  A shared revocation store is a deployment follow-up.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from ..rag.access import (
    AccessContextError,
    RetrievalAccess,
    RetrievalConfigurationError,
    ensure_retrieval_access,
)

DEFAULT_ROLE_ACL_MAP: Dict[str, Tuple[str, ...]] = {
    "admin": ("admin", "employee"),
    "employee": ("employee",),
}
SUPPORTED_ALGORITHMS = ("RS256", "RS384", "RS512", "ES256")
MAX_HTTP_BYTES = 1024 * 1024
COOKIE_VERSION = 1


class OIDCError(RuntimeError):
    code = "oidc_error"


class OIDCConfigurationError(RetrievalConfigurationError):
    code = "oidc_configuration_invalid"


class OIDCDiscoveryError(OIDCError):
    code = "oidc_discovery_failed"


class OIDCAuthenticationError(AccessContextError):
    code = "oidc_authentication_failed"


class OIDCTokenError(OIDCAuthenticationError):
    code = "oidc_token_invalid"


class OIDCStateError(OIDCAuthenticationError):
    code = "oidc_state_invalid"


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception as exc:  # noqa: BLE001 - normalize malformed input
        raise OIDCTokenError("invalid base64url data") from exc


def _json_segment(value: str) -> Dict[str, Any]:
    try:
        parsed = json.loads(_b64url_decode(value).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise OIDCTokenError("invalid JWT JSON segment") from exc
    if not isinstance(parsed, Mapping):
        raise OIDCTokenError("JWT segment is not an object")
    return dict(parsed)


def _require_https(url: str, *, allow_http: bool, field_name: str) -> str:
    try:
        parts = urllib.parse.urlsplit(str(url))
    except ValueError as exc:
        raise OIDCConfigurationError(f"{field_name} is not a valid URL") from exc
    scheme = (parts.scheme or "").casefold()
    host = (parts.hostname or "").casefold()
    if scheme == "https":
        return str(url)
    if scheme == "http" and allow_http and host in {"localhost", "127.0.0.1", "::1"}:
        return str(url)
    raise OIDCConfigurationError(
        f"{field_name} must use HTTPS (loopback HTTP only when explicitly allowed)"
    )


def _is_local_url(url: str) -> bool:
    host = (urllib.parse.urlsplit(str(url)).hostname or "").casefold()
    return host in {"localhost", "127.0.0.1", "::1"}


@dataclass(frozen=True)
class OIDCSettings:
    issuer: str
    client_id: str
    redirect_uri: str
    session_secret: str
    client_secret: str = ""
    scopes: Tuple[str, ...] = ("openid", "profile", "email")
    tenant_claim: str = "tenant_id"
    roles_claim: str = "roles"
    role_acl_map: Mapping[str, Tuple[str, ...]] = field(
        default_factory=lambda: dict(DEFAULT_ROLE_ACL_MAP)
    )
    default_role: str = ""
    session_ttl_seconds: int = 3600
    state_ttl_seconds: int = 600
    leeway_seconds: int = 60
    jwks_cache_seconds: int = 300
    discovery_cache_seconds: int = 300
    cookie_name: str = "nexus_session"
    state_cookie_name: str = "nexus_oidc_state"
    cookie_secure: bool = True
    cookie_samesite: str = "lax"
    allow_http_issuer: bool = False
    token_endpoint_auth_method: str = "client_secret_post"
    allowed_algorithms: Tuple[str, ...] = SUPPORTED_ALGORITHMS

    def __post_init__(self) -> None:
        if not str(self.issuer or "").strip():
            raise OIDCConfigurationError("OIDC issuer is required")
        object.__setattr__(self, "issuer", str(self.issuer).rstrip("/"))
        if not str(self.client_id or "").strip():
            raise OIDCConfigurationError("OIDC client_id is required")
        _require_https(
            self.issuer,
            allow_http=self.allow_http_issuer,
            field_name="OIDC issuer",
        )
        _require_https(
            self.redirect_uri,
            allow_http=self.allow_http_issuer,
            field_name="OIDC redirect_uri",
        )
        if len(str(self.session_secret or "")) < 32:
            raise OIDCConfigurationError(
                "NEXUS_SESSION_SECRET must contain at least 32 characters"
            )
        scopes = tuple(str(item).strip() for item in self.scopes if str(item).strip())
        if "openid" not in scopes:
            scopes = ("openid", *scopes)
        object.__setattr__(self, "scopes", scopes)
        if self.token_endpoint_auth_method not in {
            "client_secret_post",
            "client_secret_basic",
            "none",
        }:
            raise OIDCConfigurationError("unsupported token endpoint auth method")
        mapping: Dict[str, Tuple[str, ...]] = {}
        for role, tags in dict(self.role_acl_map).items():
            role_name = str(role).strip()
            if not role_name:
                raise OIDCConfigurationError("role ACL map contains an empty role")
            if isinstance(tags, str):
                tags = (tags,)
            cleaned = tuple(str(tag).strip().casefold() for tag in tags if str(tag).strip())
            if not cleaned:
                raise OIDCConfigurationError(
                    f"role {role_name!r} must map to at least one ACL tag"
                )
            mapping[role_name] = cleaned
        if not mapping:
            raise OIDCConfigurationError("role ACL map must not be empty")
        object.__setattr__(self, "role_acl_map", mapping)
        if self.default_role and self.default_role not in mapping:
            raise OIDCConfigurationError(
                "NEXUS_OIDC_DEFAULT_ROLE must exist in the role ACL map"
            )
        if self.cookie_samesite not in {"lax", "strict", "none"}:
            raise OIDCConfigurationError("cookie_samesite must be lax, strict, or none")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise OIDCConfigurationError("SameSite=None requires a secure cookie")
        algorithms = tuple(str(item) for item in self.allowed_algorithms)
        if not algorithms or any(item not in SUPPORTED_ALGORITHMS for item in algorithms):
            raise OIDCConfigurationError("unsupported JWT algorithm configuration")
        object.__setattr__(self, "allowed_algorithms", algorithms)
        object.__setattr__(
            self, "session_ttl_seconds", max(60, min(86400, int(self.session_ttl_seconds)))
        )
        object.__setattr__(
            self, "state_ttl_seconds", max(60, min(1800, int(self.state_ttl_seconds)))
        )
        object.__setattr__(
            self, "leeway_seconds", max(0, min(300, int(self.leeway_seconds)))
        )
        object.__setattr__(
            self,
            "jwks_cache_seconds",
            max(0, min(86400, int(self.jwks_cache_seconds))),
        )
        object.__setattr__(
            self,
            "discovery_cache_seconds",
            max(0, min(86400, int(self.discovery_cache_seconds))),
        )

    @classmethod
    def from_env(
        cls, environ: Optional[Mapping[str, str]] = None
    ) -> Optional["OIDCSettings"]:
        environ = environ if environ is not None else os.environ
        issuer = str(environ.get("NEXUS_OIDC_ISSUER") or "").strip()
        if not issuer:
            return None
        raw_map = str(environ.get("NEXUS_OIDC_ROLE_ACL_MAP") or "").strip()
        if raw_map:
            try:
                parsed_map = json.loads(raw_map)
            except ValueError as exc:
                raise OIDCConfigurationError(
                    "NEXUS_OIDC_ROLE_ACL_MAP is not valid JSON"
                ) from exc
            if not isinstance(parsed_map, Mapping):
                raise OIDCConfigurationError(
                    "NEXUS_OIDC_ROLE_ACL_MAP must be a JSON object"
                )
            role_map: Mapping[str, Tuple[str, ...]] = {
                str(role): tuple(tags) if isinstance(tags, (list, tuple)) else (str(tags),)
                for role, tags in parsed_map.items()
            }
        else:
            role_map = dict(DEFAULT_ROLE_ACL_MAP)
        scopes = tuple(
            part.strip()
            for part in str(
                environ.get("NEXUS_OIDC_SCOPES") or "openid profile email"
            ).split()
            if part.strip()
        )
        return cls(
            issuer=issuer,
            client_id=str(environ.get("NEXUS_OIDC_CLIENT_ID") or "").strip(),
            client_secret=str(environ.get("NEXUS_OIDC_CLIENT_SECRET") or ""),
            redirect_uri=str(environ.get("NEXUS_OIDC_REDIRECT_URI") or "").strip(),
            session_secret=str(environ.get("NEXUS_SESSION_SECRET") or ""),
            scopes=scopes,
            tenant_claim=str(
                environ.get("NEXUS_OIDC_TENANT_CLAIM") or "tenant_id"
            ).strip(),
            roles_claim=str(
                environ.get("NEXUS_OIDC_ROLES_CLAIM") or "roles"
            ).strip(),
            role_acl_map=role_map,
            default_role=str(environ.get("NEXUS_OIDC_DEFAULT_ROLE") or "").strip(),
            session_ttl_seconds=int(
                environ.get("NEXUS_OIDC_SESSION_TTL_SECONDS") or 3600
            ),
            cookie_secure=str(
                environ.get("NEXUS_OIDC_COOKIE_SECURE", "1")
            ).strip().lower()
            in {"1", "true", "yes", "on"},
            cookie_samesite=str(
                environ.get("NEXUS_OIDC_COOKIE_SAMESITE") or "lax"
            ).strip().lower(),
            allow_http_issuer=str(
                environ.get("NEXUS_OIDC_ALLOW_HTTP") or "0"
            ).strip().lower()
            in {"1", "true", "yes", "on"},
            token_endpoint_auth_method=str(
                environ.get("NEXUS_OIDC_TOKEN_AUTH_METHOD")
                or "client_secret_post"
            ).strip(),
            jwks_cache_seconds=int(
                environ.get("NEXUS_OIDC_JWKS_CACHE_SECONDS") or 300
            ),
        )


class OIDCTransport:
    """Minimal transport interface used by :class:`OIDCAuth`."""

    def get_json(
        self, url: str, *, headers: Optional[Mapping[str, str]] = None
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def post_form(
        self,
        url: str,
        data: Mapping[str, str],
        *,
        headers: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        raise OIDCError("OIDC endpoint redirects are not allowed")


class UrllibOIDCTransport(OIDCTransport):
    def __init__(self, *, timeout_seconds: float = 10.0):
        self.timeout_seconds = max(1.0, min(60.0, float(timeout_seconds)))
        context = __import__("ssl").create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
        )

    def _read(self, request: urllib.request.Request) -> Dict[str, Any]:
        try:
            with self._opener.open(request, timeout=self.timeout_seconds) as response:
                body = response.read(MAX_HTTP_BYTES + 1)
        except urllib.error.HTTPError as exc:
            raise OIDCError(f"OIDC endpoint returned HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise OIDCError("OIDC endpoint is unreachable") from exc
        except OSError as exc:
            raise OIDCError("OIDC endpoint request failed") from exc
        if len(body) > MAX_HTTP_BYTES:
            raise OIDCError("OIDC response exceeds the size limit")
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise OIDCError("OIDC response is not valid JSON") from exc
        if not isinstance(parsed, Mapping):
            raise OIDCError("OIDC response is not a JSON object")
        return dict(parsed)

    def get_json(
        self, url: str, *, headers: Optional[Mapping[str, str]] = None
    ) -> Dict[str, Any]:
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json", **(dict(headers or {}))},
            method="GET",
        )
        return self._read(request)

    def post_form(
        self,
        url: str,
        data: Mapping[str, str],
        *,
        headers: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        body = urllib.parse.urlencode(dict(data)).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                **dict(headers or {}),
            },
            method="POST",
        )
        return self._read(request)


@dataclass(frozen=True)
class OIDCDiscovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    end_session_endpoint: str = ""
    userinfo_endpoint: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": self.authorization_endpoint,
            "token_endpoint": self.token_endpoint,
            "jwks_uri": self.jwks_uri,
            "end_session_endpoint": self.end_session_endpoint,
        }


@dataclass(frozen=True)
class LoginStart:
    authorization_url: str
    state_cookie: str


@dataclass(frozen=True)
class LoginResult:
    access: RetrievalAccess
    session_cookie: str
    next_path: str = "/"


def _public_key_from_jwk(jwk: Mapping[str, Any]) -> Any:
    try:
        from cryptography.hazmat.primitives.asymmetric import ec, rsa
    except ImportError as exc:  # pragma: no cover - deployment dependency
        raise OIDCConfigurationError(
            "cryptography is required for OIDC signature verification"
        ) from exc
    key_type = str(jwk.get("kty") or "")
    if key_type == "RSA":
        n = int.from_bytes(_b64url_decode(str(jwk.get("n") or "")), "big")
        e = int.from_bytes(_b64url_decode(str(jwk.get("e") or "")), "big")
        if n <= 0 or e <= 0:
            raise OIDCTokenError("invalid RSA JWK")
        return rsa.RSAPublicNumbers(e, n).public_key()
    if key_type == "EC":
        crv = str(jwk.get("crv") or "")
        if crv != "P-256":
            raise OIDCConfigurationError(f"unsupported EC curve {crv!r}")
        x = int.from_bytes(_b64url_decode(str(jwk.get("x") or "")), "big")
        y = int.from_bytes(_b64url_decode(str(jwk.get("y") or "")), "big")
        return ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
    raise OIDCConfigurationError(f"unsupported JWK key type {key_type!r}")


def _verify_signature(
    algorithm: str, key: Any, signing_input: bytes, signature: bytes
) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, utils

    try:
        if algorithm == "RS256":
            key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
        elif algorithm == "RS384":
            key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA384())
        elif algorithm == "RS512":
            key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA512())
        elif algorithm == "ES256":
            if len(signature) != 64:
                raise OIDCTokenError("invalid ES256 signature length")
            r = int.from_bytes(signature[:32], "big")
            s = int.from_bytes(signature[32:], "big")
            der = utils.encode_dss_signature(r, s)
            key.verify(der, signing_input, ec.ECDSA(hashes.SHA256()))
        else:
            raise OIDCTokenError(f"unsupported JWT algorithm {algorithm!r}")
    except InvalidSignature as exc:
        raise OIDCTokenError("JWT signature verification failed") from exc


def verify_jwt(
    token: str,
    *,
    jwks: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    audience: str,
    issuer: str,
    nonce: Optional[str] = None,
    allowed_algorithms: Sequence[str] = SUPPORTED_ALGORITHMS,
    leeway_seconds: int = 60,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Verify a compact JWT and return its claims.

    ``jwks`` may be a ``kid -> public key`` mapping or raw JWK mappings.  Only
    asymmetric allowlisted algorithms are accepted.
    """

    if not isinstance(token, str) or token.count(".") != 2:
        raise OIDCTokenError("malformed JWT")
    header_segment, payload_segment, signature_segment = token.split(".")
    header = _json_segment(header_segment)
    claims = _json_segment(payload_segment)
    algorithm = str(header.get("alg") or "")
    if algorithm not in allowed_algorithms or algorithm not in SUPPORTED_ALGORITHMS:
        raise OIDCTokenError("JWT algorithm is not allowed")
    kid = str(header.get("kid") or "")
    parsed_keys = list(jwks.values()) if isinstance(jwks, Mapping) else list(jwks)
    key: Any = None
    if isinstance(jwks, Mapping) and kid and kid in jwks:
        key = jwks[kid]
    elif len(parsed_keys) == 1:
        key = parsed_keys[0]
    else:
        for candidate in parsed_keys:
            if not isinstance(candidate, Mapping):
                continue
            if kid and str(candidate.get("kid") or "") == kid:
                key = _public_key_from_jwk(candidate)
                break
    if key is None:
        raise OIDCTokenError("no matching JWKS key")
    if isinstance(key, Mapping):
        key = _public_key_from_jwk(key)
    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    signature = _b64url_decode(signature_segment)
    _verify_signature(algorithm, key, signing_input, signature)

    current = time.time() if now is None else float(now)
    leeway = max(0, int(leeway_seconds))
    if str(claims.get("iss") or "").rstrip("/") != str(issuer).rstrip("/"):
        raise OIDCTokenError("JWT issuer mismatch")
    audience_claim = claims.get("aud")
    audiences = (
        [str(item) for item in audience_claim]
        if isinstance(audience_claim, (list, tuple))
        else [str(audience_claim or "")]
    )
    if str(audience) not in audiences:
        raise OIDCTokenError("JWT audience mismatch")
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or current > float(exp) + leeway:
        raise OIDCTokenError("JWT is expired")
    iat = claims.get("iat")
    if iat is not None:
        if not isinstance(iat, (int, float)) or float(iat) > current + leeway:
            raise OIDCTokenError("JWT iat is invalid")
    nbf = claims.get("nbf")
    if nbf is not None:
        if not isinstance(nbf, (int, float)) or float(nbf) > current + leeway:
            raise OIDCTokenError("JWT is not valid yet")
    if not str(claims.get("sub") or "").strip():
        raise OIDCTokenError("JWT subject is missing")
    if nonce is not None and not hmac.compare_digest(
        str(claims.get("nonce") or ""), str(nonce)
    ):
        raise OIDCTokenError("JWT nonce mismatch")
    return claims


def _claim(claims: Mapping[str, Any], path: str) -> Any:
    current: Any = claims
    for part in str(path or "").split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _sign_payload(payload: Mapping[str, Any], secret: str) -> str:
    body = _b64url_encode(
        json.dumps(dict(payload), sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    )
    signature = hmac.new(
        str(secret).encode("utf-8"), body.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{body}.{_b64url_encode(signature)}"


def _verify_signed_payload(
    token: str, secret: str, *, now: Optional[float] = None
) -> Dict[str, Any]:
    if not isinstance(token, str) or token.count(".") != 1:
        raise OIDCStateError("invalid signed session token")
    body, signature = token.split(".")
    expected = hmac.new(
        str(secret).encode("utf-8"), body.encode("ascii"), hashlib.sha256
    ).digest()
    try:
        provided = _b64url_decode(signature)
    except OIDCTokenError as exc:
        raise OIDCStateError("invalid session signature") from exc
    if not hmac.compare_digest(expected, provided):
        raise OIDCStateError("invalid session signature")
    try:
        payload = json.loads(_b64url_decode(body).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise OIDCStateError("invalid session payload") from exc
    if not isinstance(payload, Mapping):
        raise OIDCStateError("invalid session payload")
    current = time.time() if now is None else float(now)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or current > float(exp):
        raise OIDCStateError("session expired")
    if int(payload.get("v") or 0) != COOKIE_VERSION:
        raise OIDCStateError("unsupported session version")
    return dict(payload)


class OIDCAuth:
    """Authorization-code login, token verification, and signed sessions."""

    def __init__(
        self,
        settings: OIDCSettings,
        *,
        transport: Optional[OIDCTransport] = None,
        clock: Any = None,
    ):
        self.settings = settings
        self.transport = transport or UrllibOIDCTransport()
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._discovery: Optional[OIDCDiscovery] = None
        self._discovery_at = 0.0
        self._jwks: Dict[str, Any] = {}
        self._jwks_at = 0.0
        self._used_states: Dict[str, float] = {}

    def _now(self) -> float:
        return float(self._clock())

    # -- discovery / JWKS --------------------------------------------------
    def discovery(self) -> OIDCDiscovery:
        now = self._now()
        with self._lock:
            if (
                self._discovery is not None
                and now - self._discovery_at
                < self.settings.discovery_cache_seconds
            ):
                return self._discovery
        url = self.settings.issuer.rstrip("/") + "/.well-known/openid-configuration"
        try:
            payload = self.transport.get_json(url)
        except OIDCError:
            raise
        except Exception as exc:  # pragma: no cover - transport failure
            raise OIDCDiscoveryError("OIDC discovery request failed") from exc
        discovered = str(payload.get("issuer") or "").rstrip("/")
        if discovered != self.settings.issuer.rstrip("/"):
            raise OIDCDiscoveryError("OIDC discovery issuer mismatch")
        try:
            discovery = OIDCDiscovery(
                issuer=discovered,
                authorization_endpoint=_require_https(
                    str(payload.get("authorization_endpoint") or ""),
                    allow_http=self.settings.allow_http_issuer,
                    field_name="authorization_endpoint",
                ),
                token_endpoint=_require_https(
                    str(payload.get("token_endpoint") or ""),
                    allow_http=self.settings.allow_http_issuer,
                    field_name="token_endpoint",
                ),
                jwks_uri=_require_https(
                    str(payload.get("jwks_uri") or ""),
                    allow_http=self.settings.allow_http_issuer,
                    field_name="jwks_uri",
                ),
                end_session_endpoint=str(
                    payload.get("end_session_endpoint") or ""
                ),
                userinfo_endpoint=str(payload.get("userinfo_endpoint") or ""),
            )
        except OIDCConfigurationError as exc:
            raise OIDCDiscoveryError(str(exc)) from exc
        with self._lock:
            self._discovery = discovery
            self._discovery_at = now
        return discovery

    def _fetch_jwks(self) -> Dict[str, Any]:
        discovery = self.discovery()
        payload = self.transport.get_json(discovery.jwks_uri)
        raw_keys = payload.get("keys")
        if not isinstance(raw_keys, list) or not raw_keys:
            raise OIDCDiscoveryError("OIDC JWKS contains no keys")
        keys: Dict[str, Any] = {}
        for index, raw in enumerate(raw_keys):
            if not isinstance(raw, Mapping):
                continue
            if str(raw.get("use") or "sig") != "sig":
                continue
            kid = str(raw.get("kid") or f"key-{index}")
            keys[kid] = _public_key_from_jwk(raw)
        if not keys:
            raise OIDCDiscoveryError("OIDC JWKS contains no signing keys")
        with self._lock:
            self._jwks = keys
            self._jwks_at = self._now()
        return keys

    def jwks(self) -> Dict[str, Any]:
        now = self._now()
        with self._lock:
            if self._jwks and now - self._jwks_at < self.settings.jwks_cache_seconds:
                return dict(self._jwks)
        return self._fetch_jwks()

    def verify_id_token(self, token: str, *, nonce: str) -> Dict[str, Any]:
        jwks = self.jwks()
        try:
            return verify_jwt(
                token,
                jwks=jwks,
                audience=self.settings.client_id,
                issuer=self.settings.issuer,
                nonce=nonce,
                allowed_algorithms=self.settings.allowed_algorithms,
                leeway_seconds=self.settings.leeway_seconds,
                now=self._now(),
            )
        except OIDCTokenError as exc:
            # A key rotation may have happened since the cached JWKS.
            if "no matching JWKS key" not in str(exc):
                raise
            jwks = self._fetch_jwks()
            return verify_jwt(
                token,
                jwks=jwks,
                audience=self.settings.client_id,
                issuer=self.settings.issuer,
                nonce=nonce,
                allowed_algorithms=self.settings.allowed_algorithms,
                leeway_seconds=self.settings.leeway_seconds,
                now=self._now(),
            )

    # -- claim mapping -----------------------------------------------------
    def access_from_claims(self, claims: Mapping[str, Any]) -> RetrievalAccess:
        subject = str(claims.get("sub") or "").strip()
        if not subject:
            raise OIDCTokenError("ID token subject is missing")
        principal_suffix = "".join(
            char if char.isalnum() or char in "._@+-" else "_" for char in subject
        )[:100]
        if not principal_suffix:
            raise OIDCTokenError("ID token subject is unusable")
        tenant = _claim(claims, self.settings.tenant_claim)
        if not isinstance(tenant, str) or not tenant.strip():
            raise OIDCTokenError(
                f"ID token is missing tenant claim {self.settings.tenant_claim!r}"
            )
        raw_roles = _claim(claims, self.settings.roles_claim)
        if isinstance(raw_roles, str):
            roles = [raw_roles]
        elif isinstance(raw_roles, (list, tuple)):
            roles = [str(role) for role in raw_roles if str(role).strip()]
        else:
            roles = []
        if not roles and self.settings.default_role:
            roles = [self.settings.default_role]
        tags: list[str] = []
        for role in roles:
            tags.extend(self.settings.role_acl_map.get(role, ()))
        if not tags:
            raise OIDCTokenError("ID token has no recognized role")
        try:
            return RetrievalAccess(
                tenant_id=tenant.strip(),
                principal_id=f"oidc:{principal_suffix}",
                acl_tags=tuple(dict.fromkeys(tags)),
            )
        except AccessContextError as exc:
            raise OIDCTokenError("ID token tenant/role mapping is invalid") from exc

    # -- cookies -----------------------------------------------------------
    def issue_session(self, access: RetrievalAccess) -> str:
        return _sign_payload(
            {
                "v": COOKIE_VERSION,
                "tenant_id": access.tenant_id,
                "principal_id": access.principal_id,
                "acl_tags": list(access.acl_tags),
                "iat": int(self._now()),
                "exp": int(self._now()) + self.settings.session_ttl_seconds,
            },
            self.settings.session_secret,
        )

    def read_session(self, cookie: str) -> RetrievalAccess:
        try:
            payload = _verify_signed_payload(
                cookie, self.settings.session_secret, now=self._now()
            )
        except OIDCStateError as exc:
            raise OIDCAuthenticationError(str(exc)) from exc
        try:
            return ensure_retrieval_access(
                RetrievalAccess(
                    tenant_id=str(payload.get("tenant_id") or ""),
                    principal_id=str(payload.get("principal_id") or ""),
                    acl_tags=tuple(payload.get("acl_tags") or ()),
                )
            )
        except AccessContextError as exc:
            raise OIDCAuthenticationError("session access context is invalid") from exc

    def resolve_access_from_request(self, request: Any) -> RetrievalAccess:
        cookie = ""
        cookies = getattr(request, "cookies", None)
        if cookies is not None:
            cookie = str(cookies.get(self.settings.cookie_name) or "")
        if not cookie:
            raise OIDCAuthenticationError("OIDC session cookie is missing")
        return self.read_session(cookie)

    def set_session_cookie(self, response: Any, value: str) -> None:
        response.set_cookie(
            self.settings.cookie_name,
            value,
            max_age=self.settings.session_ttl_seconds,
            httponly=True,
            secure=self.settings.cookie_secure,
            samesite=self.settings.cookie_samesite,
            path="/",
        )

    def clear_session_cookie(self, response: Any) -> None:
        response.delete_cookie(
            self.settings.cookie_name,
            path="/",
            secure=self.settings.cookie_secure,
            httponly=True,
            samesite=self.settings.cookie_samesite,
        )

    def set_state_cookie(self, response: Any, value: str) -> None:
        response.set_cookie(
            self.settings.state_cookie_name,
            value,
            max_age=self.settings.state_ttl_seconds,
            httponly=True,
            secure=self.settings.cookie_secure,
            samesite=self.settings.cookie_samesite,
            path="/auth",
        )

    def clear_state_cookie(self, response: Any) -> None:
        response.delete_cookie(
            self.settings.state_cookie_name,
            path="/auth",
            secure=self.settings.cookie_secure,
            httponly=True,
            samesite=self.settings.cookie_samesite,
        )

    # -- authorization-code flow ------------------------------------------
    def begin_login(self, *, next_path: str = "/") -> LoginStart:
        discovery = self.discovery()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = _b64url_encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        )
        safe_next = next_path if _safe_next(next_path) else "/"
        state_cookie = _sign_payload(
            {
                "v": COOKIE_VERSION,
                "state": state,
                "nonce": nonce,
                "verifier": verifier,
                "next": safe_next,
                "exp": int(self._now()) + self.settings.state_ttl_seconds,
            },
            self.settings.session_secret,
        )
        params = {
            "response_type": "code",
            "client_id": self.settings.client_id,
            "redirect_uri": self.settings.redirect_uri,
            "scope": " ".join(self.settings.scopes),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        separator = "&" if "?" in discovery.authorization_endpoint else "?"
        return LoginStart(
            authorization_url=discovery.authorization_endpoint
            + separator
            + urllib.parse.urlencode(params),
            state_cookie=state_cookie,
        )

    def complete_login(
        self, *, code: str, state: str, state_cookie: str
    ) -> LoginResult:
        if not code or not state or not state_cookie:
            raise OIDCStateError("OIDC callback is missing code or state")
        try:
            payload = _verify_signed_payload(
                state_cookie, self.settings.session_secret, now=self._now()
            )
        except OIDCStateError as exc:
            raise OIDCStateError("OIDC state is invalid or expired") from exc
        if not hmac.compare_digest(str(payload.get("state") or ""), str(state)):
            raise OIDCStateError("OIDC state mismatch")
        state_key = str(payload.get("state") or "")
        with self._lock:
            now = self._now()
            self._used_states = {
                key: exp for key, exp in self._used_states.items() if exp > now
            }
            if state_key in self._used_states:
                raise OIDCStateError("OIDC state was already used")
            self._used_states[state_key] = float(payload.get("exp") or now)
        discovery = self.discovery()
        data = {
            "grant_type": "authorization_code",
            "code": str(code),
            "redirect_uri": self.settings.redirect_uri,
            "client_id": self.settings.client_id,
            "code_verifier": str(payload.get("verifier") or ""),
        }
        headers: Dict[str, str] = {}
        if self.settings.client_secret:
            if self.settings.token_endpoint_auth_method == "client_secret_basic":
                credentials = base64.b64encode(
                    f"{urllib.parse.quote(self.settings.client_id)}:"
                    f"{urllib.parse.quote(self.settings.client_secret)}".encode()
                ).decode("ascii")
                headers["Authorization"] = f"Basic {credentials}"
            elif self.settings.token_endpoint_auth_method == "client_secret_post":
                data["client_secret"] = self.settings.client_secret
        try:
            token_response = self.transport.post_form(
                discovery.token_endpoint, data, headers=headers
            )
        except OIDCError:
            raise
        except Exception as exc:  # pragma: no cover - transport failure
            raise OIDCAuthenticationError("OIDC token exchange failed") from exc
        if token_response.get("error"):
            raise OIDCAuthenticationError("OIDC token exchange was rejected")
        id_token = str(token_response.get("id_token") or "")
        if not id_token:
            raise OIDCAuthenticationError("OIDC token response has no id_token")
        claims = self.verify_id_token(
            id_token, nonce=str(payload.get("nonce") or "")
        )
        access = self.access_from_claims(claims)
        return LoginResult(
            access=access,
            session_cookie=self.issue_session(access),
            next_path=str(payload.get("next") or "/"),
        )

    def end_session_url(self) -> str:
        try:
            discovery = self.discovery()
        except OIDCError:
            return ""
        if not discovery.end_session_endpoint:
            return ""
        params = {"client_id": self.settings.client_id}
        separator = "&" if "?" in discovery.end_session_endpoint else "?"
        return discovery.end_session_endpoint + separator + urllib.parse.urlencode(params)


def _safe_next(value: str) -> bool:
    value = str(value or "")
    return value.startswith("/") and not value.startswith("//") and len(value) <= 500
