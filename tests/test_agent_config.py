"""Agent configuration: persistence, versioning, validation, and prompt assembly."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from support_agent.agent_config import (
    AgentConfigError,
    AgentConfigStore,
    coerce_profile,
    default_profile,
    profile_presets,
)
from support_agent.prompts import (
    DEFAULT_PROMPT_SET,
    prompt_set_for_profile,
)
from support_agent.rag.access import RetrievalAccess
from support_agent.web import AgentRuntime, create_app

ADMIN = RetrievalAccess(
    tenant_id="demo", principal_id="admin:root", acl_tags=("admin", "employee")
)
EMPLOYEE = RetrievalAccess(
    tenant_id="demo", principal_id="employee:alice", acl_tags=("employee",)
)


def _store(tmp_path: Path) -> AgentConfigStore:
    return AgentConfigStore(tmp_path / "agent_config.db")


def test_store_seeds_vpn_profile_and_persists_new_versions(tmp_path: Path) -> None:
    store = _store(tmp_path)
    active = store.active()
    assert active.version == 1
    assert active.profile.profile_id == "vpn_support"
    assert active.profile.name == "VPN Support Assistant"
    assert active.profile.use_knowledge is True

    saved = store.save(
        {"name": "HR Assistant", "profile_id": "hr_assistant"},
        actor="admin:root",
        note="switch to HR",
        base=active.profile,
    )
    assert saved.version == 2
    assert saved.profile.name == "HR Assistant"

    reopened = _store(tmp_path)
    assert reopened.active().version == 2
    assert reopened.active().profile.profile_id == "hr_assistant"
    history = reopened.history()
    assert [item["version"] for item in history] == [2, 1]
    assert history[1]["active"] is False


def test_presets_initialize_real_configuration() -> None:
    presets = {item["id"]: item["profile"] for item in profile_presets()}
    assert set(presets) == {
        "vpn_support",
        "hr_assistant",
        "technical_support",
        "general_assistant",
        "custom",
    }
    hr = coerce_profile(presets["hr_assistant"])
    assert "do not have the policy" in hr.system_instructions.lower()
    assert hr.use_knowledge is True
    assert hr.knowledge_sources == ("agent_documents",)
    general = coerce_profile(presets["general_assistant"])
    assert general.use_knowledge is False
    assert general.enabled_tools == ()


def test_profile_validation_rejects_unknown_or_unsafe_values() -> None:
    with pytest.raises(AgentConfigError, match="unknown field"):
        coerce_profile({"not_a_field": True}, base=default_profile())
    with pytest.raises(AgentConfigError, match="unknown value"):
        coerce_profile({"enabled_tools": ["drop_tables"]}, base=default_profile())
    with pytest.raises(AgentConfigError, match="knowledge source"):
        coerce_profile(
            {"use_knowledge": True, "knowledge_sources": []},
            base=default_profile(),
        )
    with pytest.raises(AgentConfigError, match="provider"):
        coerce_profile({"provider": "openai"}, base=default_profile())
    with pytest.raises(AgentConfigError, match="temperature"):
        coerce_profile({"temperature": 9}, base=default_profile())
    with pytest.raises(AgentConfigError, match="name"):
        coerce_profile({"name": ""}, base=default_profile())


def test_rollback_creates_a_new_active_version(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save(
        {"name": "General Assistant", "profile_id": "general_assistant"},
        actor="admin",
    )
    restored = store.rollback(1, actor="admin")
    assert restored.version == 3
    assert restored.profile.profile_id == "vpn_support"
    assert store.active().version == 3
    assert [item["version"] for item in store.history()] == [3, 2, 1]


def test_vpn_prompt_set_is_unchanged_and_generic_profiles_are_decoupled() -> None:
    vpn = prompt_set_for_profile(default_profile(), config_version=1)
    assert vpn.planner == DEFAULT_PROMPT_SET.planner
    assert vpn.executor == DEFAULT_PROMPT_SET.executor
    assert vpn.judge == DEFAULT_PROMPT_SET.judge
    assert vpn.prompt_version == "agent-config.v1"

    general = coerce_profile(
        {
            "profile_id": "general_assistant",
            "name": "General Purpose Assistant",
            "system_instructions": "Be helpful and admit uncertainty.",
        }
    )
    generic = prompt_set_for_profile(general, config_version=4)
    assert "VPN" not in generic.planner
    assert "VPN" not in generic.judge
    assert "General Purpose Assistant" in generic.planner
    assert "Be helpful and admit uncertainty." in generic.business_rules


def _client(
    tmp_path: Path, access: RetrievalAccess = ADMIN
) -> tuple[TestClient, AgentConfigStore]:
    store = _store(tmp_path)
    runtime = AgentRuntime(
        production_agent=object(),
        model_name="Offline",
        agent_config=store,
    )
    return (
        TestClient(
            create_app(runtime, access_resolver=lambda request: access)
        ),
        store,
    )


def test_config_api_requires_admin_for_changes(temp_db, tmp_path: Path) -> None:
    admin_client, _ = _client(tmp_path, ADMIN)
    body = admin_client.get("/api/agent/config").json()
    assert body["available"] is True
    assert body["active"]["version"] == 1
    assert body["can_edit"] is True
    assert body["catalog"]["supported_providers"] == ["google"]
    assert body["presets"]

    saved = admin_client.post(
        "/api/agent/config",
        json={"profile": {"name": "My Assistant"}, "note": "rename"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["saved"]["version"] == 2
    history = admin_client.get("/api/agent/config/history").json()
    assert [item["version"] for item in history["versions"]] == [2, 1]
    preview = admin_client.get("/api/agent/config/preview").json()
    assert preview["version"] == 2
    assert preview["executor_template"]
    assert preview["configured_instructions"]

    rolled = admin_client.post(
        "/api/agent/config/rollback", json={"version": 1}
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["active"]["version"] == 3
    assert rolled.json()["active"]["profile"]["profile_id"] == "vpn_support"

    employee_client, _ = _client(tmp_path / "other", EMPLOYEE)
    assert employee_client.get("/api/agent/config").json()["can_edit"] is False
    denied = employee_client.post(
        "/api/agent/config", json={"profile": {"name": "Nope"}}
    )
    assert denied.status_code == 403
    denied_rollback = employee_client.post(
        "/api/agent/config/rollback", json={"version": 1}
    )
    assert denied_rollback.status_code == 403


def test_config_api_requires_authentication(temp_db, tmp_path: Path) -> None:
    store = _store(tmp_path)
    runtime = AgentRuntime(
        production_agent=object(), model_name="Offline", agent_config=store
    )
    client = TestClient(create_app(runtime))
    assert client.get("/api/agent/config").status_code == 401
    assert client.post("/api/agent/config", json={}).status_code == 401


def test_runtime_rebuilds_only_when_configuration_version_changes() -> None:
    class Config:
        def __init__(self) -> None:
            self.current = SimpleNamespace(
                version=1,
                profile=SimpleNamespace(
                    profile_id="general_assistant", name="General"
                ),
            )

        def active(self):
            return self.current

    config = Config()
    built: list[tuple[int, bool]] = []

    def factory(record, demo_mode):
        built.append((record.version, demo_mode))
        return object()

    runtime = AgentRuntime(
        production_agent=object(),
        agent_config=config,
        agent_factory=factory,
    )
    first, metadata = runtime.get_agent_context(False)
    assert metadata["agent_config_version"] == 1
    assert metadata["agent_profile_id"] == "general_assistant"
    assert metadata["prompt_version"] == "agent-config.v1"
    runtime.get_agent_context(False)
    assert built == [(1, False)]  # cached

    config.current = SimpleNamespace(
        version=2,
        profile=SimpleNamespace(profile_id="hr_assistant", name="HR"),
    )
    second, metadata = runtime.get_agent_context(False)
    assert built == [(1, False), (2, False)]
    assert first is not second  # the in-flight graph keeps its own object


def test_tool_selection_respects_profile_capabilities() -> None:
    from tech_support_agent import _profile_tools

    vpn = default_profile()
    names = {tool.name for tool in _profile_tools(vpn)}
    assert "search_vpn_knowledge_base" in names
    assert "create_support_ticket" in names

    no_tools = coerce_profile({"use_tools": False}, base=vpn)
    names = {tool.name for tool in _profile_tools(no_tools)}
    assert "create_support_ticket" not in names
    assert "search_vpn_knowledge_base" in names

    no_knowledge = coerce_profile({"use_knowledge": False}, base=vpn)
    names = {tool.name for tool in _profile_tools(no_knowledge)}
    assert "search_vpn_knowledge_base" not in names
    assert "create_support_ticket" in names
