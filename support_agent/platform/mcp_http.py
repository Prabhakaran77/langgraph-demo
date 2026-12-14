"""Secure JSON-RPC/HTTP client and discovery for external MCP servers.

The in-process :class:`~support_agent.platform.tool_registry.MCPServer` is the
canonical tool contract used by NEXUS.  This module adds the network transport
needed to consume *external* MCP servers without weakening that contract:

* JSON-RPC 2.0 over HTTP with optional SSE responses;
* HTTPS by default, loopback HTTP only when explicitly allowed;
* endpoint allowlisting plus DNS/IP SSRF checks;
* bearer tokens loaded from environment variable *names* (never serialized);
* bounded responses, no redirects, no environment proxies;
* timeouts, bounded retries, and a per-endpoint circuit breaker;
* discovery (``initialize`` + ``tools/list`` pagination) and registration of
  remote tools with conservative risk/approval defaults.

Remote tools are registered as ``mcp__<server>__<tool>`` so they can never
shadow a local tool.  Unknown/missing MCP annotations are treated as write
operations that require human approval, which is the fail-closed default.
"""

from __future__ import annotations

import http.client
import ipaddress
import itertools
import json
import os
import re
import socket
import ssl
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .metrics import MCP_CALLS
from .models import ToolSpec
from .tool_registry import ToolRegistry

PROTOCOL_VERSION = "2024-11-05"
MAX_REQUEST_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_TOOLS_PER_SERVER = 200
MAX_TOOL_PAGES = 20
MAX_DESCRIPTION_CHARS = 4000
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
_LOCAL_HOSTNAMES = {"localhost", "localhost.localdomain"}


class MCPError(RuntimeError):
    """Base class for transport/discovery errors."""


class MCPConfigurationError(MCPError):
    code = "mcp_configuration_error"


class MCPTransportError(MCPError):
    code = "mcp_transport_error"


class MCPProtocolError(MCPError):
    code = "mcp_protocol_error"


class MCPAuthError(MCPError):
    code = "mcp_auth_error"


class MCPCircuitOpen(MCPTransportError):
    code = "mcp_circuit_open"


class MCPRemoteError(MCPError):
    code = "mcp_remote_error"

    def __init__(self, message: str, *, rpc_code: int = 0, data: Any = None):
        super().__init__(message)
        self.rpc_code = int(rpc_code or 0)
        self.data = data

    def public(self) -> Dict[str, Any]:
        return {"code": self.rpc_code, "message": str(self)}


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _sanitize_url(url: str) -> str:
    """Strip credentials/query/fragment from a URL for status output."""

    parts = urllib.parse.urlsplit(str(url))
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    path = parts.path or "/"
    return urllib.parse.urlunsplit((parts.scheme, f"{host}{port}", path, "", ""))


def _is_loopback(host: str, addresses: Sequence[str]) -> bool:
    lowered = host.casefold()
    if lowered in _LOCAL_HOSTNAMES or lowered.endswith(".localhost"):
        return True
    try:
        return all(
            ipaddress.ip_address(address).is_loopback for address in addresses
        )
    except ValueError:
        return False


