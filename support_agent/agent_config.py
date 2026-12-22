"""Configurable agent profiles and versioned system instructions.

The VPN support assistant is the default *profile*, not hardcoded runtime
behaviour. Every profile is stored in its own SQLite database (never in RAG
Studio storage), and each save creates an immutable version that can be
restored. The active profile is read by the web runtime when it builds the
agent for a request.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from .db import PROJECT_ROOT
from .prompts import BUSINESS_RULES

ENV_CONFIG_DB = "NEXUS_AGENT_CONFIG_DB"
DEFAULT_CONFIG_DB = PROJECT_ROOT / "agent_config.db"
MAX_INSTRUCTIONS_CHARS = 100_000
MAX_PROFILE_VERSIONS = 500

SUPPORTED_PROVIDERS: Tuple[str, ...] = ("google",)
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")

TOOL_CATALOG: Tuple[Dict[str, Any], ...] = (
    {
        "id": "search_vpn_knowledge_base",
        "label": "Knowledge retrieval",
        "description": "Search the agent's connected knowledge sources.",
        "kind": "knowledge",
    },
    {
        "id": "create_support_ticket",
        "label": "Create support ticket",
        "description": "Open a support ticket after collecting the required details.",
        "kind": "tool",
    },
    {
        "id": "check_vpn_user",
        "label": "Check VPN account",
        "description": "Check an employee's VPN account status (VPN workflow).",
        "kind": "tool",
    },
    {
        "id": "provision_vpn_user",
        "label": "Provision VPN account",
        "description": "Create a missing VPN account (VPN workflow).",
        "kind": "tool",
    },
    {
        "id": "update_ticket",
        "label": "Update support ticket",
        "description": "Add notes or close an existing support ticket.",
        "kind": "tool",
    },
)
TOOL_IDS = tuple(item["id"] for item in TOOL_CATALOG)
KNOWLEDGE_SOURCES: Tuple[Dict[str, str], ...] = (
    {
        "id": "corpus",
        "label": "Shared corpus index",
        "description": "The read-only corpus documents indexed by the deployment.",
    },
    {
        "id": "agent_documents",
        "label": "Agent knowledge base",
        "description": "Documents uploaded through the AI Agent Chat into this agent's own scope.",
    },
)
KNOWLEDGE_SOURCE_IDS = tuple(item["id"] for item in KNOWLEDGE_SOURCES)

RESPONSE_LENGTHS = ("concise", "balanced", "detailed")
RESPONSE_FORMATS = ("markdown", "plain_text", "bullets")
KNOWLEDGE_FALLBACKS = ("answer_generally", "state_unknown", "escalate")


class AgentConfigError(ValueError):
    """A profile payload is invalid or requests an unsupported capability."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def config_db_path() -> Path:
    configured = os.getenv(ENV_CONFIG_DB)
    return Path(configured).expanduser() if configured else DEFAULT_CONFIG_DB


# ---------------------------------------------------------------------------
# Profile model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AgentProfile:
    profile_id: str = "custom"
    name: str = "Custom Agent"
    description: str = ""
    purpose: str = ""
    avatar: str = "spark"
    system_instructions: str = ""
    role: str = ""
    tone: str = "professional and concise"
    response_length: str = "concise"
    response_format: str = "markdown"
    domain_restrictions: str = ""
    knowledge_fallback: str = "state_unknown"
    use_knowledge: bool = False
    use_tools: bool = False
    ask_clarifying_questions: bool = True
    provide_citations: bool = True
    enabled_tools: Tuple[str, ...] = ()
    knowledge_sources: Tuple[str, ...] = ()
    provider: str = "google"
    model: str = field(default_factory=lambda: DEFAULT_MODEL)
    temperature: Optional[float] = None
    max_output_tokens: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["enabled_tools"] = list(self.enabled_tools)
        payload["knowledge_sources"] = list(self.knowledge_sources)
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "AgentProfile":
        data = dict(payload)
        data["enabled_tools"] = tuple(data.get("enabled_tools") or ())
        data["knowledge_sources"] = tuple(data.get("knowledge_sources") or ())
        return cls(**data)


