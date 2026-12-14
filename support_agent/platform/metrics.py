"""Dependency-free metrics, optional OpenTelemetry tracing, and alert hooks.

The project must run offline, so Prometheus metrics are implemented in-process
with the standard library.  They are exposed in the Prometheus text exposition
format and can be scraped from ``GET /metrics``.  OpenTelemetry is optional:

* when the SDK/exporter packages and an OTLP endpoint are configured, spans are
  exported over OTLP/HTTP;
* when they are absent, no span is fabricated and ``telemetry_status()``
  reports ``enabled: false`` with an explicit reason.

Metrics deliberately use low-cardinality labels.  Tenant ids, session ids,
principal ids, and raw URLs are never labels.  The module is process-local;
a multi-instance deployment should scrape every instance (or add the
OpenTelemetry Collector/Prometheus agent) rather than assuming aggregation.
"""

from __future__ import annotations

import math
import os
import re
import threading
from contextlib import contextmanager
from typing import (
    Any,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

_LABEL_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_METRIC_NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
DEFAULT_BUCKETS = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)


class MetricsError(ValueError):
    pass


def _labels_key(labels: Optional[Mapping[str, Any]]) -> Tuple[Tuple[str, str], ...]:
    if not labels:
        return ()
    cleaned: List[Tuple[str, str]] = []
    for name, value in labels.items():
        if not _LABEL_NAME.match(str(name)):
            raise MetricsError(f"invalid metric label name {name!r}")
        text = str(value)
        if len(text) > 200:
            text = text[:200]
        cleaned.append((str(name), text))
    return tuple(sorted(cleaned))


def _escape_label(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace('"', '\\"')
    )


