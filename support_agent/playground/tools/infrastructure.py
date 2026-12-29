"""Infrastructure: inspect runtime, storage, and local service readiness."""

from __future__ import annotations

import importlib.util
import os
import platform as py_platform
import sqlite3
import sys
import time
from typing import Any, Dict, List, Mapping

from ..common import (
    as_bool,
    as_int,
    as_str,
    count_tokens,
    elapsed_ms,
    envelope,
    evaluation_result,
    evidence,
    field,
    reject_unknown,
    round4,
    trace_step,
)
from ..errors import PlaygroundValidationError
from ._shared import tool_meta

LAB_ID = "infrastructure"

LAB_FIELDS = [
    field(
        "include_environment",
        "Include environment probe",
        "toggle",
        True,
        help_text="Collect Python, CPU, and optional-package availability.",
    ),
    field(
        "include_storage",
        "Include storage probe",
        "toggle",
        True,
        help_text="Check the Studio SQLite store and caller-scoped counts.",
    ),
    field(
        "probe_text",
        "Workload probe text",
        "textarea",
        (
            "Measure tokenization throughput and latency on this text to compare "
            "local CPU behavior across machines."
        ),
        help_text="Text processed repeatedly by the local workload probe.",
    ),
    field(
        "probe_iterations",
        "Probe iterations",
        "number",
        20,
        minimum=1,
        maximum=500,
        step=1,
        help_text="Number of local tokenization iterations to measure.",
    ),
]

LAB_DEFAULTS = {item["key"]: item["default"] for item in LAB_FIELDS}

LAB_META = tool_meta(
    tool_id=LAB_ID,
    label="Infrastructure",
    tagline="Runtime and deployment status",
    description=(
        "Inspect the actual local runtime environment, database availability, "
        "caller-scoped resource counts, and a measured local workload probe. "
        "Every value is either measured locally or reported as unavailable."
    ),
    icon="ticket",
    objectives=[
        "Inspect the real Python, CPU, and storage environment of this Studio process.",
        "Verify the Studio SQLite store is reachable and caller-scoped.",
        "Distinguish actual local measurements from production capacity claims.",
    ],
    concepts=[
        {
            "title": "Runtime inventory",
            "body": (
                "Deployment readiness starts with facts about the process: Python "
                "version, operating system, CPU count, and available libraries."
            ),
        },
        {
            "title": "Storage readiness",
            "body": (
                "NEXUS Studio persists documents, datasets, experiments, and runs in "
                "SQLite. The probe checks connectivity and counts only your rows."
            ),
        },
        {
            "title": "Measured vs production capacity",
            "body": (
                "A local tokenization probe measures this process. It does not claim "
                "production throughput, GPU capacity, or external service uptime."
            ),
        },
    ],
    evidence_guide=[
        "Actual: process environment, SQLite connectivity, caller-scoped counts, and local probe timings.",
        "Not measured: GPU/vLLM serving capacity and external network availability are never claimed.",
        "Unavailable values are reported as unavailable rather than invented.",
    ],
    capabilities=[
        "Runtime environment inventory",
        "SQLite connectivity and caller-scoped store counts",
        "Local tokenization workload probe with measured latency and throughput",
        "No dependency on external chat agents or configuration",
    ],
    notes=[
        "All measurements are local to this Python process and machine.",
        "GPU and external serving infrastructure are not measured.",
        "Storage counts are scoped to your access identity.",
    ],
    fields=LAB_FIELDS,
    defaults=LAB_DEFAULTS,
    presets=[
        {
            "id": "full-probe",
            "label": "Full probe",
            "description": "Environment, storage, and workload probe.",
            "config": {},
        },
        {
            "id": "environment-only",
            "label": "Environment only",
            "description": "Skip storage and run a minimal workload probe.",
            "config": {"include_storage": False, "probe_iterations": 1},
        },
    ],
)