@dataclass(frozen=True)
class AgentConfigVersion:
    version: int
    profile: AgentProfile
    created_at: str
    created_by: str
    note: str = ""
    active: bool = False

    def to_dict(self, *, include_profile: bool = True) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "version": self.version,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "note": self.note,
            "active": self.active,
            "profile_id": self.profile.profile_id,
            "name": self.profile.name,
        }
        if include_profile:
            payload["profile"] = self.profile.to_dict()
        return payload


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------


def _preset_vpn() -> Dict[str, Any]:
    return {
        "profile_id": "vpn_support",
        "name": "VPN Support Assistant",
        "description": "Acme Corp VPN support agent with ticket and account tools.",
        "purpose": "Help employees resolve VPN access, configuration, and account issues.",
        "avatar": "shield",
        "system_instructions": BUSINESS_RULES,
        "role": "VPN support specialist",
        "tone": "professional, polite, and concise",
        "response_length": "concise",
        "response_format": "markdown",
        "domain_restrictions": "Stay focused on VPN and IT support topics.",
        "knowledge_fallback": "escalate",
        "use_knowledge": True,
        "use_tools": True,
        "ask_clarifying_questions": True,
        "provide_citations": True,
        "enabled_tools": list(TOOL_IDS),
        "knowledge_sources": ["corpus", "agent_documents"],
    }


def _preset_hr() -> Dict[str, Any]:
    return {
        "profile_id": "hr_assistant",
        "name": "HR Assistant",
        "description": "Answers HR questions from a connected HR knowledge base.",
        "purpose": "Help employees understand HR policies and processes.",
        "avatar": "user",
        "system_instructions": (
            "You are an HR assistant for Acme Corp. Answer policy questions only "
            "from the connected HR knowledge base. If no HR knowledge base is "
            "connected, or nothing relevant is found, say that you do not have "
            "the policy available and suggest contacting HR. Never invent policy "
            "details, entitlements, or legal advice."
        ),
        "role": "HR policy assistant",
        "tone": "warm, neutral, and precise",
        "response_length": "balanced",
        "response_format": "markdown",
        "domain_restrictions": "HR policies and processes only; no legal advice.",
        "knowledge_fallback": "state_unknown",
        "use_knowledge": True,
        "use_tools": False,
        "ask_clarifying_questions": True,
        "provide_citations": True,
        "enabled_tools": ["search_vpn_knowledge_base"],
        "knowledge_sources": ["agent_documents"],
    }


def _preset_technical() -> Dict[str, Any]:
    return {
        "profile_id": "technical_support",
        "name": "Technical Support Agent",
        "description": "General IT troubleshooting with ticket escalation.",
        "purpose": "Diagnose technical issues and escalate with a support ticket when needed.",
        "avatar": "wrench",
        "system_instructions": (
            "You are a technical support assistant for Acme Corp IT. Troubleshoot "
            "using the connected knowledge base. Ask for the information you need "
            "before creating a ticket, and never claim an action succeeded unless "
            "a tool result confirms it."
        ),
        "role": "IT support engineer",
        "tone": "clear, patient, and practical",
        "response_length": "balanced",
        "response_format": "markdown",
        "domain_restrictions": "Technical and IT support topics.",
        "knowledge_fallback": "escalate",
        "use_knowledge": True,
        "use_tools": True,
        "ask_clarifying_questions": True,
        "provide_citations": True,
        "enabled_tools": [
            "search_vpn_knowledge_base",
            "create_support_ticket",
            "update_ticket",
        ],
        "knowledge_sources": ["corpus", "agent_documents"],
    }


