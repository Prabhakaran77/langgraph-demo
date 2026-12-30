"""Interactive embedding lab: discovery, tokenization, generation, similarity.

Every provider path here fails closed and reports honest availability. Nothing
in this module fabricates token IDs, token vectors, dimensions, or similarity
scores: discovery probes real providers, and limitations are returned as
structured reasons instead of guessed results.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .embeddings import (
    EmbeddingError,
    FakeEmbeddingProvider,
    OllamaEmbeddingProvider,
    build_embedding_provider,
    gemini_uses_prompt_tasks,
    validate_embedding_vector,
)
from .settings import ConfigurationError, RagSettings

OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434"
MAX_LAB_DIMENSIONS = 2000
MAX_LAB_TEXTS = 64
MAX_LAB_TEXT_CHARS = 8000
OLLAMA_DISCOVERY_TTL = 15.0

FAKE_DIMENSIONS = [64, 128, 256, 384, 768, 1536]

# Suggested Ollama embedding models to try pulling. These are suggestions only:
# a suggestion is never reported as installed or available until discovery
# observes it and a real embedding probe succeeds.
OLLAMA_SUGGESTIONS: Tuple[Dict[str, Any], ...] = (
    {
        "model": "nomic-embed-text",
        "dimensions": 768,
        "suitable_for": "General-purpose local text search and semantic similarity.",
    },
    {
        "model": "mxbai-embed-large",
        "dimensions": 1024,
        "suitable_for": "Higher-quality local retrieval when a larger model fits.",
    },
    {
        "model": "all-minilm",
        "dimensions": 384,
        "suitable_for": "Fast, small local embeddings for quick experiments.",
    },
    {
        "model": "snowflake-arctic-embed",
        "dimensions": 1024,
        "suitable_for": "Retrieval-focused local embeddings for longer documents.",
    },
)

KNOWN_PROVIDER_LABELS = {
    "fake": "Offline hash probe",
    "ollama": "Ollama (local)",
    "gemini": "Google Gemini",
    "sentence_transformers": "Sentence Transformers (local)",
    "openai_compat": "OpenAI-compatible",
}

_SAFE_OLLAMA_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$")
_SAFE_LOCAL_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")

_ollama_cache: Dict[str, Any] = {"base_url": "", "at": 0.0, "payload": None}
_ollama_cache_lock = threading.RLock()
_gemini_probe_cache: Dict[str, Dict[str, Any]] = {}
_gemini_probe_lock = threading.RLock()
_loaded_st_models: Dict[str, Any] = {}
_st_lock = threading.RLock()


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _now() -> float:
    return time.time()


def _round_vector(values: Sequence[float], digits: int = 6) -> List[float]:
    return [round(float(value), digits) for value in values]


def _vector_norm(values: Sequence[float]) -> float:
    return math.sqrt(sum(float(value) * float(value) for value in values))


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> Optional[float]:
    """Cosine similarity for two same-length vectors; None when incompatible."""

    if not left or not right or len(left) != len(right):
        return None
    left_norm = _vector_norm(left)
    right_norm = _vector_norm(right)
    if left_norm <= 0 or right_norm <= 0:
        return None
    dot = sum(a * b for a, b in zip(left, right))
    return round(max(-1.0, min(1.0, dot / (left_norm * right_norm))), 6)


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


class ProviderRequestError(RuntimeError):
    """Raised when a live provider HTTP request fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        detail: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.detail = str(detail or "")[:240]


