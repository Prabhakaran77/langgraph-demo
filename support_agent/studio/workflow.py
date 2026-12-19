"""Read-only inspection of the actual compiled LangGraph agent topology."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence, Tuple

from ..platform.checkpoint import checkpoint_status


def _node_schema_summary(schema: Any) -> Dict[str, Any]:
    if not isinstance(schema, Mapping):
        return {"type": "unknown"}
    schema_type = schema.get("type")
    if isinstance(schema_type, str):
        return {"type": schema_type[:40]}
    any_of = schema.get("anyOf")
    if isinstance(any_of, Sequence) and not isinstance(any_of, (str, bytes)):
        types = [
            str(item.get("type"))
            for item in any_of
            if isinstance(item, Mapping) and isinstance(item.get("type"), str)
        ]
        if types:
            return {"type": " | ".join(sorted(set(types))[:4])[:60]}
    return {"type": "unknown"}


def _safe_label(value: Any, limit: int = 80) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _branch_labels(agent: Any) -> Dict[Tuple[str, str], str]:
    """Map (source, target) to a printable branch label.

    Branch conditions are callables; only the explicit target labels from
    ``BranchSpec.ends`` are read, never the condition function or its repr.
    """

    labels: Dict[Tuple[str, str], str] = {}
    builder = getattr(agent, "builder", None)
    branches = getattr(builder, "branches", None)
    if not isinstance(branches, Mapping):
        return labels
    for source, branch_map in branches.items():
        if not isinstance(source, str) or not isinstance(branch_map, Mapping):
            continue
        for branch_name, spec in branch_map.items():
            if not isinstance(branch_name, str):
                continue
            ends = getattr(spec, "ends", None)
            targets: List[Tuple[str, str]] = []
            if isinstance(ends, Mapping):
                for target, label in ends.items():
                    if isinstance(target, str):
                        targets.append((target, _safe_label(label, 60)))
            elif isinstance(ends, (list, tuple, set)):
                for target in ends:
                    if isinstance(target, str):
                        targets.append((target, ""))
            for target, label in targets:
                labels[(source, target)] = label or _safe_label(
                    branch_name, 60
                )
    return labels


def _graph_parts(agent: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if agent is None:
        raise RuntimeError("No compiled agent is attached to this runtime.")
    get_graph = getattr(agent, "get_graph", None)
    if not callable(get_graph):
        raise RuntimeError(
            "The configured agent does not expose compiled graph inspection."
        )
    graph = get_graph()
    raw_nodes = getattr(graph, "nodes", None)
    raw_edges = getattr(graph, "edges", None)
    if not isinstance(raw_nodes, Mapping) or raw_edges is None:
        raise RuntimeError("Compiled graph metadata is incomplete.")
    labels = _branch_labels(agent)
    nodes: List[Dict[str, Any]] = []
    for key, node in raw_nodes.items():
        node_id = _safe_label(getattr(node, "id", key), 80) or str(key)[:80]
        name = _safe_label(getattr(node, "name", node_id), 80) or node_id
        node_type = type(node).__name__
        nodes.append(
            {
                "id": node_id,
                "name": name,
                "type": node_type[:40],
                "is_entry": node_id == "__start__",
                "is_exit": node_id == "__end__",
            }
        )
    edges: List[Dict[str, Any]] = []
    for edge in raw_edges:
        source = edge[0] if isinstance(edge, (tuple, list)) else getattr(edge, "source", None)
        target = edge[1] if isinstance(edge, (tuple, list)) else getattr(edge, "target", None)
        conditional = edge[2] if isinstance(edge, (tuple, list)) and len(edge) > 2 else getattr(edge, "conditional", False)
        if not isinstance(source, str) or not isinstance(target, str):
            continue
        item: Dict[str, Any] = {
            "source": source[:80],
            "target": target[:80],
            "conditional": bool(conditional),
        }
        label = labels.get((source, target), "")
        if label:
            item["label"] = label
        edges.append(item)
    return nodes, edges


def inspect_workflow(runtime: Any) -> Dict[str, Any]:
    """Return the real compiled graph topology and state/checkpoint summary."""

    agent = getattr(runtime, "production_agent", None)
    checkpointer = getattr(runtime, "checkpointer", None) or getattr(
        agent, "checkpointer", None
    )
    checkpoint = checkpoint_status(checkpointer)
    try:
        nodes, edges = _graph_parts(agent)
    except Exception as exc:  # noqa: BLE001 - inspection must fail honestly
        return {
            "available": False,
            "reason": (
                "Compiled graph inspection is unavailable on this runtime "
                f"({type(exc).__name__})."
            ),
            "runtime": {
                "model": _safe_label(getattr(runtime, "model_name", ""), 80),
                "demo_available": getattr(runtime, "demo_agent_factory", None)
                is not None,
                "checkpointed": bool(getattr(runtime, "checkpointed", False)),
                "checkpoint": checkpoint,
            },
            "nodes": [],
            "edges": [],
            "conditional_routes": [],
            "state": {"available": False, "fields": [], "channels": []},
        }

    # Conditional routes come from the branch targets that actually exist.
    conditional_edges = [edge for edge in edges if edge["conditional"]]
    routes_by_source: Dict[str, List[Dict[str, str]]] = {}
    for edge in conditional_edges:
        routes_by_source.setdefault(edge["source"], []).append(
            {
                "target": edge["target"],
                "label": str(edge.get("label") or ""),
            }
        )
    conditional_routes = [
        {"source": source, "routes": sorted(routes, key=lambda item: item["target"])}
        for source, routes in sorted(routes_by_source.items())
    ]

    state_fields: List[Dict[str, Any]] = []
    channels: List[str] = []
    internal_channels = 0
    try:
        schema = agent.get_output_jsonschema()
        properties = (
            schema.get("properties") if isinstance(schema, Mapping) else None
        )
        if isinstance(properties, Mapping):
            for name, definition in sorted(properties.items()):
                if not isinstance(name, str) or not isinstance(definition, Mapping):
                    continue
                state_fields.append(
                    {
                        "name": name[:80],
                        "title": _safe_label(definition.get("title"), 80),
                        **_node_schema_summary(definition),
                    }
                )
        raw_channels = getattr(agent, "channels", None)
        if isinstance(raw_channels, Mapping):
            for name in sorted(str(item) for item in raw_channels.keys()):
                if name.startswith("__") or name.startswith("branch:to:"):
                    internal_channels += 1
                    continue
                channels.append(name[:80])
    except Exception:  # noqa: BLE001 - state schema is best-effort metadata
        pass

    return {
        "available": True,
        "reason": "",
        "runtime": {
            "model": _safe_label(getattr(runtime, "model_name", ""), 80),
            "demo_available": getattr(runtime, "demo_agent_factory", None)
            is not None,
            "checkpointed": bool(getattr(runtime, "checkpointed", False)),
            "checkpoint": checkpoint,
        },
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "conditional_routes": conditional_routes,
        "state": {
            "available": bool(state_fields or channels),
            "fields": state_fields,
            "field_count": len(state_fields),
            "channels": channels,
            "channel_count": len(channels),
            "internal_channel_count": internal_channels,
            "note": "Field names and channel names only; no values are returned.",
        },
        "process_local": True,
        "note": (
            "Rendered from the compiled LangGraph runnable attached to this "
            "runtime process."
        ),
    }
