"""LLM provider, routing, cache, budget, and vLLM inspection."""

from __future__ import annotations

from typing import Any, Dict, List

from ..platform.providers import ProviderError
from ..rag.access import RetrievalAccess

ADMIN_REASON = "Administrator role required."
UNAVAILABLE_ADMIN = {
    "available": False,
    "admin_only": True,
    "reason": ADMIN_REASON,
}


def _admin_field(available: bool, reason: str = "") -> Dict[str, Any]:
    if not available:
        return {"available": False, "admin_only": True, "reason": reason}
    return {"available": True, "admin_only": True}


def _routing_decisions(router: Any) -> List[Dict[str, Any]]:
    decisions: List[Dict[str, Any]] = []
    policy = getattr(router, "policy", None)
    if not isinstance(policy, dict):
        return decisions
    for task in sorted(str(name) for name in policy.keys()):
        entry: Dict[str, Any] = {
            "task": task,
            "candidates": [
                str(name)
                for name in (policy.get(task) or ())
                if isinstance(name, str)
            ],
        }
        try:
            decision = router.choose(task)
            entry.update(
                {
                    "available": True,
                    "model": str(decision.model),
                    "reason": str(decision.reason or ""),
                    "estimated_max_cost": round(
                        float(decision.estimated_max_cost), 6
                    ),
                }
            )
        except ProviderError as exc:
            entry.update(
                {
                    "available": False,
                    "model": "",
                    "reason": f"No available model within budget ({type(exc).__name__}).",
                    "estimated_max_cost": None,
                }
            )
        except Exception as exc:  # noqa: BLE001 - honest availability
            entry.update(
                {
                    "available": False,
                    "model": "",
                    "reason": f"Routing check failed ({type(exc).__name__}).",
                    "estimated_max_cost": None,
                }
            )
        decisions.append(entry)
    return decisions


def inspect_llm(runtime: Any, access: RetrievalAccess) -> Dict[str, Any]:
    platform = getattr(runtime, "platform", None)
    is_admin = "admin" in set(access.acl_tags)
    if platform is None:
        return {
            "available": False,
            "reason": "Platform provider services are not configured on this runtime.",
            "active_model": str(getattr(runtime, "model_name", "")),
            "providers": [],
            "router": {"policy": {}, "decisions": []},
            "vllm": {"available": False, "reason": "Platform services unavailable."},
            "live_execution": {
                "available": False,
                "reason": "Platform services unavailable.",
            },
            "usage": _admin_field(
                False, "Platform services are not configured."
            ),
            "costs": _admin_field(
                False, "Platform services are not configured."
            ),
            "llm": _admin_field(
                False, "Platform services are not configured."
            ),
            "jobs": _admin_field(
                False, "Platform services are not configured."
            ),
        }

    from ..platform.llm_perf import vllm_status

    providers = (
        platform.providers.public()
        if getattr(platform, "providers", None) is not None
        else []
    )
    router = getattr(platform, "router", None)
    policy = (
        {
            str(task): [str(model) for model in models]
            for task, models in (getattr(router, "policy", None) or {}).items()
        }
        if router is not None
        else {}
    )
    decisions = _routing_decisions(router) if router is not None else []
    live_available = any(
        bool(item.get("available")) and not bool(item.get("local"))
        for item in providers
    )
    vllm = vllm_status()

    usage_box: Dict[str, Any] = _admin_field(
        is_admin,
        "" if is_admin else ADMIN_REASON,
    )
    costs_box: Dict[str, Any] = _admin_field(
        is_admin, "" if is_admin else ADMIN_REASON
    )
    llm_box: Dict[str, Any] = _admin_field(
        is_admin, "" if is_admin else ADMIN_REASON
    )
    jobs_box: Dict[str, Any] = _admin_field(
        is_admin, "" if is_admin else ADMIN_REASON
    )
    if is_admin:
        usage_box["summary"] = platform.usage.summary()
        costs_box["summary"] = platform.costs.summary()
        executor = getattr(platform, "llm", None)
        if executor is not None:
            llm_box["state"] = executor.public()
        else:
            llm_box.update(
                {
                    "available": False,
                    "reason": "LLM executor is not configured.",
                }
            )
        jobs = getattr(platform, "jobs", None)
        if jobs is not None:
            jobs_box.update(
                {
                    "summary": jobs.summary(access),
                    "kinds": jobs.kinds(),
                }
            )
        else:
            jobs_box.update(
                {
                    "available": False,
                    "reason": "Background job manager is not configured.",
                }
            )

    return {
        "available": True,
        "reason": "",
        "active_model": str(getattr(runtime, "model_name", "")),
        "is_admin": is_admin,
        "providers": providers,
        "router": {
            "policy": policy,
            "max_cost_usd": (
                round(float(router.max_cost_usd), 6)
                if router is not None
                else None
            ),
            "decisions": decisions,
            "note": "Decisions are computed by calling the live ModelRouter.",
        },
        "vllm": vllm,
        "live_execution": {
            "available": live_available,
            "reason": (
                ""
                if live_available
                else (
                    "No live provider is registered and credentialed; only "
                    "deterministic/local models are available."
                )
            ),
            "note": (
                "Live LLM completion benchmarks are not run by Studio; "
                "vLLM details are configuration status only."
            ),
        },
        "usage": usage_box,
        "costs": costs_box,
        "llm": llm_box,
        "jobs": jobs_box,
        "process_local": True,
        "note": (
            "Provider catalog and routing decisions are visible to "
            "authenticated callers; process-wide usage, costs, cache, budget, "
            "and job details require an administrator."
        ),
    }