def _preset_general() -> Dict[str, Any]:
    return {
        "profile_id": "general_assistant",
        "name": "General Purpose Assistant",
        "description": "General conversation without a specialised knowledge base.",
        "purpose": "Answer ordinary questions helpfully and admit uncertainty.",
        "avatar": "chat",
        "system_instructions": (
            "You are a helpful general-purpose AI assistant. Answer clearly and "
            "honestly. If you are unsure, say so instead of inventing details."
        ),
        "role": "general assistant",
        "tone": "friendly and clear",
        "response_length": "balanced",
        "response_format": "markdown",
        "domain_restrictions": "",
        "knowledge_fallback": "answer_generally",
        "use_knowledge": False,
        "use_tools": False,
        "ask_clarifying_questions": True,
        "provide_citations": False,
        "enabled_tools": [],
        "knowledge_sources": [],
    }


def _preset_custom() -> Dict[str, Any]:
    return {
        "profile_id": "custom",
        "name": "Custom Agent",
        "description": "Start from scratch and configure your own agent.",
        "purpose": "",
        "avatar": "spark",
        "system_instructions": "",
        "role": "",
        "tone": "professional and concise",
        "response_length": "concise",
        "response_format": "markdown",
        "domain_restrictions": "",
        "knowledge_fallback": "state_unknown",
        "use_knowledge": False,
        "use_tools": False,
        "ask_clarifying_questions": True,
        "provide_citations": True,
        "enabled_tools": [],
        "knowledge_sources": [],
    }


PRESET_BUILDERS = {
    "vpn_support": _preset_vpn,
    "hr_assistant": _preset_hr,
    "technical_support": _preset_technical,
    "general_assistant": _preset_general,
    "custom": _preset_custom,
}


def profile_presets() -> List[Dict[str, Any]]:
    """Return template definitions. Selecting one initializes a configuration."""

    return [
        {
            "id": key,
            "profile": builder(),
        }
        for key, builder in PRESET_BUILDERS.items()
    ]


def default_profile() -> AgentProfile:
    return coerce_profile(_preset_vpn())


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_PROFILE_FIELDS = set(AgentProfile.__dataclass_fields__.keys())


def _text(
    value: Any, name: str, *, default: str = "", limit: int = 2000, required: bool = False
) -> str:
    text = str(value if value is not None else default).strip()
    if required and not text:
        raise AgentConfigError(f"{name} is required.")
    if len(text) > limit:
        raise AgentConfigError(f"{name} must be at most {limit} characters.")
    return text


