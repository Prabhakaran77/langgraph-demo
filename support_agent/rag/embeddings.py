"""Embedding adapters with an offline fake and an explicit live-call guard."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request
from typing import Any, Dict, List, Optional, Protocol, Sequence

from .settings import ConfigurationError, RagSettings

_TOKEN = re.compile(r"[a-z0-9]+")


class EmbeddingError(RuntimeError):
    """Raised when an embedding provider fails or returns a bad vector."""


def validate_embedding_vector(
    raw: Any,
    *,
    provider: str = "embedding provider",
    expected_dimensions: Optional[int] = None,
) -> List[float]:
    """Return a numeric, finite, non-empty vector or fail closed."""

    if not isinstance(raw, (list, tuple)) or not raw:
        raise EmbeddingError(f"{provider} returned no embedding vector")
    values: List[float] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise EmbeddingError(
                    f"{provider} returned malformed embedding values"
                ) from exc
        else:
            number = float(value)
        if not math.isfinite(number):
            raise EmbeddingError(
                f"{provider} returned non-finite embedding values"
            )
        values.append(number)
    if expected_dimensions is not None and len(values) != expected_dimensions:
        raise EmbeddingError(
            f"{provider} returned {len(values)} dimensions; "
            f"expected {expected_dimensions}"
        )
    return values


class LiveProviderBlocked(EmbeddingError):
    """Raised when a live provider is selected without explicit permission."""


class EmbeddingBudgetExceeded(EmbeddingError):
    """Raised when an experiment exceeds its embedding-token cap."""


class EmbeddingProvider(Protocol):
    model: str
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]: ...

    def embed_query(self, text: str) -> List[float]: ...


class FakeEmbeddingProvider:
    """Deterministic hashed bag-of-words vectors for offline tests.

    This is intentionally not a quality model. It lets the ingestion, storage,
    retrieval, citation, and API paths run without a provider call.
    """

    def __init__(self, dimensions: int = 1536, model: str = "fake-hash-v1"):
        if dimensions <= 0:
            raise ValueError("dimensions must be positive")
        self.dimensions = dimensions
        self.model = model

    def _vector(self, text: str) -> List[float]:
        values = [0.0] * self.dimensions
        tokens = _TOKEN.findall((text or "").casefold())
        features = list(tokens)
        features.extend(
            f"{first}_{second}" for first, second in zip(tokens, tokens[1:])
        )
        if not features:
            features = [hashlib.sha256((text or "").encode()).hexdigest()]
        for feature in features:
            digest = hashlib.blake2b(
                feature.encode("utf-8"), digest_size=16
            ).digest()
            index = int.from_bytes(digest[:8], "big") % self.dimensions
            sign = 1.0 if digest[8] & 1 else -1.0
            values[index] += sign
        norm = math.sqrt(sum(value * value for value in values))
        if norm == 0:
            values[0] = 1.0
            norm = 1.0
        return [value / norm for value in values]

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._vector(text)


class OllamaEmbeddingProvider:
    """Real semantic embeddings served by a local Ollama instance over HTTP.

    The provider uses only the standard library so an optional local Ollama
    install never adds a runtime dependency. It discovers the vector dimension
    from the first response and fails closed on malformed or non-finite data.
    """

    def __init__(
        self,
        model: str,
        *,
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 30.0,
    ) -> None:
        self.model = str(model or "").strip()
        if not self.model:
            raise ConfigurationError("Ollama embedding model is required")
        self.base_url = str(base_url or "").rstrip("/")
        self.timeout = float(timeout)
        self.dimensions = 0
        self.provider = "ollama"

    def _post(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                parsed = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise EmbeddingError(
                f"Ollama request failed ({type(exc).__name__})"
            ) from exc
        if not isinstance(parsed, dict):
            raise EmbeddingError("Ollama returned a malformed response")
        return parsed

    @staticmethod
    def _vector(raw: Any) -> List[float]:
        try:
            return validate_embedding_vector(raw, provider="Ollama")
        except EmbeddingError as exc:
            message = str(exc)
            if "malformed embedding values" in message:
                raise EmbeddingError(
                    "Ollama returned a malformed embedding vector"
                ) from exc
            if "non-finite" in message:
                raise EmbeddingError(
                    "Ollama returned a non-finite vector value"
                ) from exc
            raise

    def _embed(self, texts: Sequence[str]) -> List[List[float]]:
        items = [str(text) for text in texts]
        if not items:
            return []
        embeddings: Optional[List[List[float]]] = None
        try:
            payload = self._post(
                "/api/embed", {"model": self.model, "input": items}
            )
            raw = payload.get("embeddings")
            if not isinstance(raw, list) or len(raw) != len(items):
                raise EmbeddingError(
                    "Ollama returned a malformed embeddings response"
                )
            embeddings = [self._vector(vector) for vector in raw]
        except EmbeddingError:
            embeddings = None
        if embeddings is None:
            # Older Ollama servers expose /api/embeddings one prompt at a time.
            embeddings = []
            for item in items:
                payload = self._post(
                    "/api/embeddings", {"model": self.model, "prompt": item}
                )
                embeddings.append(self._vector(payload.get("embedding")))
        lengths = {len(vector) for vector in embeddings}
        if not lengths or 0 in lengths or len(lengths) != 1:
            raise EmbeddingError(
                "Ollama returned vectors with inconsistent dimensions"
            )
        discovered = lengths.pop()
        if self.dimensions and self.dimensions != discovered:
            raise EmbeddingError(
                "Ollama returned vectors with inconsistent dimensions; "
                f"expected {self.dimensions}, got {discovered}"
            )
        self.dimensions = discovered
        return embeddings

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> List[float]:
        return self._embed([str(text)])[0]


class _LangChainEmbeddingAdapter:
    def __init__(self, provider: object, model: str, dimensions: int):
        self._provider = provider
        self.model = model
        self.dimensions = dimensions

    def _check(self, vectors: List[List[float]]) -> List[List[float]]:
        return [
            validate_embedding_vector(
                vector,
                provider="embedding provider",
                expected_dimensions=self.dimensions,
            )
            for vector in vectors
        ]

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        try:
            vectors = self._provider.embed_documents(list(texts))
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError(
                f"embedding request failed: {type(exc).__name__}"
            ) from exc
        return self._check([list(vector) for vector in vectors])

    def embed_query(self, text: str) -> List[float]:
        try:
            vector = list(self._provider.embed_query(text))
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError(
                f"query embedding failed: {type(exc).__name__}"
            ) from exc
        return validate_embedding_vector(
            vector,
            provider="embedding provider",
            expected_dimensions=self.dimensions,
        )


def _gemini_google(settings: RagSettings) -> EmbeddingProvider:
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ConfigurationError("GEMINI_API_KEY is required for Google embeddings")
    provider = GoogleGenerativeAIEmbeddings(
        model=settings.embedding_model,
        google_api_key=api_key,
        output_dimensionality=settings.embedding_dim,
    )
    return _LangChainEmbeddingAdapter(  # type: ignore[return-value]
        provider, settings.embedding_model, settings.embedding_dim
    )


def _gemini_openai_compat(settings: RagSettings) -> EmbeddingProvider:
    from langchain_openai import OpenAIEmbeddings

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ConfigurationError(
            "GEMINI_API_KEY or OPENAI_API_KEY is required for the "
            "OpenAI-compatible embedding adapter"
        )
    provider = OpenAIEmbeddings(
        model=settings.embedding_model,
        dimensions=settings.embedding_dim,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        api_key=api_key,
        check_embedding_ctx_length=False,
        model_kwargs={"encoding_format": "float"},
    )
    return _LangChainEmbeddingAdapter(  # type: ignore[return-value]
        provider, settings.embedding_model, settings.embedding_dim
    )


def build_embedding_provider(settings: RagSettings) -> EmbeddingProvider:
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider(settings.embedding_dim)
    if settings.embedding_provider == "ollama":
        return OllamaEmbeddingProvider(
            settings.embedding_model or "nomic-embed-text",
            base_url=settings.ollama_base_url,
            timeout=settings.ollama_timeout_seconds,
        )
    if settings.embedding_provider != "gemini":
        raise ConfigurationError(
            f"unsupported embedding provider: {settings.embedding_provider}"
        )
    if not settings.allow_live_calls:
        raise LiveProviderBlocked(
            "live embedding calls are blocked; set "
            "ALLOW_LIVE_PROVIDER_CALLS=1 only after key rotation is confirmed"
        )
    if settings.embedding_adapter == "openai_compat":
        provider = _gemini_openai_compat(settings)
    else:
        provider = _gemini_google(settings)
    return BudgetedEmbeddingProvider(
        provider, max_tokens=settings.max_embedding_tokens
    )


class BudgetedEmbeddingProvider:
    """Count approximate tokens and fail closed when the M4 cap is reached."""

    def __init__(self, provider: EmbeddingProvider, *, max_tokens: int = 300_000):
        if max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        self.provider = provider
        self.max_tokens = max_tokens
        self.tokens_used = 0
        self.model = provider.model
        self.dimensions = provider.dimensions

    @staticmethod
    def _estimate(text: str) -> int:
        return max(1, len(text or "") // 4)

    def _spend(self, texts: Sequence[str]) -> None:
        self.tokens_used += sum(self._estimate(text) for text in texts)
        if self.tokens_used > self.max_tokens:
            raise EmbeddingBudgetExceeded(
                f"embedding token cap exceeded ({self.tokens_used} > "
                f"{self.max_tokens}); aborting the experiment"
            )

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        self._spend(texts)
        return self.provider.embed_documents(texts)

    def embed_query(self, text: str) -> List[float]:
        self._spend([text])
        return self.provider.embed_query(text)
