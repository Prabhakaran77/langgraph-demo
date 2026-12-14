"""Offline integration tests for the external MCP HTTP transport and discovery."""

from __future__ import annotations

import json
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from support_agent.platform.approvals import ApprovalManager
from support_agent.platform.audit import AuditLog
from support_agent.platform.mcp_http import (
    MCPAuthError,
    MCPCircuitOpen,
    MCPConfigurationError,
    MCPEndpoint,
    MCPFederation,
    MCPHttpClient,
    MCPProtocolError,
    MCPRemoteError,
    MCPTransportError,
    _PinnedHTTPSConnection,
    load_mcp_endpoints,
)
from support_agent.platform.tool_registry import ToolRegistry
from support_agent.rag.access import RetrievalAccess

ACCESS = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)


class FakeMCPState:
    def __init__(self) -> None:
        self.token = ""
        self.fail_requests = 0
        self.malformed = False
        self.sse = False
        self.requests: List[Dict[str, Any]] = []
        self.auth_headers: List[str] = []
        self.session_id = "session-123"
        self.tools: List[Dict[str, Any]] = [
            {
                "name": "read_status",
                "description": "Read a status value.",
                "inputSchema": {"type": "object", "properties": {}},
                "annotations": {"readOnlyHint": True},
            },
            {
                "name": "write_status",
                "description": "Write a status value.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                },
                "annotations": {"readOnlyHint": False, "destructiveHint": False},
            },
            {
                "name": "delete_status",
                "description": "Delete a status value.",
                "inputSchema": {"type": "object"},
                "annotations": {"readOnlyHint": False, "destructiveHint": True},
            },
        ]


def _handler(state: FakeMCPState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: Any) -> None:  # keep tests quiet
            return

        def _write(self, status: int, payload: Any, *, content_type: str = "application/json"):
            if isinstance(payload, str):
                body = payload.encode("utf-8")
            else:
                body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if state.session_id:
                self.send_header("Mcp-Session-Id", state.session_id)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            if state.token:
                state.auth_headers.append(self.headers.get("Authorization", ""))
                if self.headers.get("Authorization") != f"Bearer {state.token}":
                    self._write(401, {"error": "unauthorized"})
                    return
            try:
                request = json.loads(raw.decode("utf-8"))
            except ValueError:
                self._write(400, {"error": "bad json"})
                return
            state.requests.append(request)
            if state.fail_requests > 0:
                state.fail_requests -= 1
                self._write(503, {"error": "temporarily unavailable"})
                return
            if state.malformed:
                self._write(200, "not-json", content_type="application/json")
                return
            method = request.get("method")
            request_id = request.get("id")
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "fake-mcp", "version": "1.0"},
                    "capabilities": {"tools": {"listChanged": False}},
                }
                response = {"jsonrpc": "2.0", "id": request_id, "result": result}
            elif method == "tools/list":
                cursor = str((request.get("params") or {}).get("cursor") or "")
                if not cursor:
                    response = {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "result": {"tools": state.tools[:1], "nextCursor": "page-2"},
                    }
                else:
                    response = {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "result": {"tools": state.tools[1:]},
                    }
            elif method == "tools/call":
                params = request.get("params") or {}
                name = params.get("name")
                if name not in {tool["name"] for tool in state.tools}:
                    response = {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32601, "message": "tool not found"},
                    }
                elif name == "delete_status":
                    response = {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32000, "message": "destructive tool disabled"},
                    }
                else:
                    response = {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "result": {
                            "content": [{"type": "text", "text": "ok"}],
                            "structuredContent": {
                                "tool": name,
                                "arguments": params.get("arguments") or {},
                            },
                            "isError": False,
                        },
                    }
            else:
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": "method not found"},
                }
            if state.sse:
                body = "event: message\ndata: " + json.dumps(response) + "\n\n"
                self._write(200, body, content_type="text/event-stream")
            else:
                self._write(200, response)

    return Handler


@pytest.fixture()
def mcp_server():
    servers: List[ThreadingHTTPServer] = []

    def start() -> tuple[FakeMCPState, str]:
        state = FakeMCPState()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append(server)
        host, port = server.server_address
        return state, f"http://{host}:{port}/mcp"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _client(
    url: str,
    *,
    token: Optional[str] = None,
    token_env: str = "",
    max_retries: int = 0,
    **kwargs: Any,
) -> MCPHttpClient:
    endpoint = MCPEndpoint(
        name="local",
        url=url,
        token_env=token_env,
        allow_local=True,
        max_retries=max_retries,
    )
    return MCPHttpClient(
        endpoint,
        allowed_hosts=("127.0.0.1",),
        auth_token=token,
        environ={"MCP_TEST_TOKEN": "secret"} if token_env else {},
        sleep=lambda _delay: None,
        **kwargs,
    )