def _boolean(value: Any, name: str, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise AgentConfigError(f"{name} must be a boolean.")


def _choice(value: Any, name: str, allowed: Sequence[str], default: str) -> str:
    selected = str(value if value is not None else default).strip().lower()
    if selected not in allowed:
        raise AgentConfigError(
            f"{name} must be one of: {', '.join(allowed)}."
        )
    return selected


def _id_list(value: Any, name: str, allowed: Sequence[str]) -> Tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise AgentConfigError(f"{name} must be a list.")
    items = [str(item).strip() for item in value if str(item).strip()]
    unknown = sorted(set(items) - set(allowed))
    if unknown:
        raise AgentConfigError(
            f"{name} contains unknown value(s): {', '.join(unknown)}."
        )
    return tuple(dict.fromkeys(items))


def coerce_profile(
    payload: Mapping[str, Any], *, base: Optional[AgentProfile] = None
) -> AgentProfile:
    """Merge a partial payload over ``base`` and validate the result."""

    if not isinstance(payload, Mapping):
        raise AgentConfigError("profile must be an object.")
    unknown = sorted(set(payload) - _PROFILE_FIELDS)
    if unknown:
        raise AgentConfigError(
            f"profile contains unknown field(s): {', '.join(unknown)}."
        )
    merged: Dict[str, Any] = base.to_dict() if base is not None else {}
    merged.update(dict(payload))

    profile_id = _text(
        merged.get("profile_id"), "profile_id", default="custom", limit=60
    ) or "custom"
    if profile_id not in PRESET_BUILDERS:
        raise AgentConfigError(
            f"profile_id must be one of: {', '.join(PRESET_BUILDERS)}."
        )
    provider = _choice(
        merged.get("provider"), "provider", SUPPORTED_PROVIDERS, "google"
    )
    use_knowledge = _boolean(merged.get("use_knowledge"), "use_knowledge", False)
    knowledge_sources = _id_list(
        merged.get("knowledge_sources"), "knowledge_sources", KNOWLEDGE_SOURCE_IDS
    )
    if use_knowledge and not knowledge_sources:
        raise AgentConfigError(
            "Select at least one knowledge source when knowledge retrieval is enabled."
        )
    enabled_tools = _id_list(
        merged.get("enabled_tools"), "enabled_tools", TOOL_IDS
    )
    temperature = merged.get("temperature")
    if temperature is not None:
        try:
            temperature = float(temperature)
        except (TypeError, ValueError) as exc:
            raise AgentConfigError("temperature must be a number.") from exc
        if not 0.0 <= temperature <= 2.0:
            raise AgentConfigError("temperature must be between 0 and 2.")
    max_output_tokens = merged.get("max_output_tokens")
    if max_output_tokens is not None:
        try:
            max_output_tokens = int(max_output_tokens)
        except (TypeError, ValueError) as exc:
            raise AgentConfigError("max_output_tokens must be an integer.") from exc
        if not 64 <= max_output_tokens <= 8192:
            raise AgentConfigError("max_output_tokens must be between 64 and 8192.")
    return AgentProfile(
        profile_id=profile_id,
        name=_text(merged.get("name"), "name", required=True, limit=80),
        description=_text(merged.get("description"), "description", limit=2000),
        purpose=_text(merged.get("purpose"), "purpose", limit=2000),
        avatar=_text(merged.get("avatar"), "avatar", default="spark", limit=40),
        system_instructions=_text(
            merged.get("system_instructions"),
            "system_instructions",
            limit=MAX_INSTRUCTIONS_CHARS,
        ),
        role=_text(merged.get("role"), "role", limit=2000),
        tone=_text(
            merged.get("tone"),
            "tone",
            default="professional and concise",
            limit=200,
        ),
        response_length=_choice(
            merged.get("response_length"),
            "response_length",
            RESPONSE_LENGTHS,
            "concise",
        ),
        response_format=_choice(
            merged.get("response_format"),
            "response_format",
            RESPONSE_FORMATS,
            "markdown",
        ),
        domain_restrictions=_text(
            merged.get("domain_restrictions"), "domain_restrictions", limit=2000
        ),
        knowledge_fallback=_choice(
            merged.get("knowledge_fallback"),
            "knowledge_fallback",
            KNOWLEDGE_FALLBACKS,
            "state_unknown",
        ),
        use_knowledge=use_knowledge,
        use_tools=_boolean(merged.get("use_tools"), "use_tools", False),
        ask_clarifying_questions=_boolean(
            merged.get("ask_clarifying_questions"),
            "ask_clarifying_questions",
            True,
        ),
        provide_citations=_boolean(
            merged.get("provide_citations"), "provide_citations", True
        ),
        enabled_tools=enabled_tools,
        knowledge_sources=knowledge_sources,
        provider=provider,
        model=_text(
            merged.get("model"), "model", default=DEFAULT_MODEL, required=True, limit=160
        ),
        temperature=temperature,
        max_output_tokens=max_output_tokens,
    )


# ---------------------------------------------------------------------------
# Versioned SQLite store
# ---------------------------------------------------------------------------

STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_config_versions (
    version     INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    created_by  TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS agent_config_active (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL
);
"""


class AgentConfigStore:
    """Durable, versioned agent configuration. Independent of RAG Studio."""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        self.path = Path(path) if path is not None else config_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._connect() as conn:
            conn.executescript(STORE_SCHEMA)
        self._seed()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _seed(self) -> None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT version FROM agent_config_active WHERE id = 1").fetchone()
            if row is not None:
                return
            cursor = conn.execute(
                "INSERT INTO agent_config_versions "
                "(profile_json, created_at, created_by, note) VALUES (?, ?, ?, ?)",
                (
                    json.dumps(default_profile().to_dict(), sort_keys=True),
                    _now_iso(),
                    "system",
                    "Initial VPN Support Assistant profile.",
                ),
            )
            conn.execute(
                "INSERT INTO agent_config_active (id, version) VALUES (1, ?)",
                (int(cursor.lastrowid),),
            )

    def _row_to_version(
        self, row: sqlite3.Row, *, active_version: int
    ) -> AgentConfigVersion:
        version = int(row["version"])
        return AgentConfigVersion(
            version=version,
            profile=AgentProfile.from_dict(json.loads(row["profile_json"])),
            created_at=str(row["created_at"]),
            created_by=str(row["created_by"]),
            note=str(row["note"] or ""),
            active=version == active_version,
        )

    def _active_version_id(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT version FROM agent_config_active WHERE id = 1").fetchone()
        if row is None:
            raise AgentConfigError("Agent configuration is not initialized.")
        return int(row["version"])

    def active(self) -> AgentConfigVersion:
        with self._lock, self._connect() as conn:
            active_version = self._active_version_id(conn)
            row = conn.execute(
                "SELECT * FROM agent_config_versions WHERE version = ?",
                (active_version,),
            ).fetchone()
            if row is None:
                raise AgentConfigError("Active agent configuration is missing.")
            return self._row_to_version(row, active_version=active_version)

    def get(self, version: int) -> AgentConfigVersion:
        with self._lock, self._connect() as conn:
            active_version = self._active_version_id(conn)
            row = conn.execute(
                "SELECT * FROM agent_config_versions WHERE version = ?",
                (int(version),),
            ).fetchone()
            if row is None:
                raise AgentConfigError("Agent configuration version not found.")
            return self._row_to_version(row, active_version=active_version)

    def history(
        self, *, limit: int = 50, include_profile: bool = False
    ) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            active_version = self._active_version_id(conn)
            rows = conn.execute(
                "SELECT * FROM agent_config_versions ORDER BY version DESC LIMIT ?",
                (max(1, min(MAX_PROFILE_VERSIONS, int(limit))),),
            ).fetchall()
            return [
                self._row_to_version(row, active_version=active_version).to_dict(
                    include_profile=include_profile
                )
                for row in rows
            ]

    def save(
        self,
        profile: AgentProfile | Mapping[str, Any],
        *,
        actor: str,
        note: str = "",
        base: Optional[AgentProfile] = None,
    ) -> AgentConfigVersion:
        """Validate and persist a new active version (never edits history)."""

        if isinstance(profile, AgentProfile):
            validated = coerce_profile(profile.to_dict())
        else:
            validated = coerce_profile(profile, base=base)
        created_at = _now_iso()
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO agent_config_versions "
                "(profile_json, created_at, created_by, note) VALUES (?, ?, ?, ?)",
                (
                    json.dumps(validated.to_dict(), sort_keys=True),
                    created_at,
                    str(actor or "unknown")[:128],
                    str(note or "")[:400],
                ),
            )
            version = int(cursor.lastrowid)
            conn.execute(
                "INSERT INTO agent_config_active (id, version) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET version = excluded.version",
                (version,),
            )
        return AgentConfigVersion(
            version=version,
            profile=validated,
            created_at=created_at,
            created_by=str(actor or "unknown"),
            note=str(note or ""),
            active=True,
        )

    def rollback(
        self, version: int, *, actor: str, note: str = ""
    ) -> AgentConfigVersion:
        target = self.get(version)
        return self.save(
            target.profile,
            actor=actor,
            note=note or f"Restored from version {int(version)}.",
        )
