"""Offline OIDC integration tests with a fake, fully local identity provider.

No network is used. The fake transport serves discovery and JWKS documents and
signs ID tokens with a freshly generated RSA key. This exercises the real
authorization-code + PKCE + nonce/state validation, cookie signing, claim
mapping, revocation-by-expiry, and fail-closed behavior.
"""

from __future__ import annotations

import base64
import hashlib
import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from support_agent.platform.oidc import (
    OIDCAuth,
    OIDCError,
    OIDCSettings,
    OIDCStateError,
    OIDCTokenError,
    OIDCTransport,
    verify_jwt,
)
from support_agent.platform.services import build_platform_services
from support_agent.web import AgentRuntime, create_app
from tests.conftest import TEST_ACCESS

ISSUER = "http://localhost:9999"
CLIENT_ID = "nexus-client"
REDIRECT_URI = "http://localhost:9999/auth/callback"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_int(value: int) -> str:
    return _b64url(value.to_bytes((value.bit_length() + 7) // 8, "big"))


class Clock:
    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeIdP(OIDCTransport):
    """Minimal local OpenID Provider used by the tests."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-key"
        self.claims: Dict[str, Any] = {}
        self.nonce = ""
        self.token_error = ""
        self.fail_discovery = False
        self.last_token_request: Dict[str, str] = {}
        self.last_token_headers: Dict[str, str] = {}
        self.discovery_calls = 0
        self.jwks_calls = 0

    def jwk(self) -> Dict[str, Any]:
        numbers = self.key.public_key().public_numbers()
        return {
            "kty": "RSA",
            "kid": self.kid,
            "use": "sig",
            "alg": "RS256",
            "n": _b64url_int(numbers.n),
            "e": _b64url_int(numbers.e),
        }

    def sign(
        self,
        claims: Dict[str, Any],
        *,
        algorithm: str = "RS256",
        kid: Optional[str] = None,
    ) -> str:
        header = {"alg": algorithm, "kid": kid or self.kid, "typ": "JWT"}
        segments = (
            _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
            + "."
            + _b64url(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
        )
        if algorithm == "none":
            return f"{segments}."
        signature = self.key.sign(
            segments.encode("ascii"), padding.PKCS1v15(), hashes.SHA256()
        )
        return f"{segments}.{_b64url(signature)}"

    def get_json(
        self, url: str, *, headers: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        if self.fail_discovery:
            raise OIDCError("identity provider is unavailable")
        if url.endswith("/.well-known/openid-configuration"):
            self.discovery_calls += 1
            return {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/jwks",
                "end_session_endpoint": f"{ISSUER}/logout",
            }
        if url == f"{ISSUER}/jwks":
            self.jwks_calls += 1
            return {"keys": [self.jwk()]}
        raise OIDCError("unexpected discovery URL")

    def post_form(
        self,
        url: str,
        data: Dict[str, str],
        *,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        self.last_token_request = dict(data)
        self.last_token_headers = dict(headers or {})
        if url != f"{ISSUER}/token":
            raise OIDCError("unexpected token URL")
        if self.token_error:
            return {"error": self.token_error}
        claims = dict(self.claims)
        claims.setdefault("nonce", self.nonce)
        return {
            "access_token": "fake-access-token",
            "token_type": "Bearer",
            "id_token": self.sign(claims),
        }


def _settings(**overrides: Any) -> OIDCSettings:
    values: Dict[str, Any] = {
        "issuer": ISSUER,
        "client_id": CLIENT_ID,
        "client_secret": "super-secret",
        "redirect_uri": REDIRECT_URI,
        "session_secret": "s" * 48,
        "allow_http_issuer": True,
        "cookie_secure": False,
        "session_ttl_seconds": 3600,
    }
    values.update(overrides)
    return OIDCSettings(**values)


def _client(
    auth: OIDCAuth,
    *,
    platform: Any = None,
    access_context: Any = None,
    resolver: Any = None,
) -> TestClient:
    runtime = AgentRuntime(
        production_agent=object(),
        model_name="Offline",
        platform=platform,
        access_context=access_context,
    )
    app = create_app(runtime, oidc_auth=auth, access_resolver=resolver)
    return TestClient(app, base_url=ISSUER)


def _claims(
    clock: Clock,
    *,
    tenant: str = "demo",
    roles: Optional[list[str]] = None,
    nonce: str = "",
    subject: str = "alice@example.com",
    **overrides: Any,
) -> Dict[str, Any]:
    now = int(clock.now)
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": subject,
        "iat": now,
        "exp": now + 300,
        "nonce": nonce,
        "tenant_id": tenant,
        "roles": ["employee"] if roles is None else roles,
    }
    claims.update(overrides)
    return claims


def _start_login(client: TestClient, next_path: str = "/dashboard") -> Dict[str, list[str]]:
    response = client.get(
        f"/auth/login?next={urllib.parse.quote(next_path)}",
        follow_redirects=False,
    )
    assert response.status_code == 302
    location = response.headers["location"]
    parsed = urllib.parse.urlsplit(location)
    assert f"{parsed.scheme}://{parsed.netloc}" == ISSUER
    params = urllib.parse.parse_qs(parsed.query)
    assert params["response_type"] == ["code"]
    assert params["client_id"] == [CLIENT_ID]
    assert params["redirect_uri"] == [REDIRECT_URI]
    assert params["code_challenge_method"] == ["S256"]
    assert "openid" in params["scope"][0].split()
    assert params["state"][0]
    assert params["nonce"][0]
    return params


def _complete_login(
    client: TestClient,
    idp: FakeIdP,
    clock: Clock,
    params: Dict[str, list[str]],
    *,
    claims: Optional[Dict[str, Any]] = None,
    state: Optional[str] = None,
    code: str = "one-time-code",
    state_cookie: Optional[str] = None,
) -> Any:
    nonce = params["nonce"][0]
    idp.nonce = nonce
    idp.claims = (
        claims
        if claims is not None
        else _claims(clock, nonce=nonce)
    )
    if state_cookie is not None:
        client.cookies.set(
            "nexus_oidc_state", state_cookie, path="/auth"
        )
    return client.get(
        "/auth/callback",
        params={"code": code, "state": state or params["state"][0]},
        follow_redirects=False,
    )


def test_full_login_sets_a_signed_session_and_maps_claims(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    platform = build_platform_services(db_path=temp_db, discover_mcp=False)
    client = _client(auth, platform=platform)

    assert client.get("/api/auth/config").json() == {
        "enabled": True,
        "mode": "oidc",
        "login_url": "/auth/login",
    }
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/session", json={}).status_code == 401

    params = _start_login(client)
    state_cookie = client.cookies.get("nexus_oidc_state")
    assert state_cookie

    response = _complete_login(client, idp, clock, params)
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    assert client.cookies.get("nexus_session")
    assert not client.cookies.get("nexus_oidc_state")

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body == {
        "authenticated": True,
        "auth": "oidc",
        "tenant_id": "demo",
        "principal_id": "oidc:alice@example.com",
        "acl_tags": ["employee"],
        "is_admin": False,
    }
    assert client.post("/api/session", json={}).status_code == 200

    request = idp.last_token_request
    assert request["grant_type"] == "authorization_code"
    assert request["client_id"] == CLIENT_ID
    assert request["client_secret"] == "super-secret"
    assert request["redirect_uri"] == REDIRECT_URI
    verifier = request["code_verifier"]
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    assert params["code_challenge"] == [challenge]

    events = platform.audit.list(limit=10)
    assert any(event.action == "auth.login" and event.outcome == "success" for event in events)


def test_admin_role_maps_to_both_acl_tags(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(auth)

    params = _start_login(client, "/")
    response = _complete_login(
        client,
        idp,
        clock,
        params,
        claims=_claims(clock, roles=["admin"], nonce=params["nonce"][0]),
    )
    assert response.status_code == 303
    me = client.get("/api/auth/me").json()
    assert me["is_admin"] is True
    assert set(me["acl_tags"]) == {"admin", "employee"}


def test_unknown_roles_and_missing_tenant_fail_closed(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    platform = build_platform_services(db_path=temp_db, discover_mcp=False)
    client = _client(auth, platform=platform)

    params = _start_login(client)
    response = _complete_login(
        client,
        idp,
        clock,
        params,
        claims=_claims(clock, roles=["contractor"], nonce=params["nonce"][0]),
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/?auth_error=")
    assert client.cookies.get("nexus_session") is None
    assert client.get("/api/auth/me").status_code == 401

    params = _start_login(client)
    claims = _claims(clock, nonce=params["nonce"][0])
    claims.pop("tenant_id")
    response = _complete_login(client, idp, clock, params, claims=claims)
    assert response.status_code == 303
    assert client.cookies.get("nexus_session") is None
    assert client.get("/api/auth/me").status_code == 401

    events = platform.audit.list(limit=10)
    assert sum(1 for event in events if event.action == "auth.login") >= 2


def test_state_nonce_audience_expiry_and_signature_failures(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(auth)

    params = _start_login(client)
    state_cookie = client.cookies.get("nexus_oidc_state")
    wrong_state = _complete_login(
        client,
        idp,
        clock,
        params,
        state="not-the-state",
        state_cookie=state_cookie,
    )
    assert wrong_state.status_code == 303
    assert client.cookies.get("nexus_session") is None

    params = _start_login(client)
    wrong_nonce = _complete_login(
        client,
        idp,
        clock,
        params,
        claims=_claims(clock, nonce="wrong-nonce"),
    )
    assert wrong_nonce.status_code == 303
    assert client.cookies.get("nexus_session") is None

    params = _start_login(client)
    wrong_audience = _complete_login(
        client,
        idp,
        clock,
        params,
        claims=_claims(clock, nonce=params["nonce"][0], aud="someone-else"),
    )
    assert wrong_audience.status_code == 303
    assert client.cookies.get("nexus_session") is None

    params = _start_login(client)
    expired = _claims(clock, nonce=params["nonce"][0], exp=int(clock.now) - 120)
    expired_response = _complete_login(client, idp, clock, params, claims=expired)
    assert expired_response.status_code == 303
    assert client.cookies.get("nexus_session") is None

    params = _start_login(client)
    idp.nonce = params["nonce"][0]
    malicious = idp.sign(_claims(clock, nonce=params["nonce"][0]))
    header, payload, signature = malicious.split(".")
    tampered = f"{header}.{payload}.{signature[:-4]}AAAA"
    with pytest.raises(OIDCTokenError):
        verify_jwt(
            tampered,
            jwks={"test-key": idp.key.public_key()},
            audience=CLIENT_ID,
            issuer=ISSUER,
            nonce=params["nonce"][0],
            now=clock.now,
        )
    with pytest.raises(OIDCTokenError):
        verify_jwt(
            idp.sign(_claims(clock, nonce=params["nonce"][0]), algorithm="none"),
            jwks={"test-key": idp.key.public_key()},
            audience=CLIENT_ID,
            issuer=ISSUER,
            nonce=params["nonce"][0],
            now=clock.now,
        )


def test_state_is_single_use_and_session_cookie_is_tamper_evident(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(auth)

    params = _start_login(client)
    state_cookie = client.cookies.get("nexus_oidc_state")
    response = _complete_login(
        client, idp, clock, params, state_cookie=state_cookie
    )
    assert response.status_code == 303
    assert client.cookies.get("nexus_session")

    replay = _complete_login(
        client,
        idp,
        clock,
        params,
        state_cookie=state_cookie,
    )
    assert replay.status_code == 303
    assert replay.headers["location"].startswith("/?auth_error=")
    with pytest.raises(OIDCStateError, match="already used"):
        auth.complete_login(
            code="another-code",
            state=params["state"][0],
            state_cookie=state_cookie,
        )

    session_cookie = client.cookies.get("nexus_session")
    tampered = session_cookie[:-2] + ("AA" if not session_cookie.endswith("AA") else "BB")
    with pytest.raises(Exception):
        auth.read_session(tampered)
    unauthenticated = TestClient(client.app, base_url=ISSUER)
    unauthenticated.cookies.set("nexus_session", tampered)
    assert unauthenticated.get("/api/auth/me").status_code == 401

    clock.now += 3601
    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_the_cookie_and_provider_session_url(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(auth)

    params = _start_login(client)
    assert _complete_login(client, idp, clock, params).status_code == 303
    assert client.get("/api/auth/me").status_code == 200

    response = client.post("/auth/logout")
    assert response.status_code == 200
    body = response.json()
    assert body["logged_out"] is True
    assert body["logout_url"] == f"{ISSUER}/logout?client_id={CLIENT_ID}"
    assert client.cookies.get("nexus_session") is None
    assert client.get("/api/auth/me").status_code == 401

    redirect = client.get("/auth/logout", follow_redirects=False)
    assert redirect.status_code == 303
    assert redirect.headers["location"] == f"{ISSUER}/logout?client_id={CLIENT_ID}"


def test_oidc_enabled_never_falls_back_to_local_access(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(
        auth,
        access_context=TEST_ACCESS,
        resolver=lambda request: TEST_ACCESS,
    )

    assert client.get("/api/health").json()["auth"] == "oidc"
    assert client.post("/api/session", json={}).status_code == 401
    assert (
        client.post("/api/chat", json={"session_id": "s1", "message": "vpn"})
        .status_code
        == 401
    )
    assert client.get("/api/platform/catalog").status_code == 401
    assert client.get("/api/auth/config").json()["mode"] == "oidc"


def test_tenant_isolation_between_oidc_sessions(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(auth)

    params = _start_login(client)
    assert _complete_login(client, idp, clock, params).status_code == 303
    session_id = client.post("/api/session", json={}).json()["session_id"]

    assert client.post("/auth/logout").status_code == 200

    params = _start_login(client)
    response = _complete_login(
        client,
        idp,
        clock,
        params,
        claims=_claims(
            clock, tenant="globex", nonce=params["nonce"][0]
        ),
    )
    assert response.status_code == 303
    reuse = client.post("/api/session", json={"session_id": session_id})
    assert reuse.status_code == 403


def test_discovery_failure_and_provider_error_fail_closed(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    idp.fail_discovery = True
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    platform = build_platform_services(db_path=temp_db, discover_mcp=False)
    client = _client(auth, platform=platform)

    response = client.get("/auth/login", follow_redirects=False)
    assert response.status_code == 503
    assert client.cookies.get("nexus_oidc_state") is None
    assert client.get("/api/auth/me").status_code == 401

    idp.fail_discovery = False
    error = client.get(
        "/auth/callback",
        params={"error": "access_denied"},
        follow_redirects=False,
    )
    assert error.status_code == 303
    assert error.headers["location"].startswith("/?auth_error=provider_")
    assert client.cookies.get("nexus_session") is None


def test_callback_rejects_token_endpoint_errors(temp_db: Path) -> None:
    clock = Clock()
    idp = FakeIdP()
    idp.token_error = "invalid_grant"
    auth = OIDCAuth(_settings(), transport=idp, clock=clock)
    client = _client(auth)

    params = _start_login(client)
    response = _complete_login(client, idp, clock, params)
    assert response.status_code == 303
    assert client.cookies.get("nexus_session") is None