def _resolve_host(host: str, port: int) -> List[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise MCPConfigurationError(
            f"could not resolve MCP endpoint host {host!r}"
        ) from exc
    addresses: List[str] = []
    for info in infos:
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise MCPConfigurationError(f"could not resolve MCP endpoint host {host!r}")
    return addresses


def _validate_endpoint_url(
    url: str,
    *,
    allow_local: bool,
    allowed_hosts: Sequence[str] = (),
) -> Tuple[str, int, List[str]]:
    try:
        parts = urllib.parse.urlsplit(str(url))
    except ValueError as exc:
        raise MCPConfigurationError("invalid MCP endpoint URL") from exc
    scheme = (parts.scheme or "").casefold()
    if scheme not in {"http", "https"}:
        raise MCPConfigurationError("MCP endpoint must use http or https")
    if parts.username or parts.password:
        raise MCPConfigurationError("MCP endpoint URLs must not contain credentials")
    if parts.fragment:
        raise MCPConfigurationError("MCP endpoint URLs must not contain fragments")
    host = (parts.hostname or "").casefold()
    if not host:
        raise MCPConfigurationError("MCP endpoint URL is missing a host")
    try:
        port = int(parts.port or (443 if scheme == "https" else 80))
    except ValueError as exc:
        raise MCPConfigurationError("MCP endpoint URL has an invalid port") from exc
    if port < 1 or port > 65535:
        raise MCPConfigurationError("MCP endpoint URL has an invalid port")
    if allowed_hosts and not _host_allowed(host, allowed_hosts):
        raise MCPConfigurationError(
            f"MCP endpoint host {host!r} is not in the configured allowlist"
        )
    addresses = _resolve_host(host, port)
    local = _is_loopback(host, addresses)
    if local and not allow_local:
        raise MCPConfigurationError(
            "MCP endpoint resolves to a loopback address; set allow_local only "
            "for an explicitly configured development server"
        )
    if scheme == "http" and not (allow_local and local):
        raise MCPConfigurationError(
            "MCP endpoints must use HTTPS; loopback HTTP requires allow_local"
        )
    if local and scheme == "https" and allow_local:
        # Self-signed local certificates are intentionally not trusted: local
        # development should use plain HTTP on loopback or install a trusted
        # certificate. This keeps TLS verification enabled everywhere.
        pass
    if not local:
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if not ip.is_global:
                raise MCPConfigurationError(
                    "MCP endpoint resolves to a non-public address; "
                    "private-network access is not allowed"
                )
    return host, port, addresses


def _host_allowed(host: str, allowed_hosts: Sequence[str]) -> bool:
    host = host.casefold()
    for rule in allowed_hosts:
        candidate = str(rule).strip().casefold()
        if not candidate:
            continue
        if candidate.startswith("*."):
            suffix = candidate[1:]
            if host.endswith(suffix) and host != suffix[1:]:
                return True
        elif host == candidate:
            return True
    return False


@dataclass(frozen=True)
class MCPEndpoint:
    """One configured external MCP server.

    ``token_env`` is the *name* of an environment variable, not a secret.  An
    empty value means the endpoint is unauthenticated, which is only sensible
    on loopback development servers.
    """

    name: str
    url: str
    token_env: str = ""
    auth_header: str = "Authorization"
    auth_scheme: str = "Bearer"
    required_tags: Tuple[str, ...] = ("employee",)
    allow_local: bool = False
    timeout_seconds: float = 10.0
    max_retries: int = 2
    max_tools: int = MAX_TOOLS_PER_SERVER
    enabled: bool = True

    def __post_init__(self) -> None:
        if not _NAME.match(str(self.name or "")):
            raise MCPConfigurationError(f"invalid MCP server name {self.name!r}")
        object.__setattr__(
            self, "name", str(self.name).replace(".", "_").replace("-", "_")[:64]
        )
        parts = urllib.parse.urlsplit(str(self.url))
        scheme = parts.scheme.casefold()
        if scheme not in {"http", "https"}:
            raise MCPConfigurationError("MCP endpoint must use http or https")
        if parts.username or parts.password:
            raise MCPConfigurationError(
                "MCP endpoint URLs must not contain credentials"
            )
        if parts.fragment:
            raise MCPConfigurationError("MCP endpoint URLs must not contain fragments")
        object.__setattr__(self, "token_env", str(self.token_env or "").strip())
        object.__setattr__(self, "auth_header", str(self.auth_header or "Authorization"))
        object.__setattr__(self, "auth_scheme", str(self.auth_scheme or ""))
        tags = tuple(str(tag).strip() for tag in self.required_tags if str(tag).strip())
        object.__setattr__(self, "required_tags", tags or ("employee",))
        object.__setattr__(self, "allow_local", bool(self.allow_local))
        object.__setattr__(self, "timeout_seconds", max(0.5, min(120.0, float(self.timeout_seconds))))
        object.__setattr__(self, "max_retries", max(0, min(5, int(self.max_retries))))
        object.__setattr__(self, "max_tools", max(1, min(1000, int(self.max_tools))))

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "url": _sanitize_url(self.url),
            "configured_auth": bool(self.token_env),
            "required_tags": list(self.required_tags),
            "allow_local": self.allow_local,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "enabled": self.enabled,
        }


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP connection that dials a validated IP instead of re-resolving DNS."""

    def __init__(self, host: str, port: int, *, validated_ip: str, **kwargs: Any):
        super().__init__(host=host, port=port, **kwargs)
        self._validated_ip = validated_ip

    def connect(self) -> None:
        self.sock = self._create_connection(
            (self._validated_ip, self.port), self.timeout, self.source_address
        )


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to an IP while preserving the TLS hostname."""

    def __init__(self, host: str, port: int, *, validated_ip: str, **kwargs: Any):
        super().__init__(host=host, port=port, **kwargs)
        self._validated_ip = validated_ip

    def connect(self) -> None:
        self.sock = self._create_connection(
            (self._validated_ip, self.port), self.timeout, self.source_address
        )
        # ``self.host`` is the configured hostname, never the validated IP, so
        # certificate verification and SNI continue to use the real host.
        self.sock = self._context.wrap_socket(
            self.sock, server_hostname=self.host
        )


