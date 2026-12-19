"""Runtime infrastructure, topology, and repository artifact inventory."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..db import PROJECT_ROOT
from ..platform.checkpoint import checkpoint_status
from ..platform.metrics import telemetry_status
from ..rag.access import RetrievalAccess
from ..tracing import langsmith_status

ADMIN_REASON = "Administrator role required."

DEPLOYMENT_ARTIFACTS = [
    "Dockerfile",
    "frontend/Dockerfile",
    "compose.yaml",
    ".github/workflows/ci.yml",
    "deploy/observability/README.md",
    "deploy/observability/alerts.yml",
    "deploy/observability/docker-compose.observability.yml",
    "deploy/observability/grafana-dashboard.json",
    "deploy/observability/grafana-provisioning",
    "deploy/observability/prometheus.yml",
    "migrations/001_initial.sql",
    "migrations/002_upload_vectors.sql",
    "migrations/003_vector_experiments.sql",
    "web_app.py",
    "pyproject.toml",
    "requirements.txt",
    "frontend/package.json",
]


def _artifact_inventory(root: Path) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    existing = 0
    for relative in DEPLOYMENT_ARTIFACTS:
        path = root / relative
        entry: Dict[str, Any] = {
            "path": relative,
            "exists": False,
            "kind": None,
            "size_bytes": None,
            "modified_at": None,
        }
        try:
            exists = path.exists()
        except OSError:
            exists = False
        if exists:
            existing += 1
            entry["exists"] = True
            try:
                stat = path.stat()
                entry["kind"] = "directory" if path.is_dir() else "file"
                entry["size_bytes"] = None if path.is_dir() else int(stat.st_size)
                entry["modified_at"] = datetime.fromtimestamp(
                    stat.st_mtime, timezone.utc
                ).isoformat()
            except OSError:
                pass
        items.append(entry)
    return {
        "available": True,
        "items": items,
        "existing_count": existing,
        "total_count": len(items),
        "note": (
            "Deployment artifact inventory reports presence and metadata only; "
            "file contents are never returned."
        ),
    }


def inspect_infrastructure(
    runtime: Any,
    store: Any,
    access: RetrievalAccess,
    *,
    checkpointer: Any = None,
    project_root: Optional[Path] = None,
    traces: Any = None,
) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    agent = getattr(runtime, "production_agent", None)
    resolved_checkpointer = checkpointer or getattr(runtime, "checkpointer", None) or getattr(
        agent, "checkpointer", None
    )
    checkpoint = checkpoint_status(resolved_checkpointer)
    is_admin = "admin" in set(access.acl_tags)
    root = Path(project_root) if project_root is not None else PROJECT_ROOT

    runtime_info = {
        "model": str(getattr(runtime, "model_name", "")),
        "environment": str(getattr(runtime, "environment", "")),
        "tracing_enabled": bool(getattr(runtime, "tracing_enabled", False)),
        "platform_available": platform is not None,
        "demo_available": getattr(runtime, "demo_agent_factory", None) is not None,
        "max_correction_attempts": int(
            getattr(runtime, "max_correction_attempts", 0) or 0
        ),
    }
    topology = {
        "model": runtime_info["model"],
        "environment": runtime_info["environment"],
        "session_store": type(store).__name__ if store is not None else "none",
        "durable_sessions": bool(getattr(store, "durable", False)),
        "checkpointed": bool(
            getattr(runtime, "checkpointed", False) or checkpoint.get("enabled")
        ),
        "demo_available": runtime_info["demo_available"],
        "platform_available": platform is not None,
        "agent_type": type(agent).__name__ if agent is not None else "none",
    }

    if is_admin:
        jobs_manager = getattr(platform, "jobs", None) if platform is not None else None
        if jobs_manager is not None:
            try:
                jobs_payload: Dict[str, Any] = {
                    "available": True,
                    "admin_only": True,
                    "kinds": jobs_manager.kinds(),
                    "worker": jobs_manager.worker_status(),
                    "summary": jobs_manager.summary(access),
                }
            except Exception as exc:  # noqa: BLE001 - honest failure
                jobs_payload = {
                    "available": False,
                    "admin_only": True,
                    "reason": f"Job inspection failed ({type(exc).__name__}).",
                }
        else:
            jobs_payload = {
                "available": False,
                "admin_only": True,
                "reason": (
                    "Platform services are not configured."
                    if platform is None
                    else "Background job manager is not configured."
                ),
            }
    else:
        jobs_payload = {
            "available": False,
            "admin_only": True,
            "reason": ADMIN_REASON,
        }

    federation = getattr(platform, "mcp", None) if platform is not None else None
    if federation is not None:
        try:
            mcp_payload: Dict[str, Any] = {
                "available": True,
                "status": federation.status(),
            }
        except Exception as exc:  # noqa: BLE001 - honest failure
            mcp_payload = {
                "available": False,
                "reason": f"MCP status failed ({type(exc).__name__}).",
            }
    else:
        mcp_payload = {
            "available": False,
            "reason": "MCP federation is not configured on this runtime.",
        }

    trace_stats = (
        traces.stats()
        if traces is not None and hasattr(traces, "stats")
        else {"backend": "process-memory", "stored": 0, "process_local": True}
    )
    return {
        "available": True,
        "reason": "",
        "runtime": runtime_info,
        "topology": topology,
        "checkpoint": checkpoint,
        "telemetry": telemetry_status(),
        "langsmith": langsmith_status(),
        "jobs": jobs_payload,
        "mcp": mcp_payload,
        "traces": {
            "available": True,
            **trace_stats,
        },
        "artifacts": _artifact_inventory(root),
        "is_admin": is_admin,
        "note": (
            "All status fields are read from this running process and local "
            "repository; no external connectivity is claimed."
        ),
    }