def _http_json(
    url: str,
    *,
    payload: Optional[Mapping[str, Any]] = None,
    headers: Optional[Mapping[str, str]] = None,
    timeout: float = 5.0,
    method: Optional[str] = None,
) -> Any:
    data = (
        json.dumps(dict(payload)).encode("utf-8")
        if payload is not None
        else None
    )
    request_headers = {"Accept": "application/json"}
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(dict(headers))
    request = urllib.request.Request(
        url,
        data=data,
        headers=request_headers,
        method=method or ("POST" if data is not None else "GET"),
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            raw_error = exc.read().decode("utf-8", errors="replace")
            payload_error = json.loads(raw_error)
            if isinstance(payload_error, Mapping):
                error_obj = payload_error.get("error")
                if isinstance(error_obj, Mapping):
                    detail = str(error_obj.get("message") or "")
        except Exception:  # noqa: BLE001 - error detail is best-effort only
            detail = ""
        raise ProviderRequestError(
            f"HTTP {exc.code}",
            status_code=int(exc.code),
            detail=detail,
        ) from exc
    except Exception as exc:  # noqa: BLE001 - report failure type only
        raise ProviderRequestError(type(exc).__name__) from exc


# ---------------------------------------------------------------------------
# Ollama discovery and pull progress
# ---------------------------------------------------------------------------


def ollama_base_url() -> str:
    raw = str(
        os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_HOST")
        or OLLAMA_DEFAULT_BASE_URL
    ).strip()
    if not raw.startswith(("http://", "https://")):
        raw = f"http://{raw}"
    return raw.rstrip("/")


def clear_discovery_cache() -> None:
    with _ollama_cache_lock:
        _ollama_cache.update({"base_url": "", "at": 0.0, "payload": None})
    with _gemini_probe_lock:
        _gemini_probe_cache.clear()


def _ollama_show(name: str, base_url: str, timeout: float) -> Dict[str, Any]:
    try:
        payload = _http_json(
            f"{base_url}/api/show",
            payload={"name": name},
            timeout=timeout,
        )
    except ProviderRequestError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _embedding_length_from_info(info: Mapping[str, Any]) -> Optional[int]:
    if not isinstance(info, Mapping):
        return None
    for key, value in info.items():
        if str(key).endswith("embedding_length") and isinstance(value, int):
            if value > 0:
                return int(value)
    return None


def _probe_ollama_embed(
    model: str, base_url: str, timeout: float
) -> Tuple[Optional[int], str]:
    try:
        payload = _http_json(
            f"{base_url}/api/embed",
            payload={"model": model, "input": "dimension probe"},
            timeout=timeout,
        )
        raw = payload.get("embeddings") if isinstance(payload, dict) else None
        if isinstance(raw, list) and raw and isinstance(raw[0], list):
            vector = raw[0]
        else:
            legacy = _http_json(
                f"{base_url}/api/embeddings",
                payload={"model": model, "prompt": "dimension probe"},
                timeout=timeout,
            )
            vector = legacy.get("embedding") if isinstance(legacy, dict) else None
        if not isinstance(vector, list) or not vector:
            return None, "The model did not return an embedding vector."
        try:
            values = validate_embedding_vector(vector, provider="Ollama")
        except EmbeddingError as exc:
            return None, str(exc)
        return len(values), ""
    except Exception as exc:  # noqa: BLE001 - honest failure reason
        return None, f"Embedding probe failed ({type(exc).__name__})."


def discover_ollama_models(
    *,
    base_url: Optional[str] = None,
    probe: bool = True,
    timeout: float = 1.5,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Discover installed Ollama models and verify embedding capability."""

    base = (base_url or ollama_base_url()).rstrip("/")
    with _ollama_cache_lock:
        cached = _ollama_cache.get("payload")
        if (
            use_cache
            and cached is not None
            and _ollama_cache.get("base_url") == base
            and _now() - float(_ollama_cache.get("at") or 0.0)
            < OLLAMA_DISCOVERY_TTL
        ):
            return json.loads(json.dumps(cached))

    result: Dict[str, Any] = {
        "provider": "ollama",
        "provider_label": KNOWN_PROVIDER_LABELS["ollama"],
        "local": True,
        "reachable": False,
        "available": False,
        "auth_failed": False,
        "error_code": "",
        "reason": "",
        "setup": (
            "Start Ollama on this machine, then refresh models. Models are "
            "only shown as available after they are installed and can "
            "actually generate an embedding."
        ),
        "models": [],
        "suggested": [dict(item) for item in OLLAMA_SUGGESTIONS],
    }
    try:
        payload = _http_json(f"{base}/api/tags", timeout=timeout)
    except ProviderRequestError as exc:
        result["error_code"] = "provider_unavailable"
        result["reason"] = (
            "Local Ollama is not reachable right now "
            f"({type(exc.__cause__).__name__ if exc.__cause__ else exc})."
        )
        with _ollama_cache_lock:
            _ollama_cache.update(
                {"base_url": base, "at": _now(), "payload": result}
            )
        return result

    entries = payload.get("models") if isinstance(payload, dict) else None
    result["reachable"] = True
    installed: List[Dict[str, Any]] = []
    if isinstance(entries, list):
        for entry in entries[:24]:
            if not isinstance(entry, Mapping):
                continue
            name = str(entry.get("name") or entry.get("model") or "").strip()
            if not name:
                continue
            details = entry.get("details") if isinstance(entry.get("details"), Mapping) else {}
            show = _ollama_show(name, base, timeout)
            capabilities = (
                show.get("capabilities")
                if isinstance(show.get("capabilities"), list)
                else None
            )
            model_info = (
                show.get("model_info")
                if isinstance(show.get("model_info"), Mapping)
                else {}
            )
            reference_dim = _embedding_length_from_info(model_info)
            embedding_capability = None
            if capabilities is not None:
                embedding_capability = "embedding" in {
                    str(item).lower() for item in capabilities
                }
            vector_dim: Optional[int] = None
            probe_note = ""
            if probe and embedding_capability is not False:
                vector_dim, probe_note = _probe_ollama_embed(
                    name, base, timeout
                )
            available = vector_dim is not None
            if available:
                suitable = (
                    "Local private embeddings served by Ollama on this machine."
                )
                reason = ""
            elif embedding_capability is False:
                suitable = "Installed local model, but not an embedding model."
                reason = (
                    "Ollama reports this model does not support embeddings."
                )
            else:
                suitable = "Installed local model; embedding support was not confirmed."
                reason = probe_note or (
                    "Embedding capability could not be confirmed."
                )
            family = str(details.get("family") or "")
            installed.append(
                {
                    "id": f"ollama:{name}",
                    "provider": "ollama",
                    "provider_label": KNOWN_PROVIDER_LABELS["ollama"],
                    "model": name,
                    "local": True,
                    "installed": True,
                    "available": available,
                    "reason": reason,
                    "dimensions": vector_dim or reference_dim,
                    "reference_dimensions": reference_dim,
                    "dimensions_verified": bool(vector_dim),
                    "max_dimensions": vector_dim or reference_dim,
                    "supported_dimensions": None,
                    "family": family,
                    "size_bytes": (
                        int(entry.get("size"))
                        if isinstance(entry.get("size"), int)
                        else None
                    ),
                    "suitable_for": suitable,
                    "architecture": family or "Ollama model",
                    "token_level_vectors": False,
                }
            )
    result["models"] = installed
    result["available"] = any(item["available"] for item in installed)
    if not result["available"]:
        result["reason"] = (
            "Ollama is reachable, but no installed model confirmed embedding "
            "support. Pull an embedding model such as nomic-embed-text."
        )
    installed_names = {item["model"] for item in installed}
    installed_bases = {name.split(":")[0] for name in installed_names}
    result["suggested"] = [
        dict(item)
        for item in OLLAMA_SUGGESTIONS
        if item["model"] not in installed_names
        and item["model"] not in installed_bases
    ]
    with _ollama_cache_lock:
        _ollama_cache.update({"base_url": base, "at": _now(), "payload": result})
    return result


# ---------------------------------------------------------------------------
# Ollama model pull jobs with real progress
# ---------------------------------------------------------------------------


class OllamaPullRegistry:
    """Bounded in-memory registry of Ollama pull progress jobs."""

    def __init__(self, max_jobs: int = 32):
        self.max_jobs = max_jobs
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._order: List[str] = []
        self._lock = threading.RLock()

    def _update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.update(changes)
                job["updated_at"] = _now()

    def start(
        self,
        model: str,
        *,
        owner: str,
        base_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        cleaned = str(model or "").strip()
        if not _SAFE_OLLAMA_MODEL.match(cleaned) or ".." in cleaned:
            raise ValueError("Invalid Ollama model name.")
        job_id = f"pull_{int(_now() * 1000)}_{abs(hash((owner, cleaned))) % 100000}"
        job = {
            "job_id": job_id,
            "owner": owner,
            "model": cleaned,
            "status": "queued",
            "completed": 0,
            "total": 0,
            "percent": 0.0,
            "detail": "",
            "error": "",
            "started_at": _now(),
            "updated_at": _now(),
            "finished_at": None,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.append(job_id)
            while len(self._order) > self.max_jobs:
                victim = self._order.pop(0)
                self._jobs.pop(victim, None)
        base = (base_url or ollama_base_url()).rstrip("/")
        thread = threading.Thread(
            target=self._run,
            args=(job_id, cleaned, base),
            daemon=True,
            name=f"ollama-pull-{job_id}",
        )
        thread.start()
        return self.public(job_id, owner=owner) or {}

    def _run(self, job_id: str, model: str, base_url: str) -> None:
        self._update(job_id, status="pulling", detail="Starting download")
        request = urllib.request.Request(
            f"{base_url}/api/pull",
            data=json.dumps({"name": model, "stream": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                for raw_line in response:
                    if isinstance(raw_line, bytes):
                        line = raw_line.decode("utf-8", errors="replace").strip()
                    else:
                        line = str(raw_line).strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(event, Mapping):
                        continue
                    if event.get("error"):
                        self._update(
                            job_id,
                            status="failed",
                            error=str(event.get("error"))[:300],
                            finished_at=_now(),
                        )
                        return
                    status = str(event.get("status") or "").strip()
                    completed = event.get("completed")
                    total = event.get("total")
                    changes: Dict[str, Any] = {}
                    if status:
                        changes["detail"] = status[:160]
                    if isinstance(completed, (int, float)):
                        changes["completed"] = int(completed)
                    if isinstance(total, (int, float)):
                        changes["total"] = int(total)
                    if isinstance(completed, (int, float)) and isinstance(
                        total, (int, float)
                    ) and total > 0:
                        changes["percent"] = round(
                            max(0.0, min(100.0, completed / total * 100)), 1
                        )
                    if status.lower() == "success":
                        changes["status"] = "success"
                        changes["percent"] = 100.0
                        changes["finished_at"] = _now()
                    self._update(job_id, **changes)
            with self._lock:
                job = self._jobs.get(job_id)
                if job is not None and job.get("status") == "pulling":
                    job.update(
                        {
                            "status": "success",
                            "percent": 100.0,
                            "detail": "Model downloaded",
                            "finished_at": _now(),
                        }
                    )
            clear_discovery_cache()
        except Exception as exc:  # noqa: BLE001 - surfaced in job status
            self._update(
                job_id,
                status="failed",
                error=f"Download failed ({type(exc).__name__}).",
                finished_at=_now(),
            )

    def public(
        self, job_id: str, *, owner: str
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.get("owner") != owner:
                return None
            return {
                key: value
                for key, value in job.items()
                if key != "owner"
            }


# ---------------------------------------------------------------------------
# Gemini discovery
# ---------------------------------------------------------------------------

_GEMINI_KNOWN_DIMENSIONS = {
    "gemini-embedding-001": 3072,
    "gemini-embedding-2": 3072,
    "text-embedding-004": 768,
    "embedding-001": 768,
    "gemini-embedding-exp-03-07": 3072,
}


def gemini_api_key() -> str:
    return str(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()


def _gemini_models(api_key: str, timeout: float) -> List[Dict[str, Any]]:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models"
        f"?key={urllib.parse.quote(api_key)}&pageSize=1000"
    )
    payload = _http_json(url, timeout=timeout)
    entries = payload.get("models") if isinstance(payload, dict) else None
    models: List[Dict[str, Any]] = []
    if not isinstance(entries, list):
        return models
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "").removeprefix("models/")
        methods = entry.get("supportedGenerationMethods")
        supported = (
            isinstance(methods, list)
            and any(
                str(method) in {"embedContent", "batchEmbedContents"}
                for method in methods
            )
        )
        if not name or not (supported or "embedding" in name.lower()):
            continue
        raw_dim = entry.get("outputDimensionality")
        if not isinstance(raw_dim, int) or raw_dim <= 0:
            raw_dim = _GEMINI_KNOWN_DIMENSIONS.get(name)
        native_dim = (
            int(raw_dim) if isinstance(raw_dim, int) and raw_dim > 0 else None
        )
        models.append(
            {
                "model": name,
                "display_name": str(entry.get("displayName") or name),
                "native_dimensions": native_dim,
                "default_dimensions": (
                    min(native_dim, MAX_LAB_DIMENSIONS)
                    if native_dim is not None
                    else None
                ),
                "max_dimensions": MAX_LAB_DIMENSIONS,
                "input_token_limit": (
                    int(entry["inputTokenLimit"])
                    if isinstance(entry.get("inputTokenLimit"), int)
                    else None
                ),
            }
        )
    return models


def _probe_gemini_embedding(
    model: str, *, dimensions: int = 768
) -> Tuple[Optional[int], str]:
    """Verify one Gemini model with a real embedding request (cached briefly)."""

    key = gemini_api_key()
    if not key:
        return None, "Google Gemini credentials are not configured on this server."
    if not _env_flag("ALLOW_LIVE_PROVIDER_CALLS"):
        return (
            None,
            "Live provider calls are disabled on this server.",
        )
    now = _now()
    with _gemini_probe_lock:
        cached = _gemini_probe_cache.get(model)
        if cached is not None and now - float(cached.get("at") or 0.0) < 60.0:
            return cached.get("dimensions"), str(cached.get("reason") or "")
    try:
        result = generate_embeddings(
            "gemini",
            model,
            ["NEXUS embedding availability probe"],
            dimensions=dimensions,
        )
        probed: Optional[int] = int(result["dimensions"])
        reason = ""
    except Exception as exc:  # noqa: BLE001 - honest, sanitized availability
        message = str(exc).replace(key, "[redacted]") if key else str(exc)
        probed = None
        reason = (
            message or f"Gemini embedding probe failed ({type(exc).__name__})."
        )[:240]
    with _gemini_probe_lock:
        _gemini_probe_cache[model] = {
            "at": now,
            "dimensions": probed,
            "reason": reason,
        }
    return probed, reason


def discover_gemini_models(*, timeout: float = 5.0) -> Dict[str, Any]:
    key = gemini_api_key()
    live_allowed = _env_flag("ALLOW_LIVE_PROVIDER_CALLS")
    result: Dict[str, Any] = {
        "provider": "gemini",
        "provider_label": KNOWN_PROVIDER_LABELS["gemini"],
        "local": False,
        "configured": bool(key),
        "live_allowed": live_allowed,
        "reachable": False,
        "available": False,
        "auth_failed": False,
        "error_code": "",
        "reason": "",
        "setup": (
            "Get an API key from Google AI Studio, set it in the server "
            "environment, enable live provider calls, then refresh models. "
            "An OAuth access token is not a Gemini API key."
        ),
        "models": [],
    }
    if not key:
        result["error_code"] = "credentials_missing"
        result["reason"] = (
            "Google Gemini credentials are not configured on this server."
        )
        return result
    try:
        discovered = _gemini_models(key, timeout)
    except ProviderRequestError as exc:
        status = exc.status_code
        if status in {401, 403}:
            result["auth_failed"] = True
            result["error_code"] = "authentication_failed"
            result["reason"] = (
                f"Google Gemini authentication failed (HTTP {status}). "
                "The configured credential is invalid, expired, or is not a "
                "Google AI Studio API key."
            )
        elif status == 429:
            result["error_code"] = "rate_limited"
            result["reason"] = (
                "Google Gemini rate-limited the model-list request (HTTP 429)."
            )
        else:
            result["error_code"] = "provider_unavailable"
            result["reason"] = (
                "Could not list Gemini embedding models"
                + (f" ({exc})." if str(exc) else ".")
            )
        return result
    except Exception as exc:  # noqa: BLE001 - honest availability
        result["error_code"] = "provider_unavailable"
        result["reason"] = (
            f"Could not list Gemini embedding models ({type(exc).__name__})."
        )
        return result
    result["reachable"] = True
    models: List[Dict[str, Any]] = []
    for index, item in enumerate(discovered):
        native_dimensions = item.get("native_dimensions")
        capped = bool(
            isinstance(native_dimensions, int)
            and native_dimensions > MAX_LAB_DIMENSIONS
        )
        note_parts: List[str] = []
        if capped:
            note_parts.append(
                f"This model natively outputs up to {native_dimensions} "
                f"dimensions; this app caps embeddings at {MAX_LAB_DIMENSIONS} "
                "and requests the reduced output size."
            )
        probed_dimensions: Optional[int] = None
        probe_reason = ""
        if not live_allowed:
            probe_reason = (
                "Gemini credentials are configured, but live provider calls "
                "are disabled on this server."
            )
        elif index >= 6:
            probe_reason = (
                "Not probed during discovery because many models were "
                "listed. Use Test connection to verify it."
            )
        else:
            probed_dimensions, probe_reason = _probe_gemini_embedding(
                str(item["model"])
            )
        if probe_reason:
            note_parts.append(probe_reason)
        models.append(
            {
                "id": f"gemini:{item['model']}",
                "provider": "gemini",
                "provider_label": KNOWN_PROVIDER_LABELS["gemini"],
                "model": item["model"],
                "local": False,
                "installed": True,
                "available": probed_dimensions is not None,
                "dimensions_verified": probed_dimensions is not None,
                "reason": " ".join(note_parts),
                "dimensions": (
                    probed_dimensions
                    if probed_dimensions is not None
                    else item.get("default_dimensions")
                ),
                "native_dimensions": native_dimensions,
                "max_dimensions": item.get("max_dimensions") or MAX_LAB_DIMENSIONS,
                "supported_dimensions": None,
                "suitable_for": "Cloud embeddings for general semantic search.",
                "architecture": "Google Gemini embedding model",
                "token_level_vectors": False,
                "input_token_limit": item.get("input_token_limit"),
            }
        )
    result["models"] = models
    result["available"] = any(item["available"] for item in models)
    if not models:
        result["error_code"] = "model_unavailable"
        result["reason"] = (
            "The Gemini account returned no embedding-capable models."
        )
    elif not result["available"]:
        if not live_allowed:
            result["error_code"] = "live_calls_disabled"
            result["reason"] = (
                "Gemini models were discovered, but live provider calls are "
                "disabled on this server."
            )
        else:
            result["error_code"] = "model_unavailable"
            probe_reasons = [
                str(item.get("reason") or "")
                for item in models
                if str(item.get("reason") or "")
            ]
            result["reason"] = (
                "Gemini models were discovered, but none passed a real "
                "embedding probe."
                + (f" {probe_reasons[0]}" if probe_reasons else "")
            )
    return result


# ---------------------------------------------------------------------------
# OpenAI-compatible discovery
# ---------------------------------------------------------------------------


def openai_compat_config() -> Dict[str, str]:
    base_url = str(
        os.getenv("EMBEDDING_BASE_URL")
        or os.getenv("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).strip().rstrip("/")
    api_key = str(
        os.getenv("EMBEDDING_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or ""
    ).strip()
    model = str(
        os.getenv("OPENAI_EMBEDDING_MODEL")
        or os.getenv("EMBEDDING_MODEL_NAME")
        or ""
    ).strip()
    return {"base_url": base_url, "api_key": api_key, "model": model}


_OPENAI_KNOWN_DIMENSIONS = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
}


def discover_openai_compat_models(*, timeout: float = 5.0) -> Dict[str, Any]:
    config = openai_compat_config()
    result: Dict[str, Any] = {
        "provider": "openai_compat",
        "provider_label": KNOWN_PROVIDER_LABELS["openai_compat"],
        "local": False,
        "configured": bool(config["api_key"]),
        "reachable": False,
        "available": False,
        "auth_failed": False,
        "error_code": "",
        "reason": "",
        "setup": (
            "Configure an OpenAI-compatible embeddings endpoint and key on the "
            "server to embed with it. Credentials are never shown here."
        ),
        "models": [],
    }
    if not config["api_key"]:
        result["error_code"] = "credentials_missing"
        result["reason"] = (
            "No OpenAI-compatible embeddings credentials are configured."
        )
        return result
    headers = {"Authorization": f"Bearer {config['api_key']}"}
    discovered: List[str] = []
    try:
        payload = _http_json(
            f"{config['base_url']}/models", headers=headers, timeout=timeout
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list):
            for item in data:
                if isinstance(item, Mapping):
                    model_id = str(item.get("id") or "").strip()
                    if model_id and (
                        "embed" in model_id.lower()
                        or model_id == config["model"]
                    ):
                        discovered.append(model_id)
        result["reachable"] = True
    except ProviderRequestError as exc:
        if exc.status_code in {401, 403}:
            result["auth_failed"] = True
            result["error_code"] = "authentication_failed"
            result["reason"] = (
                "OpenAI-compatible endpoint authentication failed "
                f"(HTTP {exc.status_code})."
            )
            return result
        if not config["model"]:
            result["error_code"] = "provider_unavailable"
            result["reason"] = (
                "Could not list models from the configured endpoint "
                f"({exc})."
            )
            return result
        discovered = [config["model"]]
        result["reason"] = (
            "The endpoint did not return a model list; showing only the "
            "configured embedding model."
        )
    if config["model"] and config["model"] not in discovered:
        discovered.append(config["model"])
    models: List[Dict[str, Any]] = []
    candidates = sorted(set(discovered))[:24]
    for index, model_id in enumerate(candidates):
        reference = _OPENAI_KNOWN_DIMENSIONS.get(model_id)
        available = False
        probe_dimensions: Optional[int] = None
        probe_reason = ""
        if index >= 8:
            probe_reason = (
                "Not probed during discovery because this endpoint listed "
                "many models. Use Test connection to verify it."
            )
        else:
            try:
                probe = _openai_compat_embed(
                    model_id,
                    ["dimension probe"],
                    None,
                    timeout=min(float(timeout), 5.0),
                )
                probe_dimensions = len(probe[0])
                available = True
            except EmbeddingError as exc:
                probe_reason = str(exc)
        models.append(
            {
                "id": f"openai_compat:{model_id}",
                "provider": "openai_compat",
                "provider_label": KNOWN_PROVIDER_LABELS["openai_compat"],
                "model": model_id,
                "local": False,
                "installed": True,
                "available": available,
                "reason": probe_reason,
                "dimensions": probe_dimensions or reference,
                "dimensions_verified": probe_dimensions is not None,
                "max_dimensions": MAX_LAB_DIMENSIONS,
                "supported_dimensions": None,
                "suitable_for": (
                    "Embeddings from any OpenAI-compatible endpoint you have "
                    "configured."
                ),
                "architecture": "OpenAI-compatible embedding endpoint",
                "token_level_vectors": False,
            }
        )
    result["models"] = models
    result["available"] = any(item["available"] for item in models)
    if not models:
        result["error_code"] = "model_unavailable"
        result["reason"] = (
            "The configured endpoint returned no embedding models."
        )
    elif not result["available"] and not result["reason"]:
        result["error_code"] = "model_unavailable"
        result["reason"] = (
            "Embedding models were listed, but none confirmed embedding "
            "support with a probe."
        )
    return result


# ---------------------------------------------------------------------------
# Sentence Transformers discovery
# ---------------------------------------------------------------------------


def _sentence_transformers_module() -> Any:
    try:
        import sentence_transformers  # type: ignore[import-not-found]

        return sentence_transformers
    except Exception:  # noqa: BLE001 - optional local dependency
        return None


def _huggingface_cache_models() -> List[str]:
    roots: List[Path] = []
    for env_name in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        value = os.getenv(env_name)
        if value:
            roots.append(Path(value))
    hf_home = os.getenv("HF_HOME")
    if hf_home:
        roots.append(Path(hf_home) / "hub")
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    found: List[str] = []
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir()):
                name = entry.name
                if not name.startswith("models--"):
                    continue
                parts = name.split("--")
                if len(parts) >= 3:
                    model_id = "/".join(parts[1:])
                else:
                    continue
                if model_id not in found:
                    found.append(model_id)
        except OSError:
            continue
    return found


def discover_sentence_transformers() -> Dict[str, Any]:
    module = _sentence_transformers_module()
    result: Dict[str, Any] = {
        "provider": "sentence_transformers",
        "provider_label": KNOWN_PROVIDER_LABELS["sentence_transformers"],
        "local": True,
        "installed": module is not None,
        "reachable": module is not None,
        "available": False,
        "auth_failed": False,
        "error_code": "",
        "reason": "",
        "setup": (
            "Install the optional sentence-transformers runtime and cache a "
            "local embedding model to use local Sentence Transformers."
        ),
        "models": [],
    }
    if module is None:
        result["error_code"] = "dependency_missing"
        result["reason"] = (
            "The local Sentence Transformers runtime is not installed on "
            "this server."
        )
        return result
    configured = [
        item.strip()
        for item in str(os.getenv("SENTENCE_TRANSFORMERS_MODELS") or "").split(",")
        if item.strip()
    ]
    candidates: List[str] = []
    for item in configured + _huggingface_cache_models():
        if item not in candidates and _SAFE_LOCAL_MODEL.match(item):
            candidates.append(item)
    models: List[Dict[str, Any]] = []
    for model_id in candidates[:20]:
        models.append(
            {
                "id": f"sentence_transformers:{model_id}",
                "provider": "sentence_transformers",
                "provider_label": KNOWN_PROVIDER_LABELS["sentence_transformers"],
                "model": model_id,
                "local": True,
                "installed": True,
                "available": False,
                "test_required": True,
                "reason": (
                    "Cached locally. Use Test connection to load the model "
                    "and confirm it can generate embeddings."
                ),
                "dimensions": None,
                "max_dimensions": MAX_LAB_DIMENSIONS,
                "supported_dimensions": None,
                "suitable_for": (
                    "Local Sentence Transformers model; dimensions are read "
                    "from the loaded model after testing."
                ),
                "architecture": "Sentence Transformers model",
                "token_level_vectors": True,
            }
        )
    result["models"] = models
    if not models:
        result["error_code"] = "model_unavailable"
        result["reason"] = (
            "The runtime is installed, but no local Sentence Transformers "
            "models were found in the Hugging Face cache."
        )
    return result


# ---------------------------------------------------------------------------
# Unified discovery
# ---------------------------------------------------------------------------


def _fake_model() -> Dict[str, Any]:
    return {
        "id": "fake:fake-hash-v1",
        "provider": "fake",
        "provider_label": KNOWN_PROVIDER_LABELS["fake"],
        "display_name": "Offline Test Embedding (Non-semantic)",
        "model": "fake-hash-v1",
        "local": True,
        "installed": True,
        "available": True,
        "reason": "",
        "dimensions": 128,
        "supported_dimensions": list(FAKE_DIMENSIONS),
        "max_dimensions": max(FAKE_DIMENSIONS),
        "suitable_for": (
            "Deterministic plumbing checks. Shares words, not meaning; not a "
            "semantic model."
        ),
        "architecture": "Hashed bag-of-words (offline test probe)",
        "token_level_vectors": False,
        "offline_probe": True,
    }


def discover_models(
    *,
    use_cache: bool = True,
    timeout: float = 1.5,
) -> Dict[str, Any]:
    providers = [
        discover_ollama_models(use_cache=use_cache, timeout=timeout),
        discover_gemini_models(),
        discover_sentence_transformers(),
        discover_openai_compat_models(),
    ]
    models: List[Dict[str, Any]] = [_fake_model()]
    for provider in providers:
        models.extend(provider.get("models", []))
    for item in models:
        try:
            item["explanation"] = model_explanation(
                str(item.get("provider") or ""),
                str(item.get("model") or ""),
            )
        except Exception:  # noqa: BLE001 - explanation is best-effort
            item["explanation"] = {}
    return {
        "available": True,
        "providers": providers,
        "models": models,
        "offline_probe": {
            "provider": "fake",
            "model": "fake-hash-v1",
            "dimensions": list(FAKE_DIMENSIONS),
        },
        "note": (
            "Availability is measured by discovery and live probes. Suggested "
            "models are not shown as installed until they exist locally."
        ),
    }


# ---------------------------------------------------------------------------
# Model validation and explanations
# ---------------------------------------------------------------------------


def validate_dimensions(value: Optional[int], *, default: int = 128) -> int:
    if value is None:
        return default
    try:
        dimensions = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("dimensions must be an integer.") from exc
    if dimensions < 8 or dimensions > MAX_LAB_DIMENSIONS:
        raise ValueError(
            f"dimensions must be between 8 and {MAX_LAB_DIMENSIONS}."
        )
    return dimensions


def validate_model_spec(provider: str, model: str) -> Tuple[str, str]:
    cleaned_provider = str(provider or "").strip().lower()
    cleaned_model = str(model or "").strip()
    if cleaned_provider not in KNOWN_PROVIDER_LABELS:
        raise ValueError(f"Unsupported embedding provider: {cleaned_provider or '<empty>'}.")
    if not cleaned_model:
        raise ValueError("model is required.")
    if len(cleaned_model) > 200:
        raise ValueError("model name is too long.")
    if cleaned_provider == "ollama" and not _SAFE_OLLAMA_MODEL.match(cleaned_model):
        raise ValueError("Invalid Ollama model name.")
    if cleaned_provider == "sentence_transformers":
        if not _SAFE_LOCAL_MODEL.match(cleaned_model) or ".." in cleaned_model:
            raise ValueError("Invalid Sentence Transformers model name.")
    if cleaned_provider == "fake" and cleaned_model != "fake-hash-v1":
        raise ValueError("Unknown offline probe model.")
    return cleaned_provider, cleaned_model


def model_explanation(provider: str, model: str) -> Dict[str, Any]:
    if provider == "fake":
        return {
            "architecture": "Hashed bag-of-words probe",
            "processing": (
                "Lowercased words and adjacent word pairs are hashed into "
                "vector positions with signed counts, then the vector is "
                "scaled to unit length."
            ),
            "pooling": (
                "No neural pooling: contributions are added directly into "
                "the vector dimensions."
            ),
            "normalization": "L2-normalized by construction.",
            "token_level_vectors": False,
        }
    if provider == "ollama":
        details = discover_ollama_models(use_cache=True).get("models", [])
        entry = next(
            (item for item in details if item.get("model") == model), None
        )
        family = (entry or {}).get("family") or "the model's architecture"
        return {
            "architecture": f"GGUF model ({family}) served by Ollama",
            "processing": (
                "The text is tokenized by the model's tokenizer, passed "
                "through the neural encoder, and reduced to one vector. "
                "Ollama's API returns only the final vector, not token-level "
                "representations."
            ),
            "pooling": (
                "Pooling and projection are defined inside the model. Ollama "
                "does not expose which pooling layer was applied."
            ),
            "normalization": (
                "Depends on the model; the observed vector length is measured "
                "for each result."
            ),
            "token_level_vectors": False,
        }
    if provider == "gemini":
        task_note = (
            "This model expects retrieval task instructions in the prompt: "
            "documents are sent as title/text and queries as a search task."
            if gemini_uses_prompt_tasks(model)
            else "This model accepts task_type hints: NEXUS requests "
            "RETRIEVAL_DOCUMENT for chunks and RETRIEVAL_QUERY for queries."
        )
        return {
            "architecture": "Google Gemini embedding model",
            "processing": (
                "Text is tokenized and encoded into a dense vector. Google "
                "exposes only the final embedding; token-level vectors and "
                f"boundaries are not returned. {task_note}"
            ),
            "pooling": (
                "The provider performs pooling and projection internally; it "
                "is not exposed through the API."
            ),
            "normalization": (
                "Depends on the model and requested output size; the observed "
                "vector length is measured."
            ),
            "token_level_vectors": False,
        }
    if provider == "sentence_transformers":
        return _sentence_transformer_explanation(model)
    return {
        "architecture": "OpenAI-compatible embedding endpoint",
        "processing": (
            "The endpoint tokenizes and encodes the text internally and "
            "returns only the final embedding vector."
        ),
        "pooling": (
            "Pooling is decided by the remote provider and is not exposed."
        ),
        "normalization": (
            "Depends on the provider; the observed vector length is measured."
        ),
        "token_level_vectors": False,
    }


def _sentence_transformer_explanation(model_id: str) -> Dict[str, Any]:
    loaded = _loaded_st_models.get(model_id)
    pooling = "Unknown until the model is loaded."
    architecture = "Sentence Transformers model"
    if loaded is not None:
        sentence_model = loaded.get("model")
        try:
            first = sentence_model[0] if sentence_model is not None else None
            modes: List[str] = []
            for attr, label in (
                ("pooling_mode_mean_tokens", "mean pooling"),
                ("pooling_mode_max_tokens", "max pooling"),
                ("pooling_mode_cls_token", "CLS token pooling"),
                ("pooling_mode_weightedmean_tokens", "weighted mean pooling"),
                ("pooling_mode_lasttoken", "last-token pooling"),
            ):
                if bool(getattr(first, attr, False)):
                    modes.append(label)
            pooling = ", ".join(modes) or "Not reported by the loaded model."
            auto_model = getattr(first, "auto_model", None)
            config = getattr(auto_model, "config", None)
            model_type = getattr(config, "model_type", None)
            if model_type:
                architecture = f"Transformer encoder ({model_type})"
        except Exception:  # noqa: BLE001 - best-effort introspection only
            pooling = "Not reported by the loaded model."
    return {
        "architecture": architecture,
        "processing": (
            "Tokens are encoded by the Transformer stack into contextual "
            "token representations, then pooled into one sentence embedding."
        ),
        "pooling": pooling,
        "normalization": (
            "Sentence Transformers returns raw pooled vectors; normalization "
            "depends on encode settings. The observed vector length is measured."
        ),
        "token_level_vectors": True,
    }


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def _load_sentence_transformer(model_id: str) -> Any:
    with _st_lock:
        cached = _loaded_st_models.get(model_id)
        if cached is not None:
            return cached["model"]
        module = _sentence_transformers_module()
        if module is None:
            raise EmbeddingError(
                "The local Sentence Transformers runtime is not installed."
            )
        try:
            model = module.SentenceTransformer(model_id, local_files_only=True)
        except Exception as exc:  # noqa: BLE001 - honest failure
            raise EmbeddingError(
                "Could not load this local Sentence Transformers model "
                f"({type(exc).__name__})."
            ) from exc
        _loaded_st_models[model_id] = {"model": model, "loaded_at": _now()}
        return model


def _gemini_embed(
    model: str, texts: Sequence[str], dimensions: int
) -> List[List[float]]:
    settings = RagSettings(
        embedding_provider="gemini",
        embedding_adapter="google",
        embedding_model=model,
        embedding_dim=dimensions,
        allow_live_calls=True,
    )
    try:
        provider = build_embedding_provider(settings)
    except ConfigurationError as exc:
        raise EmbeddingError(str(exc)) from exc
    return provider.embed_documents(list(texts))


def _openai_compat_embed(
    model: str,
    texts: Sequence[str],
    dimensions: Optional[int],
    *,
    timeout: float = 30.0,
) -> List[List[float]]:
    config = openai_compat_config()
    if not config["api_key"]:
        raise EmbeddingError(
            "No OpenAI-compatible embeddings credentials are configured."
        )
    payload: Dict[str, Any] = {
        "model": model,
        "input": list(texts),
        "encoding_format": "float",
    }
    if dimensions is not None:
        payload["dimensions"] = int(dimensions)
    try:
        response = _http_json(
            f"{config['base_url']}/embeddings",
            payload=payload,
            headers={"Authorization": f"Bearer {config['api_key']}"},
            timeout=timeout,
        )
    except ProviderRequestError as exc:
        raise EmbeddingError(
            f"OpenAI-compatible embedding request failed ({exc})."
        ) from exc
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, list) or len(data) != len(texts):
        raise EmbeddingError(
            "OpenAI-compatible endpoint returned a malformed response."
        )
    ordered = sorted(
        (item for item in data if isinstance(item, Mapping)),
        key=lambda item: int(item.get("index", 0) or 0),
    )
    vectors: List[List[float]] = []
    for item in ordered:
        raw = item.get("embedding")
        if not isinstance(raw, list) or not raw:
            raise EmbeddingError(
                "OpenAI-compatible endpoint returned no embedding values."
            )
        try:
            vector = [float(value) for value in raw]
        except (TypeError, ValueError) as exc:
            raise EmbeddingError(
                "OpenAI-compatible endpoint returned malformed vector values."
            ) from exc
        if not all(math.isfinite(value) for value in vector):
            raise EmbeddingError(
                "OpenAI-compatible endpoint returned non-finite vector values."
            )
        vectors.append(vector)
    lengths = {len(vector) for vector in vectors}
    if len(lengths) != 1:
        raise EmbeddingError(
            "OpenAI-compatible endpoint returned inconsistent dimensions."
        )
    return vectors


def _sentence_transformer_embed(
    model_id: str, texts: Sequence[str]
) -> List[List[float]]:
    model = _load_sentence_transformer(model_id)
    try:
        encoded = model.encode(list(texts), convert_to_numpy=False)
    except Exception as exc:  # noqa: BLE001 - honest failure
        raise EmbeddingError(
            f"Sentence Transformers encode failed ({type(exc).__name__})."
        ) from exc
    vectors: List[List[float]] = []
    for row in encoded:
        try:
            vector = [float(value) for value in row]
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingError(
                "Sentence Transformers returned a malformed vector."
            ) from exc
        if not vector or not all(math.isfinite(value) for value in vector):
            raise EmbeddingError(
                "Sentence Transformers returned no usable vector."
            )
        vectors.append(vector)
    if len(vectors) != len(texts):
        raise EmbeddingError(
            "Sentence Transformers returned an unexpected number of vectors."
        )
    return vectors


def generate_embeddings(
    provider: str,
    model: str,
    texts: Sequence[str],
    *,
    dimensions: Optional[int] = None,
) -> Dict[str, Any]:
    """Generate real embeddings for one validated model. Never fabricates."""

    cleaned_provider, cleaned_model = validate_model_spec(provider, model)
    items = [str(text) for text in texts]
    if not items:
        raise EmbeddingError("At least one text is required.")
    if len(items) > MAX_LAB_TEXTS:
        raise EmbeddingError(
            f"At most {MAX_LAB_TEXTS} texts can be embedded per request."
        )
    if any(len(item) > MAX_LAB_TEXT_CHARS for item in items):
        raise EmbeddingError(
            f"Each text must be at most {MAX_LAB_TEXT_CHARS} characters."
        )

    default_dim = (
        max(FAKE_DIMENSIONS) if cleaned_provider == "fake" else MAX_LAB_DIMENSIONS
    )
    requested_dim: Optional[int] = None
    if dimensions is not None:
        try:
            requested_dim = validate_dimensions(dimensions, default=default_dim)
        except ValueError as exc:
            raise EmbeddingError(str(exc)) from exc

    started = time.perf_counter()
    if cleaned_provider == "fake":
        dim = requested_dim or 128
        vectors = FakeEmbeddingProvider(dim).embed_documents(items)
    elif cleaned_provider == "ollama":
        if requested_dim is not None:
            raise EmbeddingError(
                "Ollama models define their own dimensions; omit dimensions."
            )
        try:
            provider_impl = OllamaEmbeddingProvider(
                cleaned_model, base_url=ollama_base_url()
            )
            vectors = provider_impl.embed_documents(items)
        except EmbeddingError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingError(
                f"Ollama embedding request failed ({type(exc).__name__})."
            ) from exc
    elif cleaned_provider == "gemini":
        if not _env_flag("ALLOW_LIVE_PROVIDER_CALLS"):
            raise EmbeddingError(
                "Live provider calls are disabled on this server."
            )
        if not gemini_api_key():
            raise EmbeddingError(
                "Google Gemini credentials are not configured on this server."
            )
        dim = requested_dim or 1536
        try:
            vectors = _gemini_embed(cleaned_model, items, dim)
        except (EmbeddingError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingError(
                f"Gemini embedding request failed ({type(exc).__name__})."
            ) from exc
    elif cleaned_provider == "openai_compat":
        vectors = _openai_compat_embed(
            cleaned_model, items, requested_dim
        )
    else:
        vectors = _sentence_transformer_embed(cleaned_model, items)
    latency_ms = round((time.perf_counter() - started) * 1000, 3)

    if not isinstance(vectors, (list, tuple)) or len(vectors) != len(items):
        raise EmbeddingError(
            "The provider returned an unexpected number of vectors."
        )
    validated_vectors = [
        validate_embedding_vector(
            vector, provider="The provider"
        )
        for vector in vectors
    ]
    vectors = validated_vectors
    lengths = {len(vector) for vector in vectors}
    if not lengths or 0 in lengths or len(lengths) != 1:
        raise EmbeddingError(
            "The provider returned vectors with inconsistent dimensions."
        )
    actual_dimensions = lengths.pop()
    if requested_dim is not None and cleaned_provider != "ollama":
        if actual_dimensions != requested_dim:
            raise EmbeddingError(
                f"The provider returned {actual_dimensions} dimensions; "
                f"requested {requested_dim}."
            )
    if cleaned_provider == "ollama":
        # Cross-check the observed vector size against the dimension Ollama
        # reports for the model when that metadata is exposed. Show metadata
        # is optional (older servers or restricted mocks may not provide it),
        # so an unavailable /api/show response never blocks a valid vector.
        show = _ollama_show(cleaned_model, ollama_base_url(), 2.0)
        model_info = (
            show.get("model_info") if isinstance(show, Mapping) else None
        )
        reported_dimensions = _embedding_length_from_info(
            model_info if isinstance(model_info, Mapping) else {}
        )
        if (
            reported_dimensions is not None
            and reported_dimensions != actual_dimensions
        ):
            raise EmbeddingError(
                f"Ollama returned {actual_dimensions} dimensions, but the "
                f"model reports {reported_dimensions}."
            )
    norms = [_vector_norm(vector) for vector in vectors]
    explanation = model_explanation(cleaned_provider, cleaned_model)
    return {
        "provider": cleaned_provider,
        "provider_label": KNOWN_PROVIDER_LABELS[cleaned_provider],
        "model": cleaned_model,
        "model_id": f"{cleaned_provider}:{cleaned_model}",
        "local": cleaned_provider in {"ollama", "sentence_transformers", "fake"},
        "vectors": vectors,
        "vector_previews": [_round_vector(vector[:12]) for vector in vectors],
        "dimensions": actual_dimensions,
        "requested_dimensions": requested_dim,
        "norms": [round(norm, 6) for norm in norms],
        "observed_unit_length": all(
            abs(norm - 1.0) <= 1e-3 for norm in norms
        ),
        "latency_ms": latency_ms,
        "explanation": explanation,
        "offline_probe": cleaned_provider == "fake",
    }


# ---------------------------------------------------------------------------
# Tokenization
# ---------------------------------------------------------------------------

_REGEX_TOKEN = re.compile(r"[a-z0-9]+")


def _regex_tokens(text: str) -> List[Dict[str, Any]]:
    tokens: List[Dict[str, Any]] = []
    for index, match in enumerate(_REGEX_TOKEN.finditer(text.casefold())):
        tokens.append(
            {
                "index": index,
                "text": match.group(0),
                "start": match.start(),
                "end": match.end(),
                "id": None,
                "special": False,
            }
        )
    return tokens


def _tiktoken_encoding(model: str) -> Tuple[Any, str]:
    try:
        import tiktoken
    except Exception:  # noqa: BLE001 - optional dependency
        return None, ""
    override = str(os.getenv("EMBEDDING_TOKENIZER_ENCODING") or "").strip()
    try:
        if override:
            return tiktoken.get_encoding(override), override
        return tiktoken.encoding_for_model(model), model
    except Exception:  # noqa: BLE001 - unknown model encoding
        return None, ""


def _tiktoken_tokens(text: str, encoding: Any) -> List[Dict[str, Any]]:
    ids = encoding.encode(text)
    tokens: List[Dict[str, Any]] = []
    cursor = 0
    for index, token_id in enumerate(ids):
        try:
            raw = encoding.decode_single_token_bytes(int(token_id))
            piece = raw.decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            piece = ""
        start = text.find(piece, cursor) if piece else -1
        end = start + len(piece) if start >= 0 else -1
        if start >= 0:
            cursor = end
        tokens.append(
            {
                "index": index,
                "text": piece,
                "start": start if start >= 0 else None,
                "end": end if start >= 0 else None,
                "id": int(token_id),
                "special": False,
            }
        )
    return tokens


def _gemini_count_tokens(model: str, text: str) -> Tuple[Optional[int], str]:
    key = gemini_api_key()
    if not key:
        return None, ""
    if not _env_flag("ALLOW_LIVE_PROVIDER_CALLS"):
        return None, ""
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(model)}:countTokens?key={urllib.parse.quote(key)}"
    )
    try:
        payload = _http_json(
            url, payload={"contents": [{"parts": [{"text": text}]}]}, timeout=8.0
        )
    except ProviderRequestError:
        return None, ""
    total = payload.get("totalTokens") if isinstance(payload, dict) else None
    return (int(total) if isinstance(total, int) else None), ""


def _sentence_transformer_tokens(
    model_id: str, text: str
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    try:
        model = _load_sentence_transformer(model_id)
        tokenizer = getattr(model, "tokenizer", None)
        if tokenizer is None:
            raise ValueError("The loaded model exposes no tokenizer.")
        encoded = tokenizer(
            text,
            return_offsets_mapping=True,
            add_special_tokens=True,
        )
        ids = list(encoded.get("input_ids") or [])
        offsets = list(encoded.get("offset_mapping") or [])
        raw_tokens = tokenizer.convert_ids_to_tokens(ids)
        tokens: List[Dict[str, Any]] = []
        for index, token_id in enumerate(ids):
            start = end = None
            if index < len(offsets):
                pair = offsets[index]
                if isinstance(pair, (list, tuple)) and len(pair) == 2:
                    start, end = int(pair[0]), int(pair[1])
            special = bool(
                start == 0 and end == 0 or token_id in set(
                    getattr(tokenizer, "all_special_ids", []) or []
                )
            )
            tokens.append(
                {
                    "index": index,
                    "text": str(raw_tokens[index]),
                    "start": None if special else start,
                    "end": None if special else end,
                    "id": int(token_id),
                    "special": special,
                }
            )
        vocab_size = (
            int(tokenizer.vocab_size)
            if isinstance(getattr(tokenizer, "vocab_size", None), int)
            else None
        )
        return tokens, {
            "tokenizer_class": type(tokenizer).__name__,
            "vocab_size": vocab_size,
        }
    except Exception as exc:  # noqa: BLE001 - honest limitation
        return [], {"error": type(exc).__name__}


def tokenize_text(provider: str, model: str, text: str) -> Dict[str, Any]:
    cleaned_provider, cleaned_model = validate_model_spec(provider, model)
    content = str(text or "")
    if len(content) > MAX_LAB_TEXT_CHARS:
        raise ValueError(
            f"text must be at most {MAX_LAB_TEXT_CHARS} characters."
        )
    base: Dict[str, Any] = {
        "provider": cleaned_provider,
        "model": cleaned_model,
        "text": content,
        "available": False,
        "tokens": [],
        "token_count": None,
        "tokenizer": "",
        "reason": "",
        "note": "",
    }
    if not content.strip():
        base["reason"] = "Enter or select some text to tokenize."
        return base

    if cleaned_provider == "fake":
        tokens = _regex_tokens(content)
        base.update(
            {
                "available": True,
                "tokens": tokens,
                "token_count": len(tokens),
                "tokenizer": "offline probe regex tokenizer",
                "reason": "",
                "note": (
                    "This is the offline probe's own simple tokenizer "
                    "(lowercased word runs), not a neural subword tokenizer. "
                    "It has no token IDs."
                ),
            }
        )
        return base

    if cleaned_provider == "sentence_transformers":
        tokens, meta = _sentence_transformer_tokens(cleaned_model, content)
        if tokens:
            base.update(
                {
                    "available": True,
                    "tokens": tokens,
                    "token_count": len(tokens),
                    "tokenizer": str(meta.get("tokenizer_class") or "tokenizer"),
                    "vocab_size": meta.get("vocab_size"),
                    "reason": "",
                    "note": (
                        "Tokens and IDs come from the loaded model's actual "
                        "tokenizer. Special tokens are marked."
                    ),
                }
            )
        else:
            base["reason"] = (
                "The model's tokenizer could not be loaded or inspected."
            )
        return base

    if cleaned_provider == "gemini":
        count, _reason = _gemini_count_tokens(cleaned_model, content)
        if count is not None:
            base["token_count"] = count
            base["tokenizer"] = "Gemini tokenizer (count only)"
            base["reason"] = (
                "Google reports the token count, but the Gemini API does not "
                "expose token boundaries or token IDs, so no token boxes are "
                "fabricated here."
            )
        elif not gemini_api_key():
            base["reason"] = (
                "Google Gemini credentials are not configured, so the "
                "tokenizer cannot be inspected."
            )
        else:
            base["reason"] = (
                "The Gemini API does not expose token boundaries or token IDs. "
                "Live token counting is unavailable or disabled."
            )
        return base

    if cleaned_provider == "ollama":
        details = discover_ollama_models(use_cache=True).get("models", [])
        entry = next(
            (item for item in details if item.get("model") == cleaned_model),
            None,
        )
        family = (entry or {}).get("family") or ""
        if family:
            base["tokenizer"] = f"{family} tokenizer (reported by Ollama metadata)"
        base["reason"] = (
            "Ollama returns final embeddings only: its HTTP API does not "
            "expose token boundaries or token IDs for installed models."
        )
        return base

    encoding, encoding_name = _tiktoken_encoding(cleaned_model)
    if encoding is not None:
        tokens = _tiktoken_tokens(content, encoding)
        base.update(
            {
                "available": True,
                "tokens": tokens,
                "token_count": len(tokens),
                "tokenizer": encoding_name,
                "reason": "",
                "note": (
                    "Tokens and IDs come from the tiktoken encoding matched "
                    "to this OpenAI-compatible model."
                ),
            }
        )
        return base
    base["reason"] = (
        "This OpenAI-compatible endpoint does not publish its tokenizer and "
        "no matching local tokenizer is configured, so token IDs cannot be "
        "shown without guessing."
    )
    return base


# ---------------------------------------------------------------------------
# Similarity and perturbation influence
# ---------------------------------------------------------------------------


def similarity_experiment(
    provider: str,
    model: str,
    sentences: Sequence[str],
    *,
    dimensions: Optional[int] = None,
) -> Dict[str, Any]:
    cleaned = [str(item).strip() for item in sentences if str(item).strip()]
    if len(cleaned) < 2:
        raise ValueError("Provide at least two non-empty sentences.")
    if len(cleaned) > 6:
        raise ValueError("At most six sentences can be compared at once.")
    result = generate_embeddings(
        provider, model, cleaned, dimensions=dimensions
    )
    vectors = result["vectors"]
    matrix: List[List[Optional[float]]] = []
    pairs: List[Dict[str, Any]] = []
    for i, left in enumerate(vectors):
        row: List[Optional[float]] = []
        for j, right in enumerate(vectors):
            score = cosine_similarity(left, right)
            row.append(score)
            if j > i and score is not None:
                pairs.append(
                    {
                        "a": i,
                        "b": j,
                        "similarity": score,
                    }
                )
        matrix.append(row)
    return {
        "available": True,
        "provider": result["provider"],
        "provider_label": result["provider_label"],
        "model": result["model"],
        "model_id": result["model_id"],
        "dimensions": result["dimensions"],
        "latency_ms": result["latency_ms"],
        "sentences": [
            {
                "index": index,
                "text": text,
                "vector_preview": result["vector_previews"][index],
                "vector_values": result["vectors"][index],
                "norm": result["norms"][index],
            }
            for index, text in enumerate(cleaned)
        ],
        "matrix": matrix,
        "pairs": pairs,
        "observed_unit_length": result["observed_unit_length"],
        "explanation": result["explanation"],
        "offline_probe": result["offline_probe"],
        "note": (
            "Cosine similarity measures the angle between two vectors from "
            "the same model: 1 points the same way, 0 is orthogonal and -1 is "
            "opposite. Scores depend on the model and task; there are no "
            "universal good or bad thresholds."
        ),
    }


def _fallback_words(text: str) -> List[Dict[str, Any]]:
    words: List[Dict[str, Any]] = []
    for index, match in enumerate(re.finditer(r"\S+", text)):
        token = re.sub(r"^[^\w]+|[^\w]+$", "", match.group(0))
        if not token:
            continue
        start = match.start() + match.group(0).find(token)
        words.append(
            {
                "index": index,
                "text": token,
                "start": start,
                "end": start + len(token),
                "id": None,
                "special": False,
            }
        )
    return words


def influence_analysis(
    provider: str,
    model: str,
    text: str,
    *,
    dimensions: Optional[int] = None,
    token_index: Optional[int] = None,
    word: Optional[str] = None,
) -> Dict[str, Any]:
    content = str(text or "")
    if not content.strip():
        raise ValueError("text is required.")
    if len(content) > MAX_LAB_TEXT_CHARS:
        raise ValueError(
            f"text must be at most {MAX_LAB_TEXT_CHARS} characters."
        )
    tokenization = tokenize_text(provider, model, content)
    tokens = [
        token
        for token in tokenization.get("tokens", [])
        if not token.get("special")
    ]
    source = "tokenizer" if tokenization.get("available") else "word"
    if not tokens:
        tokens = _fallback_words(content)
        source = "word"
    if not tokens:
        raise ValueError("No words or tokens were found to remove.")
    chosen: Optional[Dict[str, Any]] = None
    if token_index is not None:
        try:
            index = int(token_index)
        except (TypeError, ValueError) as exc:
            raise ValueError("token_index must be an integer.") from exc
        if 0 <= index < len(tokens):
            chosen = tokens[index]
    elif word:
        target = str(word).strip().casefold()
        chosen = next(
            (token for token in tokens if token["text"].casefold() == target),
            None,
        )
    if chosen is None:
        chosen = tokens[0]

    start = chosen.get("start")
    end = chosen.get("end")
    if not isinstance(start, int) or not isinstance(end, int) or end <= start:
        # Fall back to locating the token text in the original string.
        needle = str(chosen.get("text") or "")
        found = content.casefold().find(needle.casefold())
        if found < 0:
            raise ValueError("The selected token could not be located in the text.")
        start, end = found, found + len(needle)
    masked = (content[:start] + content[end:]).strip()
    masked = re.sub(r"\s{2,}", " ", masked)
    if not masked:
        raise ValueError(
            "Removing this token leaves no text; choose a longer sentence."
        )
    result = generate_embeddings(
        provider,
        model,
        [content, masked],
        dimensions=dimensions,
    )
    original, modified = result["vectors"][0], result["vectors"][1]
    similarity = cosine_similarity(original, modified)
    deltas = [abs(a - b) for a, b in zip(original, modified)]
    top_deltas = sorted(
        range(len(deltas)), key=lambda index: deltas[index], reverse=True
    )[:8]
    return {
        "available": True,
        "method": "removal perturbation",
        "source": source,
        "provider": result["provider"],
        "provider_label": result["provider_label"],
        "model": result["model"],
        "model_id": result["model_id"],
        "dimensions": result["dimensions"],
        "latency_ms": result["latency_ms"],
        "token": {
            "index": chosen["index"],
            "text": chosen["text"],
            "start": start,
            "end": end,
            "id": chosen.get("id"),
        },
        "original_text": content,
        "masked_text": masked,
        "original_vector_preview": result["vector_previews"][0],
        "masked_vector_preview": result["vector_previews"][1],
        "original_vector_values": original,
        "masked_vector_values": modified,
        "cosine_similarity": similarity,
        "distance": (
            round(1.0 - similarity, 6) if similarity is not None else None
        ),
        "l2_distance": round(
            math.sqrt(sum(delta * delta for delta in deltas)), 6
        ),
        "max_abs_delta": round(max(deltas), 6) if deltas else 0.0,
        "changed_dimensions": [
            {
                "index": index,
                "original": round(original[index], 6),
                "masked": round(modified[index], 6),
                "delta": round(modified[index] - original[index], 6),
            }
            for index in top_deltas
        ],
        "explanation": result["explanation"],
        "note": (
            "This is an approximate influence analysis: the token is removed "
            "and the text is embedded again. A lower cosine similarity means "
            "that word influenced this chunk's vector more strongly. It is "
            "not an exact attribution, and no single vector dimension belongs "
            "to a word."
        ),
    }


def token_representations(
    provider: str,
    model: str,
    text: str,
) -> Dict[str, Any]:
    """Return actual token-level representations only when the model exposes them."""

    cleaned_provider, cleaned_model = validate_model_spec(provider, model)
    if cleaned_provider != "sentence_transformers":
        return {
            "available": False,
            "reason": (
                "This provider exposes only the final chunk embedding, not "
                "internal token representations. Use the perturbation "
                "experiment to explore which words influence the final vector."
            ),
            "tokens": [],
        }
    content = str(text or "")
    if not content.strip():
        raise ValueError("text is required.")
    try:
        model_obj = _load_sentence_transformer(cleaned_model)
        first = model_obj[0]
        auto_model = first.auto_model
        tokenizer = model_obj.tokenizer
        import torch  # type: ignore[import-not-found]

        encoded = tokenizer(content, return_tensors="pt")
        with torch.no_grad():
            output = auto_model(**encoded, output_hidden_states=True)
        hidden = output.last_hidden_state[0]
        ids = encoded["input_ids"][0].tolist()
        raw_tokens = tokenizer.convert_ids_to_tokens(ids)
        tokens: List[Dict[str, Any]] = []
        for index, token_id in enumerate(ids):
            row = hidden[index].detach().tolist()
            tokens.append(
                {
                    "index": index,
                    "text": str(raw_tokens[index]),
                    "id": int(token_id),
                    "dimensions": len(row),
                    "vector_preview": [round(float(v), 5) for v in row[:8]],
                    "norm": round(_vector_norm(row), 5),
                }
            )
        return {
            "available": True,
            "provider": cleaned_provider,
            "model": cleaned_model,
            "tokens": tokens,
            "note": (
                "These are the model's actual contextual hidden states before "
                "pooling. Pooling combines them into the final chunk vector."
            ),
        }
    except Exception as exc:  # noqa: BLE001 - honest limitation
        return {
            "available": False,
            "reason": (
                "Token-level representations could not be extracted from this "
                f"model ({type(exc).__name__}). Use the perturbation experiment."
            ),
            "tokens": [],
        }