def test_http_client_initializes_discovers_paginates_and_calls(mcp_server) -> None:
    state, url = mcp_server()
    state.token = "secret"
    client = _client(url, token_env="MCP_TEST_TOKEN")

    init = client.initialize()
    assert init["serverInfo"]["name"] == "fake-mcp"
    assert client._session_id == "session-123"

    tools = client.list_tools()
    assert [tool["name"] for tool in tools] == [
        "read_status",
        "write_status",
        "delete_status",
    ]
    assert [request["method"] for request in state.requests] == [
        "initialize",
        "tools/list",
        "tools/list",
    ]
    assert all(header == "Bearer secret" for header in state.auth_headers)

    result = client.call_tool("read_status", {"query": "x"})
    assert result["structuredContent"] == {
        "tool": "read_status",
        "arguments": {"query": "x"},
    }


def test_http_client_parses_sse_responses(mcp_server) -> None:
    state, url = mcp_server()
    state.sse = True
    client = _client(url)
    init = client.initialize()
    assert init["protocolVersion"] == "2024-11-05"
    assert client.call_tool("read_status", {})["structuredContent"]["tool"] == "read_status"


def test_http_client_configuration_fails_closed(mcp_server) -> None:
    _, url = mcp_server()
    with pytest.raises(MCPConfigurationError):
        MCPEndpoint(name="bad", url="ftp://example.com/mcp")

    with pytest.raises(MCPConfigurationError):
        MCPEndpoint(name="bad", url="https://user:pass@example.com/mcp")

    insecure = MCPEndpoint(name="local", url=url, allow_local=False)
    with pytest.raises(MCPConfigurationError):
        MCPHttpClient(insecure, allowed_hosts=("127.0.0.1",), environ={})

    port = urllib.parse.urlsplit(url).port
    loopback_https = MCPEndpoint(
        name="local",
        url=f"https://127.0.0.1:{port}/mcp",
        allow_local=False,
    )
    with pytest.raises(MCPConfigurationError, match="loopback"):
        MCPHttpClient(
            loopback_https, allowed_hosts=("127.0.0.1",), environ={}
        )

    disallowed = MCPEndpoint(name="local", url=url, allow_local=True)
    with pytest.raises(MCPConfigurationError):
        MCPHttpClient(disallowed, allowed_hosts=("example.com",), environ={})

    missing_token = MCPEndpoint(
        name="local", url=url, allow_local=True, token_env="MCP_MISSING_TOKEN"
    )
    with pytest.raises(MCPConfigurationError):
        MCPHttpClient(missing_token, allowed_hosts=("127.0.0.1",), environ={})


def test_http_client_pins_the_validated_address(
    mcp_server, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = mcp_server()
    port = urllib.parse.urlsplit(url).port
    resolved_hosts: List[str] = []
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host: str, port_: int, *args: Any, **kwargs: Any):
        resolved_hosts.append(str(host))
        if str(host) == "mcp.test":
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    "",
                    ("127.0.0.1", port_),
                )
            ]
        return real_getaddrinfo(host, port_, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    endpoint = MCPEndpoint(
        name="pinned",
        url=f"http://mcp.test:{port}/mcp",
        allow_local=True,
        max_retries=0,
    )
    client = MCPHttpClient(endpoint, allowed_hosts=("mcp.test",), environ={})

    assert resolved_hosts.count("mcp.test") == 1
    assert client.initialize()["serverInfo"]["name"] == "fake-mcp"
    # The connect path resolved the already validated literal IP, never the
    # hostname again, so DNS rebinding between validation and connect cannot
    # redirect the request.
    assert resolved_hosts.count("mcp.test") == 1
    assert resolved_hosts[-1] == "127.0.0.1"
    assert state.requests[0]["method"] == "initialize"


def test_http_client_rejects_non_public_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_getaddrinfo(host: str, port: int, *args: Any, **kwargs: Any):
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("10.0.0.7", port),
            )
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    endpoint = MCPEndpoint(
        name="private", url="https://internal.example.com/mcp"
    )
    with pytest.raises(MCPConfigurationError, match="non-public"):
        MCPHttpClient(endpoint, environ={})