class CircuitBreaker:
    """Small monotonic-clock circuit breaker.

    State is intentionally process-local: a crashed/restarted client starts
    closed and revalidates the endpoint.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
        clock: Any = None,
    ):
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self.clock = clock or time.monotonic
        self.failures = 0
        self.opened_at: Optional[float] = None
        self.state = "closed"

    def before_call(self) -> None:
        if self.state != "open":
            return
        opened_at = self.opened_at or 0.0
        if self.clock() - opened_at >= self.cooldown_seconds:
            self.state = "half_open"
            return
        raise MCPCircuitOpen(
            "MCP endpoint circuit is open after repeated failures; "
            "retry after the cooldown"
        )

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = None
        self.state = "closed"

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.state = "open"
            self.opened_at = self.clock()


class MCPHttpClient:
    """Synchronous MCP JSON-RPC client for one external endpoint."""

    def __init__(
        self,
        endpoint: MCPEndpoint,
        *,
        allowed_hosts: Sequence[str] = (),
        auth_token: Optional[str] = None,
        environ: Optional[Mapping[str, str]] = None,
        opener: Any = None,
        clock: Any = None,
        sleep: Any = None,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ):
        self.endpoint = endpoint
        self.allowed_hosts = tuple(str(host) for host in allowed_hosts)
        self._environ = environ if environ is not None else os.environ
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._ids = itertools.count(1)
        self._session_id = ""
        self._server_info: Dict[str, Any] = {}
        self._protocol_version = PROTOCOL_VERSION
        self.breaker = CircuitBreaker(
            failure_threshold=failure_threshold,
            cooldown_seconds=cooldown_seconds,
            clock=self._clock,
        )
        if auth_token is None and endpoint.token_env:
            auth_token = self._environ.get(endpoint.token_env, "")
            if not auth_token:
                raise MCPConfigurationError(
                    f"MCP server {endpoint.name!r} requires environment variable "
                    f"{endpoint.token_env!r}, which is not set"
                )
        self._auth_token = str(auth_token or "")
        (
            self._validated_host,
            self._validated_port,
            self._validated_addresses,
        ) = _validate_endpoint_url(
            endpoint.url,
            allow_local=endpoint.allow_local,
            allowed_hosts=self.allowed_hosts,
        )
        if not self._validated_addresses:  # pragma: no cover - defensive
            raise MCPConfigurationError("MCP endpoint has no validated address")
        self._ssl_context = ssl.create_default_context()
        # Kept for API compatibility with callers/tests that inject an opener.
        # The default transport never re-resolves DNS; it dials the addresses
        # validated above.
        self._opener = opener

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "User-Agent": "nexus-mcp-client/1.0",
            "MCP-Protocol-Version": self._protocol_version,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if self._auth_token:
            value = (
                f"{self.endpoint.auth_scheme} {self._auth_token}"
                if self.endpoint.auth_scheme
                else self._auth_token
            )
            headers[self.endpoint.auth_header] = value
        return headers

    def _next_request(self, method: str, params: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": next(self._ids),
            "method": method,
            "params": dict(params),
        }

    def _send(self, body: bytes) -> Tuple[int, Mapping[str, str], bytes]:
        parts = urllib.parse.urlsplit(self.endpoint.url)
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"
        secure = (parts.scheme or "").casefold() == "https"
        timeout = self.endpoint.timeout_seconds
        last_error: Optional[BaseException] = None
        timed_out = False

        for address in self._validated_addresses:
            connection: Any = None
            try:
                if secure:
                    connection = _PinnedHTTPSConnection(
                        self._validated_host,
                        self._validated_port,
                        validated_ip=address,
                        timeout=timeout,
                        context=self._ssl_context,
                    )
                else:
                    connection = _PinnedHTTPConnection(
                        self._validated_host,
                        self._validated_port,
                        validated_ip=address,
                        timeout=timeout,
                    )
                connection.request(
                    "POST", path, body=body, headers=self._headers()
                )
                response = connection.getresponse()
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                return (
                    int(getattr(response, "status", 200)),
                    dict(response.getheaders()),
                    raw,
                )
            except (socket.timeout, TimeoutError) as exc:
                timed_out = True
                last_error = exc
            except ssl.SSLError as exc:
                raise MCPTransportError(
                    "MCP endpoint TLS verification failed"
                ) from exc
            except OSError as exc:
                last_error = exc
            except http.client.HTTPException as exc:
                raise MCPTransportError(
                    "MCP endpoint returned an invalid HTTP response"
                ) from exc
            finally:
                if connection is not None:
                    connection.close()

        if timed_out:
            raise MCPTransportError("MCP endpoint timed out") from last_error
        raise MCPTransportError("MCP endpoint is unreachable") from last_error

    def _post(self, payload: Mapping[str, Any]) -> Tuple[Dict[str, Any], Mapping[str, str]]:
        try:
            body = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise MCPProtocolError("could not serialize MCP request") from exc
        if len(body) > MAX_REQUEST_BYTES:
            raise MCPProtocolError("MCP request exceeds the size limit")
        expected_id = payload.get("id")
        attempt = 0
        while True:
            self.breaker.before_call()
            try:
                status, headers, raw = self._send(body)
            except MCPProtocolError:
                raise
            except MCPTransportError:
                self.breaker.record_failure()
                if attempt >= self.endpoint.max_retries:
                    raise
                self._backoff(attempt)
                attempt += 1
                continue

            if len(raw) > MAX_RESPONSE_BYTES:
                self.breaker.record_failure()
                raise MCPProtocolError("MCP response exceeds the size limit")
            if status in {401, 403}:
                raise MCPAuthError(
                    f"MCP server {self.endpoint.name!r} rejected authentication"
                )
            if 300 <= status < 400:
                raise MCPProtocolError("MCP endpoint redirects are not allowed")
            if status in _RETRYABLE_STATUS:
                self.breaker.record_failure()
                if attempt >= self.endpoint.max_retries:
                    raise MCPTransportError(
                        f"MCP server {self.endpoint.name!r} returned HTTP {status}"
                    )
                self._backoff(attempt, headers.get("Retry-After"))
                attempt += 1
                continue
            if status < 200 or status >= 300:
                raise MCPTransportError(
                    f"MCP server {self.endpoint.name!r} returned HTTP {status}"
                )

            self.breaker.record_success()
            result, response_id = self._parse_response(
                raw, headers.get("Content-Type", ""), expected_id
            )
            if response_id is not None and expected_id is not None:
                if str(response_id) != str(expected_id):
                    raise MCPProtocolError("MCP response id does not match the request")
            return result, headers

    def _backoff(self, attempt: int, retry_after: Any = None) -> None:
        delay = min(4.0, 0.15 * (2**attempt))
        try:
            hinted = float(str(retry_after)) if retry_after else 0.0
        except (TypeError, ValueError):
            hinted = 0.0
        self._sleep(max(delay, min(10.0, hinted)))

    def _parse_response(
        self,
        raw: bytes,
        content_type: str,
        expected_id: Any,
    ) -> Tuple[Dict[str, Any], Any]:
        if not raw:
            raise MCPProtocolError("empty MCP response")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MCPProtocolError("MCP response is not UTF-8") from exc
        lowered = (content_type or "").casefold()
        if "text/event-stream" in lowered or text.lstrip().startswith(("event:", "data:")):
            candidates: List[Any] = []
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                try:
                    candidates.append(json.loads(data))
                except ValueError as exc:
                    raise MCPProtocolError("invalid JSON in MCP SSE event") from exc
            if not candidates:
                raise MCPProtocolError("MCP SSE response contained no data")
            payload = candidates[-1]
        else:
            try:
                payload = json.loads(text)
            except ValueError as exc:
                raise MCPProtocolError("invalid JSON in MCP response") from exc
        if not isinstance(payload, Mapping):
            raise MCPProtocolError("MCP response must be a JSON object")
        if str(payload.get("jsonrpc") or "") != "2.0":
            raise MCPProtocolError("MCP response is not JSON-RPC 2.0")
        if payload.get("error") is not None:
            error = payload.get("error")
            if isinstance(error, Mapping):
                message = str(error.get("message") or "MCP server error")[:500]
                code = int(error.get("code") or 0)
                data = error.get("data")
            else:
                message = str(error)[:500]
                code = 0
                data = None
            raise MCPRemoteError(message, rpc_code=code, data=data)
        result = payload.get("result")
        if result is None:
            raise MCPProtocolError("MCP response is missing a result")
        return (result if isinstance(result, dict) else {"value": result}), payload.get("id")

    def initialize(self) -> Dict[str, Any]:
        payload = self._next_request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "nexus", "version": "1.0"},
            },
        )
        result, headers = self._post(payload)
        version = str(result.get("protocolVersion") or PROTOCOL_VERSION)
        self._protocol_version = version
        self._session_id = str(
            headers.get("Mcp-Session-Id")
            or headers.get("MCP-Session-Id")
            or result.get("sessionId")
            or ""
        )
        info = result.get("serverInfo")
        self._server_info = dict(info) if isinstance(info, Mapping) else {}
        return result

    def list_tools(self) -> List[Dict[str, Any]]:
        tools: List[Dict[str, Any]] = []
        cursor = ""
        for _page in range(MAX_TOOL_PAGES):
            params: Dict[str, Any] = {"cursor": cursor} if cursor else {}
            payload = self._next_request("tools/list", params)
            result, _headers = self._post(payload)
            page = result.get("tools")
            if not isinstance(page, list):
                raise MCPProtocolError("tools/list did not return a tools array")
            for item in page:
                if not isinstance(item, Mapping):
                    raise MCPProtocolError("tools/list returned a non-object tool")
                tools.append(dict(item))
                if len(tools) > self.endpoint.max_tools:
                    raise MCPProtocolError(
                        f"MCP server {self.endpoint.name!r} exceeded the tool limit"
                    )
            cursor = str(result.get("nextCursor") or "")
            if not cursor:
                break
        if cursor:
            raise MCPProtocolError("MCP tools/list pagination did not terminate")
        return tools

    def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any],
    ) -> Dict[str, Any]:
        if not str(name or "").strip():
            raise MCPProtocolError("MCP tool name is required")
        payload = self._next_request(
            "tools/call",
            {"name": name, "arguments": dict(arguments or {})},
        )
        result, _headers = self._post(payload)
        return result

    def status(self) -> Dict[str, Any]:
        return {
            **self.endpoint.public(),
            "connected": bool(self._server_info),
            "server_info": dict(self._server_info),
            "protocol_version": self._protocol_version,
            "circuit": self.breaker.state,
        }


@dataclass(frozen=True)
class MCPToolInfo:
    server: str
    name: str
    description: str
    input_schema: Mapping[str, Any]
    read_only: bool
    destructive: bool
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def qualified_name(self) -> str:
        safe = re.sub(r"[^A-Za-z0-9_]", "_", f"{self.server}__{self.name}")[:100]
        return f"mcp__{safe}"

    def public(self) -> Dict[str, Any]:
        return {
            "server": self.server,
            "name": self.name,
            "qualified_name": self.qualified_name,
            "description": self.description,
            "input_schema": dict(self.input_schema),
            "read_only": self.read_only,
            "destructive": self.destructive,
            "requires_approval": not self.read_only,
        }


class _RemoteToolHandler:
    def __init__(self, client: MCPHttpClient, tool_name: str):
        self.client = client
        self.tool_name = tool_name

    def __call__(self, args: Mapping[str, Any]) -> Any:
        try:
            result = self.client.call_tool(self.tool_name, args)
        except Exception:
            MCP_CALLS.inc(
                {
                    "server": self.client.endpoint.name,
                    "outcome": "error",
                }
            )
            raise
        if result.get("isError") is True:
            MCP_CALLS.inc(
                {"server": self.client.endpoint.name, "outcome": "remote_error"}
            )
            content = result.get("content")
            raise MCPRemoteError(
                f"remote tool {self.tool_name!r} returned an error",
                data=content,
            )
        if "structuredContent" in result:
            MCP_CALLS.inc(
                {"server": self.client.endpoint.name, "outcome": "success"}
            )
            return result["structuredContent"]
        MCP_CALLS.inc(
            {"server": self.client.endpoint.name, "outcome": "success"}
        )
        return result


class MCPFederation:
    """Discovery, registration, and status for multiple external servers."""

    def __init__(
        self,
        clients: Iterable[MCPHttpClient] = (),
        *,
        audit: Any = None,
    ):
        self.clients: List[MCPHttpClient] = list(clients)
        self.audit = audit
        self.tools: Dict[str, MCPToolInfo] = {}
        self.errors: Dict[str, str] = {}
        self.initialized = False

    @classmethod
    def from_env(
        cls,
        *,
        registry: Optional[ToolRegistry] = None,
        audit: Any = None,
        environ: Optional[Mapping[str, str]] = None,
        allowed_hosts: Optional[Sequence[str]] = None,
    ) -> "MCPFederation":
        environ = environ if environ is not None else os.environ
        endpoints = load_mcp_endpoints(environ)
        hosts = (
            tuple(allowed_hosts)
            if allowed_hosts is not None
            else allowed_hosts_from_env(environ)
        )
        clients: List[MCPHttpClient] = []
        errors: Dict[str, str] = {}
        for endpoint in endpoints:
            if not endpoint.enabled:
                continue
            try:
                clients.append(
                    MCPHttpClient(
                        endpoint,
                        allowed_hosts=hosts,
                        environ=environ,
                    )
                )
            except MCPConfigurationError as exc:
                errors[endpoint.name] = str(exc)
        federation = cls(clients, audit=audit)
        federation.errors.update(errors)
        if clients:
            federation.discover()
            if registry is not None:
                federation.register_tools(registry)
        return federation

    def _audit(
        self,
        *,
        action: str,
        resource: str,
        outcome: str,
        detail: Mapping[str, Any],
    ) -> None:
        if self.audit is None:
            return
        try:
            self.audit.record(
                actor="system:mcp-federation",
                action=action,
                resource=resource,
                outcome=outcome,
                detail=dict(detail),
            )
        except Exception:  # pragma: no cover - audit must not break startup
            pass

    def discover(self) -> Dict[str, MCPToolInfo]:
        tools: Dict[str, MCPToolInfo] = {}
        self.initialized = True
        for client in self.clients:
            name = client.endpoint.name
            try:
                client.initialize()
                remote_tools = client.list_tools()
            except Exception as exc:
                self.errors[name] = f"{type(exc).__name__}: {exc}"
                self._audit(
                    action="mcp.discovery",
                    resource=name,
                    outcome="failed",
                    detail={"error_type": type(exc).__name__},
                )
                continue
            self.errors.pop(name, None)
            seen: set = set()
            for raw in remote_tools:
                item = self._tool_info(client.endpoint.name, raw)
                if item is None:
                    self.errors[name] = "MCP server returned a malformed tool entry"
                    continue
                if item.name in seen or item.qualified_name in tools:
                    self.errors[name] = f"duplicate MCP tool name {item.qualified_name!r}"
                    continue
                seen.add(item.name)
                tools[item.qualified_name] = item
            self._audit(
                action="mcp.discovery",
                resource=name,
                outcome="success",
                detail={"tools": len(seen)},
            )
        self.tools = tools
        return dict(tools)

    @staticmethod
    def _tool_info(server: str, raw: Mapping[str, Any]) -> Optional[MCPToolInfo]:
        name = str(raw.get("name") or "").strip()
        if not name or not _NAME.match(name):
            return None
        annotations = raw.get("annotations")
        annotations = annotations if isinstance(annotations, Mapping) else {}
        read_only = _as_bool(annotations.get("readOnlyHint"), default=False)
        destructive = _as_bool(annotations.get("destructiveHint"), default=not read_only)
        schema = raw.get("inputSchema")
        if not isinstance(schema, Mapping):
            schema = {"type": "object", "properties": {}}
        return MCPToolInfo(
            server=server,
            name=name,
            description=str(raw.get("description") or name)[:MAX_DESCRIPTION_CHARS],
            input_schema=dict(schema),
            read_only=read_only and not destructive,
            destructive=destructive,
            raw=dict(raw),
        )

    def register_tools(self, registry: ToolRegistry) -> List[ToolSpec]:
        if not self.initialized:
            self.discover()
        registered: List[ToolSpec] = []
        by_server = {client.endpoint.name: client for client in self.clients}
        for key, info in sorted(self.tools.items()):
            client = by_server.get(info.server)
            if client is None:
                continue
            risk = "read" if info.read_only else ("destructive" if info.destructive else "write")
            spec = ToolSpec(
                name=info.qualified_name,
                description=(
                    f"[MCP:{info.server}] {info.description}"
                )[:MAX_DESCRIPTION_CHARS],
                risk=risk,
                required_tags=client.endpoint.required_tags,
                requires_approval=not info.read_only,
                handler=_RemoteToolHandler(client, info.name),
                input_schema=dict(info.input_schema),
            )
            try:
                registry.register(spec)
            except ValueError as exc:
                self.errors[info.server] = f"tool registration failed: {exc}"
                continue
            registered.append(spec)
        if registered:
            self._audit(
                action="mcp.registration",
                resource="registry",
                outcome="success",
                detail={"tools": len(registered)},
            )
        return registered

    def call(
        self,
        qualified_name: str,
        arguments: Mapping[str, Any],
    ) -> Dict[str, Any]:
        info = self.tools.get(qualified_name)
        if info is None:
            raise MCPProtocolError(f"unknown MCP tool {qualified_name!r}")
        client = next(
            (c for c in self.clients if c.endpoint.name == info.server), None
        )
        if client is None:
            raise MCPProtocolError(f"MCP server {info.server!r} is not configured")
        try:
            result = client.call_tool(info.name, arguments)
        except Exception:
            MCP_CALLS.inc({"server": info.server, "outcome": "error"})
            raise
        MCP_CALLS.inc({"server": info.server, "outcome": "success"})
        return result

    def status(self) -> Dict[str, Any]:
        return {
            "configured": bool(self.clients) or bool(self.errors),
            "initialized": self.initialized,
            "servers": [
                {
                    **client.status(),
                    "tool_count": sum(
                        1 for item in self.tools.values() if item.server == client.endpoint.name
                    ),
                }
                for client in self.clients
            ],
            "tools": [item.public() for item in sorted(self.tools.values(), key=lambda item: item.qualified_name)],
            "tool_count": len(self.tools),
            "errors": dict(self.errors),
        }


def load_mcp_endpoints(environ: Optional[Mapping[str, str]] = None) -> List[MCPEndpoint]:
    """Parse ``NEXUS_MCP_ENDPOINTS``.

    Accepted shapes::

        [{"name": "jira", "url": "https://mcp.example/mcp",
          "token_env": "JIRA_MCP_TOKEN", "required_tags": ["employee"]}]

        {"jira": {"url": "https://mcp.example/mcp",
                  "token_env": "JIRA_MCP_TOKEN"}}

        {"jira": "https://mcp.example/mcp"}

    A plain URL string is also accepted for an unauthenticated loopback
    development server when ``allow_local`` is set in its object form.
    """

    environ = environ if environ is not None else os.environ
    raw = str(environ.get("NEXUS_MCP_ENDPOINTS") or "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise MCPConfigurationError("NEXUS_MCP_ENDPOINTS is not valid JSON") from exc
    entries: List[Tuple[str, Any]] = []
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, Mapping):
                entries.append((str(item.get("name") or ""), dict(item)))
            elif isinstance(item, str):
                entries.append(("", item))
            else:
                raise MCPConfigurationError("NEXUS_MCP_ENDPOINTS entries must be objects")
    elif isinstance(parsed, Mapping):
        for name, value in parsed.items():
            if isinstance(value, str):
                entries.append((str(name), {"url": value}))
            elif isinstance(value, Mapping):
                entries.append((str(name), {"name": name, **dict(value)}))
            else:
                raise MCPConfigurationError("invalid NEXUS_MCP_ENDPOINTS entry")
    else:
        raise MCPConfigurationError("NEXUS_MCP_ENDPOINTS must be a list or object")

    endpoints: List[MCPEndpoint] = []
    names: set = set()
    for fallback_name, item in entries:
        name = str(item.get("name") or fallback_name or "").strip()
        url = str(item.get("url") or "").strip()
        if not name or not url:
            raise MCPConfigurationError("each MCP endpoint needs a name and url")
        key = name.replace(".", "_").replace("-", "_")
        if key in names:
            raise MCPConfigurationError(f"duplicate MCP server name {name!r}")
        names.add(key)
        endpoints.append(
            MCPEndpoint(
                name=name,
                url=url,
                token_env=str(item.get("token_env") or ""),
                auth_header=str(item.get("auth_header") or "Authorization"),
                auth_scheme=str(item.get("auth_scheme") or "Bearer"),
                required_tags=tuple(item.get("required_tags") or ("employee",)),
                allow_local=_as_bool(item.get("allow_local"), default=False),
                timeout_seconds=float(item.get("timeout_seconds") or 10.0),
                max_retries=int(item.get("max_retries") or 2),
                max_tools=int(item.get("max_tools") or MAX_TOOLS_PER_SERVER),
                enabled=_as_bool(item.get("enabled"), default=True),
            )
        )
    return endpoints


def allowed_hosts_from_env(
    environ: Optional[Mapping[str, str]] = None,
) -> Tuple[str, ...]:
    environ = environ if environ is not None else os.environ
    raw = str(environ.get("NEXUS_MCP_ALLOWED_HOSTS") or "").strip()
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())
