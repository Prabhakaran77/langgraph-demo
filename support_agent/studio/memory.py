"""Caller-scoped sessions, state summaries, checkpoints, and memory records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..public_payloads import project_history
from ..rag.access import RetrievalAccess
from .errors import StudioNotFoundError


def _iso_from_epoch(value: Any) -> str:
    try:
        return datetime.fromtimestamp(float(value), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _state_summary(state: Any) -> Dict[str, Any]:
    if not isinstance(state, Mapping):
        return {
            "available": False,
            "keys": [],
            "field_count": 0,
            "message_count": 0,
            "has_pending_approval": False,
        }
    messages = state.get("messages")
    message_count = (
        len(messages)
        if isinstance(messages, (list, tuple))
        else 0
    )
    pending = state.get("pending_approval")
    pending_tools: List[str] = []
    if isinstance(pending, Mapping):
        for item in pending.get("approvals") or []:
            if isinstance(item, Mapping):
                tool = item.get("tool")
                if isinstance(tool, str) and tool.strip():
                    pending_tools.append(tool.strip()[:80])
    keys = sorted(str(key) for key in state.keys())
    return {
        "available": True,
        "keys": keys,
        "field_count": len(keys),
        "message_count": message_count,
        "has_pending_approval": isinstance(pending, Mapping),
        "pending_approval_tools": pending_tools,
        "note": "State keys and counts only; internal values are not returned here.",
    }


def _session_summary(session: Any) -> Dict[str, Any]:
    history = getattr(session, "history", None)
    state = getattr(session, "state", None)
    return {
        "session_id": str(getattr(session, "id", "")),
        "demo_mode": bool(getattr(session, "demo_mode", False)),
        "updated_at": _iso_from_epoch(getattr(session, "updated_at", None)),
        "created_at": _iso_from_epoch(getattr(session, "created_at", None)),
        "turn_count": len(history) if isinstance(history, list) else 0,
        "has_history": bool(history),
        "has_pending_approval": bool(
            isinstance(state, Mapping) and isinstance(state.get("pending_approval"), Mapping)
        ),
    }


def _owned_session(store: Any, access: RetrievalAccess, session_id: str) -> Any:
    if store is None or not hasattr(store, "get"):
        raise StudioNotFoundError("Session not found.")
    try:
        session = store.get(session_id)
    except Exception:  # noqa: BLE001 - missing/corrupt sessions are hidden
        raise StudioNotFoundError("Session not found.")
    if session is None:
        raise StudioNotFoundError("Session not found.")
    stored_fingerprint = str(getattr(session, "access_fingerprint", "") or "")
    # Unknown and cross-owner sessions both look like 404 to the caller.
    if not stored_fingerprint or stored_fingerprint != access.fingerprint():
        raise StudioNotFoundError("Session not found.")
    return session


def inspect_sessions(
    store: Any, access: RetrievalAccess, *, limit: int = 50
) -> Dict[str, Any]:
    if store is None or not hasattr(store, "list_sessions"):
        return {
            "available": False,
            "reason": "Session store is not configured on this runtime.",
            "sessions": [],
            "count": 0,
        }
    try:
        sessions = store.list_sessions(access.fingerprint(), limit=limit)
    except Exception as exc:  # noqa: BLE001 - fail honestly
        return {
            "available": False,
            "reason": f"Session listing failed ({type(exc).__name__}).",
            "sessions": [],
            "count": 0,
        }
    summaries = [_session_summary(session) for session in sessions]
    return {
        "available": True,
        "reason": "",
        "sessions": summaries,
        "count": len(summaries),
        "durable": bool(getattr(store, "durable", False)),
        "store_backend": type(store).__name__,
        "note": (
            "Only sessions owned by the caller's access fingerprint are listed."
        ),
    }


def inspect_session(
    store: Any, access: RetrievalAccess, session_id: str
) -> Dict[str, Any]:
    session = _owned_session(store, access, session_id)
    summary = _session_summary(session)
    history = project_history(getattr(session, "history", []) or [])
    return {
        "available": True,
        "reason": "",
        "session": {
            **summary,
            "history": history,
        },
        "state_summary": _state_summary(getattr(session, "state", None)),
        "projection": "public_payloads",
        "note": (
            "History is re-projected through the public payload boundary; "
            "internal state values are not exposed."
        ),
    }


def _checkpoint_summary(tuple_item: Any) -> Dict[str, Any]:
    config = getattr(tuple_item, "config", None)
    configurable = (
        config.get("configurable")
        if isinstance(config, Mapping)
        else None
    )
    if not isinstance(configurable, Mapping):
        configurable = {}
    checkpoint = getattr(tuple_item, "checkpoint", None)
    if not isinstance(checkpoint, Mapping):
        checkpoint = {}
    metadata = getattr(tuple_item, "metadata", None)
    if not isinstance(metadata, Mapping):
        metadata = {}
    channel_values = checkpoint.get("channel_values")
    channel_names: List[str] = []
    if isinstance(channel_values, Mapping):
        channel_names = sorted(str(name)[:80] for name in channel_values.keys())
    channel_versions = checkpoint.get("channel_versions")
    pending = getattr(tuple_item, "pending_writes", None) or []
    pending_channels: Dict[str, int] = {}
    pending_count = 0
    try:
        for write in list(pending)[:200]:
            pending_count += 1
            channel = ""
            if isinstance(write, (tuple, list)) and len(write) >= 2:
                channel = str(write[1])
            else:
                channel = str(getattr(write, "channel", "") or "")
            if channel:
                pending_channels[channel[:80]] = (
                    pending_channels.get(channel[:80], 0) + 1
                )
    except Exception:  # noqa: BLE001 - metadata only; never fail on shape
        pass
    step = metadata.get("step")
    try:
        step_value: Optional[int] = int(step) if step is not None else None
    except (TypeError, ValueError):
        step_value = None
    parent = getattr(tuple_item, "parent_config", None)
    parent_configurable = (
        parent.get("configurable") if isinstance(parent, Mapping) else None
    )
    parent_id = (
        str(parent_configurable.get("checkpoint_id") or "")
        if isinstance(parent_configurable, Mapping)
        else ""
    )
    checkpoint_id = str(
        configurable.get("checkpoint_id") or checkpoint.get("id") or ""
    )
    return {
        "checkpoint_id": checkpoint_id[:120],
        "parent_checkpoint_id": parent_id[:120],
        "checkpoint_ns": str(configurable.get("checkpoint_ns") or "")[:80],
        "source": str(metadata.get("source") or "")[:40],
        "step": step_value,
        "created_at": str(checkpoint.get("ts") or "")[:64],
        "channel_count": len(channel_names),
        "channels": channel_names[:100],
        "channel_version_count": (
            len(channel_versions) if isinstance(channel_versions, Mapping) else 0
        ),
        "pending_write_count": pending_count,
        "pending_write_channels": pending_channels,
    }


def inspect_checkpoints(
    store: Any,
    access: RetrievalAccess,
    session_id: str,
    checkpointer: Any,
    *,
    limit: int = 20,
) -> Dict[str, Any]:
    # Ownership is enforced before touching the checkpointer.
    _owned_session(store, access, session_id)
    if checkpointer is None:
        return {
            "available": False,
            "reason": "No checkpointer is configured on this runtime.",
            "session_id": session_id,
            "checkpoints": [],
            "count": 0,
        }
    lister = getattr(checkpointer, "list", None)
    if not callable(lister):
        return {
            "available": False,
            "reason": "Configured checkpointer does not support listing checkpoints.",
            "session_id": session_id,
            "checkpoints": [],
            "count": 0,
        }
    try:
        items: List[Any] = []
        iterator = lister(
            {"configurable": {"thread_id": session_id}},
            limit=max(1, min(100, int(limit))),
        )
        for item in iterator:
            items.append(item)
            if len(items) >= max(1, min(100, int(limit))):
                break
        checkpoints = [_checkpoint_summary(item) for item in items]
    except Exception as exc:  # noqa: BLE001 - safe failure description only
        return {
            "available": False,
            "reason": f"Checkpoint inspection failed ({type(exc).__name__}).",
            "session_id": session_id,
            "checkpoints": [],
            "count": 0,
        }
    return {
        "available": True,
        "reason": "",
        "session_id": session_id,
        "checkpoints": checkpoints,
        "count": len(checkpoints),
        "note": (
            "Checkpoint metadata, channel names, and pending-write counts only; "
            "channel values and write payloads are never returned."
        ),
    }


def inspect_memory_records(
    platform: Any,
    access: RetrievalAccess,
    *,
    query: str = "",
    session_id: Optional[str] = None,
    limit: int = 50,
    k: int = 5,
) -> Dict[str, Any]:
    memory = getattr(platform, "memory", None) if platform is not None else None
    if memory is None:
        return {
            "available": False,
            "reason": "Platform memory store is not configured on this runtime.",
            "records": [],
            "count": 0,
            "query": query,
            "mode": "list",
        }
    cleaned_query = str(query or "").strip()
    try:
        if cleaned_query:
            mode = "search"
            records = memory.search_for_access(
                cleaned_query,
                access,
                session_id=session_id,
                k=k,
            )
        else:
            mode = "list"
            records = memory.list_for_access(
                access,
                session_id=session_id,
                limit=limit,
            )
    except Exception as exc:  # noqa: BLE001 - report safe failure
        return {
            "available": False,
            "reason": f"Memory lookup failed ({type(exc).__name__}).",
            "records": [],
            "count": 0,
            "query": cleaned_query,
            "mode": "search" if cleaned_query else "list",
        }
    public_records: Sequence[Dict[str, Any]] = [
        record.public() for record in records
    ]
    return {
        "available": True,
        "reason": "",
        "records": list(public_records),
        "count": len(public_records),
        "query": cleaned_query,
        "mode": mode,
        "session_id": session_id,
        "tenant_scoped": True,
        "note": (
            "Only memory records owned by the caller's tenant and principal "
            "are returned."
        ),
    }