def test_http_client_blocks_redirects_without_following(
    mcp_server, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, url = mcp_server()
    client = _client(url, max_retries=3)
    calls: List[bytes] = []

    def fake_send(body: bytes):
        calls.append(body)
        return 302, {"Location": "https://evil.example.com/mcp"}, b""

    monkeypatch.setattr(client, "_send", fake_send)
    with pytest.raises(MCPProtocolError, match="redirect"):
        client.initialize()
    assert len(calls) == 1


def test_pinned_https_connection_preserves_hostname_for_tls() -> None:
    dialed: List[tuple[str, int]] = []

    class FakeSocket:
        pass

    class FakeContext:
        server_hostname = ""

        def wrap_socket(self, sock: Any, server_hostname: Optional[str] = None):
            self.server_hostname = server_hostname or ""
            return sock

    context = FakeContext()
    connection = _PinnedHTTPSConnection(
        "mcp.example.com",
        443,
        validated_ip="203.0.113.9",
        context=context,  # type: ignore[arg-type]
    )

    def fake_create_connection(address, timeout=None, source_address=None):
        dialed.append(address)
        return FakeSocket()

    connection._create_connection = fake_create_connection  # type: ignore[method-assign]
    connection.connect()

    assert dialed == [("203.0.113.9", 443)]
    assert context.server_hostname == "mcp.example.com"


def test_http_client_retries_transient_failures_and_opens_circuit(mcp_server) -> None:
    state, url = mcp_server()
    state.fail_requests = 1
    client = _client(url, max_retries=1)
    assert client.initialize()["serverInfo"]["name"] == "fake-mcp"
    assert len(state.requests) == 2

    state.fail_requests = 10
    now = [0.0]
    breaker_client = _client(
        url,
        max_retries=0,
        failure_threshold=2,
        cooldown_seconds=10.0,
        clock=lambda: now[0],
    )
    with pytest.raises(MCPTransportError):
        breaker_client.initialize()
    with pytest.raises(MCPTransportError):
        breaker_client.initialize()
    request_count = len(state.requests)
    with pytest.raises(MCPCircuitOpen):
        breaker_client.initialize()
    assert len(state.requests) == request_count

    state.fail_requests = 0
    now[0] = 11.0
    assert breaker_client.initialize()["serverInfo"]["name"] == "fake-mcp"
    assert breaker_client.breaker.state == "closed"


def test_http_auth_failure_is_not_retried(mcp_server) -> None:
    state, url = mcp_server()
    state.token = "secret"
    client = _client(url, token="wrong", max_retries=3)
    with pytest.raises(MCPAuthError):
        client.initialize()
    assert len(state.requests) == 0
    assert state.auth_headers == ["Bearer wrong"]


def test_http_protocol_and_remote_errors_are_typed(mcp_server) -> None:
    state, url = mcp_server()
    state.malformed = True
    client = _client(url)
    with pytest.raises(MCPProtocolError):
        client.initialize()

    state.malformed = False
    client.initialize()
    with pytest.raises(MCPRemoteError) as missing:
        client.call_tool("missing", {})
    assert missing.value.rpc_code == -32601

    with pytest.raises(MCPRemoteError) as remote:
        client.call_tool("delete_status", {})
    assert remote.value.rpc_code == -32000


def test_discovery_registers_qualified_tools_with_approval_policy(
    mcp_server, temp_db: Path
) -> None:
    _, url = mcp_server()
    client = _client(url)
    federation = MCPFederation([client])
    tools = federation.discover()
    assert set(tools) == {
        "mcp__local__read_status",
        "mcp__local__write_status",
        "mcp__local__delete_status",
    }

    approvals = ApprovalManager(temp_db)
    registry = ToolRegistry(approvals=approvals, audit=AuditLog(temp_db))
    registered = federation.register_tools(registry)
    assert {spec.name for spec in registered} == set(tools)

    read = registry.call("mcp__local__read_status", {"q": "x"}, access=ACCESS)
    assert read.ok is True
    assert read.output["tool"] == "read_status"

    write = registry.call(
        "mcp__local__write_status", {"value": "active"}, access=ACCESS
    )
    assert write.ok is False
    assert write.error == "approval required"
    assert write.approval_id
    approvals.approve(write.approval_id, decided_by="admin")
    write_done = registry.call(
        "mcp__local__write_status",
        {"value": "active"},
        access=ACCESS,
        approval_id=write.approval_id,
    )
    assert write_done.ok is True

    destructive = registry.call(
        "mcp__local__delete_status", {}, access=ACCESS
    )
    assert destructive.ok is False
    assert destructive.error == "approval required"

    status = federation.status()
    assert status["tool_count"] == 3
    assert "secret" not in json.dumps(status)


def test_discovery_reports_bad_endpoint_without_blocking_local_tools(mcp_server) -> None:
    _, url = mcp_server()
    endpoints = load_mcp_endpoints(
        {
            "NEXUS_MCP_ENDPOINTS": json.dumps(
                [
                    {
                        "name": "local",
                        "url": url,
                        "allow_local": True,
                        "max_retries": 0,
                    }
                ]
            )
        }
    )
    assert endpoints[0].allow_local is True

    state, bad_url = mcp_server()
    state.malformed = True
    federation = MCPFederation.from_env(
        registry=ToolRegistry(),
        environ={
            "NEXUS_MCP_ENDPOINTS": json.dumps(
                [
                    {
                        "name": "bad",
                        "url": bad_url,
                        "allow_local": True,
                        "max_retries": 0,
                    }
                ]
            )
        },
        allowed_hosts=("127.0.0.1",),
    )
    assert federation.tools == {}
    assert "bad" in federation.errors


def test_mcp_endpoint_config_validation() -> None:
    with pytest.raises(MCPConfigurationError):
        load_mcp_endpoints({"NEXUS_MCP_ENDPOINTS": "not-json"})
    with pytest.raises(MCPConfigurationError):
        load_mcp_endpoints(
            {
                "NEXUS_MCP_ENDPOINTS": json.dumps(
                    [{"name": "x"}, {"name": "x", "url": "https://example.com/mcp"}]
                )
            }
        )
    parsed = load_mcp_endpoints(
        {"NEXUS_MCP_ENDPOINTS": json.dumps([{"name": "ok", "url": "https://example.com/mcp"}])}
    )
    assert parsed[0].name == "ok"