def normalize_config(config: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(config, Mapping):
        raise PlaygroundValidationError("config must be an object.")
    reject_unknown(config, LAB_DEFAULTS)
    merged = {**LAB_DEFAULTS, **dict(config)}
    return {
        "include_environment": as_bool(
            merged.get("include_environment"), "include_environment"
        ),
        "include_storage": as_bool(
            merged.get("include_storage"), "include_storage"
        ),
        "probe_text": as_str(
            merged.get("probe_text"), "probe_text", min_len=1, max_len=4000
        ),
        "probe_iterations": as_int(
            merged.get("probe_iterations"),
            "probe_iterations",
            minimum=1,
            maximum=500,
        ),
    }


def _environment() -> Dict[str, Any]:
    return {
        "python_version": sys.version.split()[0],
        "python_implementation": py_platform.python_implementation(),
        "platform": py_platform.platform(),
        "machine": py_platform.machine(),
        "processor": py_platform.processor() or py_platform.machine(),
        "cpu_count": int(os.cpu_count() or 0),
        "sqlite_version": sqlite3.sqlite_version,
        "packages_available": {
            "fastapi": importlib.util.find_spec("fastapi") is not None,
            "pypdf": importlib.util.find_spec("pypdf") is not None,
            "bs4": importlib.util.find_spec("bs4") is not None,
            "tiktoken": importlib.util.find_spec("tiktoken") is not None,
            "faiss": importlib.util.find_spec("faiss") is not None,
        },
        "gpu_benchmark_measured": False,
        "note": (
            "Process-local environment facts. GPU/vLLM serving capacity is not "
            "measured and is not claimed."
        ),
    }


def run(
    config: Mapping[str, Any],
    *,
    access: Any,
    platform: Any = None,
    project_root: Any = None,
    documents: Any = None,
) -> Dict[str, Any]:
    del platform, project_root
    cfg = normalize_config(config)
    started = time.perf_counter()
    trace: List[Dict[str, Any]] = []
    warnings: List[str] = []

    environment: Dict[str, Any] = {}
    if cfg["include_environment"]:
        env_started = time.perf_counter()
        environment = _environment()
        trace.append(
            trace_step(
                "probe_environment",
                duration_ms=elapsed_ms(env_started),
                summary=(
                    f"Python {environment['python_version']}, "
                    f"{environment['cpu_count']} CPU(s), "
                    f"SQLite {environment['sqlite_version']}."
                ),
                evidence_kind="actual",
            )
        )
    else:
        trace.append(
            trace_step(
                "probe_environment",
                status="warn",
                duration_ms=0.0,
                summary="Skipped by configuration.",
            )
        )

    storage: Dict[str, Any] = {"available": False, "reason": "Probe skipped."}
    if cfg["include_storage"]:
        storage_started = time.perf_counter()
        store = getattr(documents, "store", None) if documents is not None else None
        if store is None:
            storage = {
                "available": False,
                "reason": "Studio document store is not attached.",
                "db_path_kind": "unavailable",
                "documents": 0,
                "datasets": 0,
                "runs": 0,
            }
            warnings.append("Studio document store is not attached.")
        else:
            try:
                document_count = store.document_count(access)
                dataset_count = store.dataset_count(access)
                run_store = getattr(documents, "run_store", None)
                run_count = 0
                if run_store is not None:
                    run_count = len(run_store.list_runs(access, limit=500))
                storage = {
                    "available": True,
                    "backend": "sqlite",
                    "db_path_kind": "configured_store",
                    "documents": int(document_count),
                    "datasets": int(dataset_count),
                    "runs": int(run_count),
                    "scope": "caller_access",
                }
            except Exception as exc:  # noqa: BLE001 - report availability honestly
                storage = {
                    "available": False,
                    "reason": f"Storage probe failed ({type(exc).__name__}).",
                    "db_path_kind": "unavailable",
                    "documents": 0,
                    "datasets": 0,
                    "runs": 0,
                }
                warnings.append(storage["reason"])
        trace.append(
            trace_step(
                "probe_storage",
                duration_ms=elapsed_ms(storage_started),
                summary=(
                    f"Storage available={storage['available']}, "
                    f"documents={storage.get('documents', 0)}, "
                    f"datasets={storage.get('datasets', 0)}, "
                    f"runs={storage.get('runs', 0)}."
                ),
                evidence_kind="actual",
            )
        )
    else:
        trace.append(
            trace_step(
                "probe_storage",
                status="warn",
                duration_ms=0.0,
                summary="Skipped by configuration.",
            )
        )

    probe_started = time.perf_counter()
    iterations = int(cfg["probe_iterations"])
    total_tokens = 0
    for _ in range(iterations):
        total_tokens += count_tokens(cfg["probe_text"])[0]
    probe_ms = elapsed_ms(probe_started)
    iterations_per_second = round4(
        iterations / (probe_ms / 1000.0) if probe_ms > 0 else 0.0
    )
    trace.append(
        trace_step(
            "run_local_workload_probe",
            duration_ms=probe_ms,
            summary=(
                f"{iterations} tokenization iteration(s) in {probe_ms} ms "
                f"({iterations_per_second} iter/s), {total_tokens} total token(s)."
            ),
            evidence_kind="actual",
        )
    )

    checks = [
        {
            "name": "runtime_environment_available",
            "passed": bool(environment) if cfg["include_environment"] else True,
            "detail": (
                f"Python {environment.get('python_version', 'not probed')}."
            ),
        },
        {
            "name": "storage_reachable",
            "passed": bool(storage.get("available"))
            if cfg["include_storage"]
            else True,
            "detail": str(
                storage.get("reason") or "Studio SQLite store responded."
            ),
        },
        {
            "name": "workload_probe_executed",
            "passed": total_tokens > 0,
            "detail": f"{iterations} iteration(s) completed locally.",
        },
    ]
    evaluation = evaluation_result(
        checks,
        summary=(
            f"Probed {iterations} local iteration(s) in {probe_ms} ms; "
            f"storage available={storage.get('available')}."
        ),
    )

    metrics = {
        "cpu_count": int(environment.get("cpu_count") or os.cpu_count() or 0),
        "storage_available": bool(storage.get("available")),
        "documents": int(storage.get("documents") or 0),
        "datasets": int(storage.get("datasets") or 0),
        "runs": int(storage.get("runs") or 0),
        "probe_iterations": iterations,
        "probe_latency_ms": probe_ms,
        "probe_iterations_per_second": iterations_per_second,
        "probe_tokens": total_tokens,
        "latency_ms": elapsed_ms(started),
    }
    result_payload = {
        "environment": environment,
        "storage": storage,
        "workload_probe": {
            "kind": "actual_local_process",
            "iterations": iterations,
            "text_characters": len(cfg["probe_text"]),
            "total_tokens": total_tokens,
            "duration_ms": probe_ms,
            "iterations_per_second": iterations_per_second,
            "note": (
                "Measured in-process on local CPU. This is not a production "
                "load test or a GPU benchmark."
            ),
        },
        "deployment_claims": {
            "gpu_measured": False,
            "external_services_checked": False,
            "note": (
                "Only local process and SQLite storage were probed; GPU and "
                "external service availability are explicitly not measured."
            ),
        },
        "label": (
            "Actual local runtime and storage probe; no chat agent or external "
            "service is contacted."
        ),
    }
    evidence_items = [
        evidence(
            "actual",
            "Local runtime probe",
            (
                f"Python {environment.get('python_version', 'not probed')} on "
                f"{environment.get('platform', 'unknown platform')}; "
                f"{environment.get('cpu_count', 0)} CPU(s)."
            ),
            source="playground.tools.infrastructure",
        ),
        evidence(
            "actual",
            "Local workload probe",
            (
                f"{iterations} tokenization iteration(s) measured in {probe_ms} ms."
            ),
            source="support_agent.playground.common",
        ),
    ]
    trace.append(
        trace_step(
            "evaluate_checks",
            duration_ms=0.0,
            summary=evaluation["summary"],
            evidence_kind="actual",
        )
    )
    return envelope(
        lab_id=LAB_ID,
        summary=(
            f"Runtime Python {sys.version.split()[0]}, "
            f"{os.cpu_count() or 0} CPU(s); storage available="
            f"{storage.get('available')}; probe {probe_ms} ms."
        ),
        metrics=metrics,
        primary_metric={
            "key": "probe_iterations_per_second",
            "label": "Local probe throughput",
            "value": iterations_per_second,
            "unit": "iter/s",
            "evidence": "actual",
        },
        result=result_payload,
        evaluation=evaluation,
        evidence_items=evidence_items,
        trace=trace,
        debug={
            "warnings": warnings,
            "errors": [],
            "notes": list(LAB_META["notes"]),
            "details": {
                "include_environment": cfg["include_environment"],
                "include_storage": cfg["include_storage"],
                "probe_iterations": iterations,
            },
        },
        duration_ms=elapsed_ms(started),
        note=LAB_META["notes"][0],
    )