def _format_labels(labels: Tuple[Tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    return "{" + ",".join(
        f'{name}="{_escape_label(value)}"' for name, value in labels
    ) + "}"


class Counter:
    def __init__(self, registry: "MetricsRegistry", name: str, help_text: str):
        self.registry = registry
        self.name = name
        self.help = help_text
        self._values: Dict[Tuple[Tuple[str, str], ...], float] = {}

    def inc(
        self,
        labels: Optional[Mapping[str, Any]] = None,
        amount: float = 1.0,
    ) -> None:
        key = _labels_key(labels)
        with self.registry._lock:
            self._values[key] = self._values.get(key, 0.0) + float(amount)

    def value(self, labels: Optional[Mapping[str, Any]] = None) -> float:
        with self.registry._lock:
            return self._values.get(_labels_key(labels), 0.0)

    def render(self) -> List[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        with self.registry._lock:
            items = sorted(self._values.items())
        for labels, value in items:
            lines.append(
                f"{self.name}{_format_labels(labels)} {_format_number(value)}"
            )
        return lines


class Gauge:
    def __init__(self, registry: "MetricsRegistry", name: str, help_text: str):
        self.registry = registry
        self.name = name
        self.help = help_text
        self._values: Dict[Tuple[Tuple[str, str], ...], float] = {}

    def set(
        self, value: float, labels: Optional[Mapping[str, Any]] = None
    ) -> None:
        key = _labels_key(labels)
        with self.registry._lock:
            self._values[key] = float(value)

    def inc(
        self,
        labels: Optional[Mapping[str, Any]] = None,
        amount: float = 1.0,
    ) -> None:
        key = _labels_key(labels)
        with self.registry._lock:
            self._values[key] = self._values.get(key, 0.0) + float(amount)

    def value(self, labels: Optional[Mapping[str, Any]] = None) -> float:
        with self.registry._lock:
            return self._values.get(_labels_key(labels), 0.0)

    def render(self) -> List[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} gauge"]
        with self.registry._lock:
            items = sorted(self._values.items())
        for labels, value in items:
            lines.append(
                f"{self.name}{_format_labels(labels)} {_format_number(value)}"
            )
        return lines


class Histogram:
    def __init__(
        self,
        registry: "MetricsRegistry",
        name: str,
        help_text: str,
        *,
        buckets: Sequence[float] = DEFAULT_BUCKETS,
    ):
        self.registry = registry
        self.name = name
        self.help = help_text
        self.buckets = tuple(sorted(float(bucket) for bucket in buckets))
        self._counts: Dict[Tuple[Tuple[str, str], ...], List[int]] = {}
        self._totals: Dict[Tuple[Tuple[str, str], ...], float] = {}
        self._sums: Dict[Tuple[Tuple[str, str], ...], float] = {}

    def observe(
        self,
        value: float,
        labels: Optional[Mapping[str, Any]] = None,
    ) -> None:
        key = _labels_key(labels)
        observed = float(value)
        if not math.isfinite(observed):
            return
        with self.registry._lock:
            counts = self._counts.setdefault(key, [0] * len(self.buckets))
            for index, boundary in enumerate(self.buckets):
                if observed <= boundary:
                    counts[index] += 1
            self._totals[key] = self._totals.get(key, 0) + 1
            self._sums[key] = self._sums.get(key, 0.0) + observed

    def snapshot(self) -> Dict[str, Any]:
        with self.registry._lock:
            return {
                "buckets": list(self.buckets),
                "counts": {str(key): list(value) for key, value in self._counts.items()},
                "count": {str(key): value for key, value in self._totals.items()},
                "sum": {str(key): value for key, value in self._sums.items()},
            }

    def render(self) -> List[str]:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        with self.registry._lock:
            keys = sorted(
                set(self._counts) | set(self._totals) | set(self._sums)
            )
            counts = {key: list(self._counts.get(key, ())) for key in keys}
            totals = dict(self._totals)
            sums = dict(self._sums)
        for key in keys:
            cumulative = 0
            for boundary, count in zip(self.buckets, counts[key]):
                cumulative = count
                lines.append(
                    f"{self.name}_bucket"
                    f"{_format_labels(key + (('le', _format_number(boundary)),))}"
                    f" {cumulative}"
                )
            lines.append(
                f"{self.name}_bucket"
                f"{_format_labels(key + (('le', '+Inf'),))}"
                f" {totals.get(key, 0)}"
            )
            lines.append(f"{self.name}_count{_format_labels(key)} {totals.get(key, 0)}")
            lines.append(
                f"{self.name}_sum{_format_labels(key)} "
                f"{_format_number(sums.get(key, 0.0))}"
            )
        return lines


def _format_number(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return repr(float(value))


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._metrics: Dict[str, Counter | Gauge | Histogram] = {}

    def counter(self, name: str, help_text: str) -> Counter:
        return self._register(name, Counter(self, name, help_text))

    def gauge(self, name: str, help_text: str) -> Gauge:
        return self._register(name, Gauge(self, name, help_text))

    def histogram(
        self,
        name: str,
        help_text: str,
        *,
        buckets: Sequence[float] = DEFAULT_BUCKETS,
    ) -> Histogram:
        return self._register(
            name, Histogram(self, name, help_text, buckets=buckets)
        )

    def _register(
        self, name: str, metric: Counter | Gauge | Histogram
    ) -> Any:
        if not _METRIC_NAME.match(str(name)):
            raise MetricsError(f"invalid metric name {name!r}")
        with self._lock:
            existing = self._metrics.get(name)
            if existing is not None:
                if type(existing) is not type(metric):
                    raise MetricsError(
                        f"metric {name!r} already exists with another type"
                    )
                return existing
            self._metrics[name] = metric
            return metric

    def render(self) -> str:
        lines: List[str] = []
        with self._lock:
            metrics = list(self._metrics.values())
        for metric in metrics:
            lines.extend(metric.render())
        return "\n".join(lines) + "\n"

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            metrics = dict(self._metrics)
        result: Dict[str, Any] = {}
        for name, metric in metrics.items():
            if isinstance(metric, Histogram):
                result[name] = {"type": "histogram", **metric.snapshot()}
            else:
                result[name] = {
                    "type": "counter" if isinstance(metric, Counter) else "gauge",
                    "values": {
                        str(labels): value
                        for labels, value in metric._values.items()
                    },
                }
        return result

    def reset(self) -> None:
        """Reset values while keeping metric definitions (test helper)."""

        with self._lock:
            for metric in self._metrics.values():
                if isinstance(metric, Histogram):
                    metric._counts.clear()
                    metric._totals.clear()
                    metric._sums.clear()
                else:
                    metric._values.clear()


METRICS = MetricsRegistry()

HTTP_REQUESTS = METRICS.counter(
    "nexus_http_requests_total",
    "HTTP requests by method, route, and status code.",
)
HTTP_DURATION = METRICS.histogram(
    "nexus_http_request_duration_seconds",
    "HTTP request latency in seconds by method and route.",
)
HTTP_IN_FLIGHT = METRICS.gauge(
    "nexus_http_in_flight_requests",
    "HTTP requests currently being processed.",
)
TOOL_CALLS = METRICS.counter(
    "nexus_tool_calls_total",
    "Tool registry calls by tool name and outcome.",
)
JOB_EVENTS = METRICS.counter(
    "nexus_job_events_total",
    "Job lifecycle events by event and status.",
)
JOBS_WORKER = METRICS.gauge(
    "nexus_jobs_worker_running",
    "Whether the in-process job worker thread is running (1) or not (0).",
)
AUTH_EVENTS = METRICS.counter(
    "nexus_auth_events_total",
    "Authentication events by action and outcome.",
)
MCP_CALLS = METRICS.counter(
    "nexus_mcp_calls_total",
    "External MCP calls by server and outcome.",
)
RETRIEVAL_QUERIES = METRICS.counter(
    "nexus_retrieval_queries_total",
    "Knowledge-base retrieval queries by tool and outcome.",
)
PROVIDER_REQUESTS = METRICS.counter(
    "nexus_provider_requests_total",
    "LLM provider requests by provider, model, and outcome.",
)
PROVIDER_TOKENS = METRICS.counter(
    "nexus_provider_tokens_total",
    "LLM tokens by provider, model, and kind (input/output).",
)
PROVIDER_COST = METRICS.counter(
    "nexus_provider_cost_usd_total",
    "LLM cost in USD by provider and model.",
)
LLM_CACHE_EVENTS = METRICS.counter(
    "nexus_llm_cache_events_total",
    "LLM response cache outcomes (hit, miss, store, bypass).",
)
LLM_ROUTING = METRICS.counter(
    "nexus_llm_routing_total",
    "LLM routing outcomes by task, model, and result.",
)
LLM_LATENCY_BUDGET = METRICS.counter(
    "nexus_llm_latency_budget_exceeded_total",
    "LLM responses that exceeded the configured latency budget.",
)
ERRORS = METRICS.counter(
    "nexus_errors_total",
    "Sanitized errors by component and error type.",
)

_OTEL_LOCK = threading.Lock()
_OTEL_STATE: Dict[str, Any] = {
    "installed": False,
    "enabled": False,
    "reason": "not configured",
    "service_name": "",
    "exporter": "none",
    "tracer": None,
}


def telemetry_status() -> Dict[str, Any]:
    """Return honest OpenTelemetry availability/configuration state."""

    installed = False
    try:
        import opentelemetry.trace  # noqa: F401
        from opentelemetry.sdk.trace import TracerProvider  # noqa: F401

        installed = True
    except Exception:
        installed = False
    with _OTEL_LOCK:
        state = dict(_OTEL_STATE)
    return {
        "installed": installed,
        "enabled": bool(state.get("enabled")),
        "reason": state.get("reason", ""),
        "service_name": state.get("service_name", ""),
        "exporter": state.get("exporter", "none"),
        "metrics": {
            "backend": "prometheus-in-process",
            "endpoint": "/metrics",
        },
    }


def configure_telemetry(
    *,
    service_name: str = "nexus-support-agent",
    endpoint: str = "",
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Configure an OTLP/HTTP tracer when the optional SDK is installed.

    Returns status instead of raising so a missing optional package can never
    break startup.  Repeated calls are idempotent.
    """

    environ = environ if environ is not None else os.environ
    enabled_flag = str(
        environ.get("NEXUS_OTEL_ENABLED") or environ.get("OTEL_SDK_DISABLED", "")
    ).strip().lower()
    if enabled_flag in {"0", "false", "no", "off", "disabled"}:
        with _OTEL_LOCK:
            _OTEL_STATE.update(
                {
                    "enabled": False,
                    "reason": "disabled by environment",
                    "service_name": service_name,
                    "exporter": "none",
                    "tracer": None,
                }
            )
        return telemetry_status()
    target = (
        str(endpoint or "").strip()
        or str(environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or "").strip()
        or str(environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or "").strip()
    )
    flag_on = str(environ.get("NEXUS_OTEL_ENABLED") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if not target and not flag_on:
        with _OTEL_LOCK:
            _OTEL_STATE.update(
                {
                    "enabled": False,
                    "reason": "no OTLP endpoint configured",
                    "service_name": service_name,
                    "exporter": "none",
                    "tracer": None,
                }
            )
        return telemetry_status()
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except Exception as exc:
        with _OTEL_LOCK:
            _OTEL_STATE.update(
                {
                    "enabled": False,
                    "reason": f"opentelemetry packages unavailable: {type(exc).__name__}",
                    "service_name": service_name,
                    "exporter": "none",
                    "tracer": None,
                }
            )
        return telemetry_status()
    with _OTEL_LOCK:
        if _OTEL_STATE.get("enabled"):
            return telemetry_status()
        provider = TracerProvider(
            resource=Resource.create({"service.name": service_name})
        )
        if target:
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=target))
            )
        trace.set_tracer_provider(provider)
        tracer = trace.get_tracer("nexus")
        _OTEL_STATE.update(
            {
                "enabled": True,
                "reason": "configured",
                "service_name": service_name,
                "exporter": "otlp-http" if target else "in-process",
                "tracer": tracer,
            }
        )
    return telemetry_status()


@contextmanager
def span(name: str, attributes: Optional[Mapping[str, Any]] = None) -> Iterator[Any]:
    """Start an OpenTelemetry span when configured, otherwise a no-op."""

    with _OTEL_LOCK:
        tracer = _OTEL_STATE.get("tracer")
        enabled = bool(_OTEL_STATE.get("enabled"))
    if not enabled or tracer is None:
        yield None
        return
    cleaned = {
        str(key): (
            str(value)[:400]
            if isinstance(value, (str, int, float, bool))
            else str(value)[:400]
        )
        for key, value in (attributes or {}).items()
    }
    with tracer.start_as_current_span(name, attributes=cleaned) as current:
        yield current


def record_error(component: str, exc: BaseException) -> None:
    ERRORS.inc(
        {"component": str(component)[:60], "error_type": type(exc).__name__}
    )
