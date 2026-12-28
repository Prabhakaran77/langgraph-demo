"""Embedding adapters with an offline fake and an explicit live-call guard."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request
from collections import OrderedDict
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


def resolve_embedding_dimensions(
    embedder: Any,
    *,
    expected_dimensions: Optional[int] = None,
    probe_text: str = "dimension probe",
) -> int:
    """Return verified vector dimensions, probing once if undiscovered.

    Providers such as Ollama only learn their output dimension from a real
    response. Ingestion asks for the dimension before it records an ingestion
    run or writes vectors, so an undiscovered provider is probed once with the
    real model. A mismatch with the configured vector store fails explicitly.
    """

    provider = str(
        getattr(embedder, "provider", "")
        or getattr(embedder, "model", "")
        or "embedding provider"
    )
    model = str(getattr(embedder, "model", "") or provider)
    dimensions = int(getattr(embedder, "dimensions", 0) or 0)
    if dimensions <= 0:
        try:
            embed_query = getattr(embedder, "embed_query", None)
            if callable(embed_query):
                raw = embed_query(probe_text)
            else:
                raw = embedder.embed_documents([probe_text])[0]
        except EmbeddingError:
            raise
        except Exception as exc:  # noqa: BLE001 - sanitized provider failure
            raise EmbeddingError(
                f"{provider} embedding probe failed ({type(exc).__name__})."
            ) from exc
        vector = validate_embedding_vector(raw, provider=provider)
        dimensions = len(vector)
        if int(getattr(embedder, "dimensions", 0) or 0) <= 0:
            try:
                embedder.dimensions = dimensions
            except Exception:  # noqa: BLE001 - read-only provider object
                pass
    if expected_dimensions is not None and dimensions != expected_dimensions:
        raise EmbeddingError(
            f"{model} produces {dimensions}-dimensional embeddings, but the "
            f"vector store is configured for {expected_dimensions} dimensions. "
            "Set EMBEDDING_DIM to match the model or choose a matching model."
        )
    return dimensions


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
        self.provider = "fake"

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


def gemini_uses_prompt_tasks(model: str) -> bool:
    """True when the Gemini model expects task instructions in the prompt."""

    return str(model or "").strip().lower().startswith("gemini-embedding-2")


def prepare_gemini_document_text(text: str, title: str = "") -> str:
    return f"title: {title or 'none'} | text: {text}"


def prepare_gemini_query_text(text: str) -> str:
    return f"task: search result | query: {text}"


def live_embedding_error_message(
    exc: Exception, provider: str = "Embedding provider"
) -> str:
    """Map a provider failure to a clear, sanitized message.

    The raw exception text is inspected only to classify the failure; it is
    never returned because it can contain request details or credentials.
    """

    text = f"{type(exc).__name__} {exc}".upper()
    if "429" in text or "RESOURCE_EXHAUSTED" in text or "QUOTA" in text:
        return (
            f"{provider} quota or rate limit exceeded; retry later or raise "
            "the API quota."
        )
    if (
        "401" in text
        or "403" in text
        or "UNAUTHENTICATED" in text
        or "PERMISSION_DENIED" in text
        or "API KEY" in text
    ):
        return (
            f"{provider} rejected the configured credentials; check the API "
            "key and its permissions."
        )
    if "404" in text or "NOT_FOUND" in text:
        return f"{provider} model is not available for this configuration."
    if "400" in text or "INVALID_ARGUMENT" in text:
        return (
            f"{provider} rejected the embedding request (invalid argument or "
            "unsupported model configuration)."
        )
    return f"{provider} request failed ({type(exc).__name__})."


class _GeminiEmbeddingProvider:
    """Gemini embeddings with model-specific task handling.

    ``gemini-embedding-2`` takes task instructions in the prompt and does not
    support the legacy ``task_type`` field. ``gemini-embedding-001`` uses
    ``task_type`` (RETRIEVAL_DOCUMENT for chunks, RETRIEVAL_QUERY for queries).
    """

    def __init__(self, model: str, dimensions: int, api_key: str) -> None:
        self.model = str(model or "").strip()
        if not self.model:
            raise ConfigurationError("Gemini embedding model is required")
        self.dimensions = int(dimensions)
        if self.dimensions <= 0:
            raise ConfigurationError("Embedding dimensions must be positive")
        self._api_key = str(api_key or "")
        if not self._api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is required for Google embeddings"
            )
        self._client: Any = None
        self.provider = "gemini"

    def _client_or_create(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _embed(self, texts: Sequence[str], *, query: bool) -> List[List[float]]:
        items = [str(text) for text in texts]
        if not items:
            return []
        from google.genai import types

        if gemini_uses_prompt_tasks(self.model):
            prepared = [
                (
                    prepare_gemini_query_text(item)
                    if query
                    else prepare_gemini_document_text(item)
                )
                for item in items
            ]
            config = types.EmbedContentConfig(
                output_dimensionality=self.dimensions
            )
        else:
            prepared = items
            config = types.EmbedContentConfig(
                task_type=(
                    "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"
                ),
                output_dimensionality=self.dimensions,
            )
        try:
            response = self._client_or_create().models.embed_content(
                model=self.model,
                contents=[
                    {"parts": [{"text": item}]} for item in prepared
                ],
                config=config,
            )
        except Exception as exc:  # noqa: BLE001 - sanitized provider error
            raise EmbeddingError(
                live_embedding_error_message(exc, "Gemini")
            ) from exc
        embeddings = getattr(response, "embeddings", None)
        if not isinstance(embeddings, list) or len(embeddings) != len(items):
            raise EmbeddingError("Gemini returned a malformed embeddings response")
        vectors: List[List[float]] = []
        for entry in embeddings:
            vectors.append(
                validate_embedding_vector(
                    getattr(entry, "values", None),
                    provider="Gemini",
                    expected_dimensions=self.dimensions,
                )
            )
        return vectors

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        return self._embed(texts, query=False)

    def embed_query(self, text: str) -> List[float]:
        return self._embed([str(text)], query=True)[0]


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
            raise EmbeddingError(live_embedding_error_message(exc)) from exc
        return self._check([list(vector) for vector in vectors])

    def embed_query(self, text: str) -> List[float]:
        try:
            vector = list(self._provider.embed_query(text))
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError(
                live_embedding_error_message(exc)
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
    elif gemini_uses_prompt_tasks(settings.embedding_model):
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is required for Google embeddings"
            )
        provider = _GeminiEmbeddingProvider(
            settings.embedding_model, settings.embedding_dim, api_key
        )
    else:
        provider = _gemini_google(settings)
    return BudgetedEmbeddingProvider(
        provider, max_tokens=settings.max_embedding_tokens
    )


class BudgetedEmbeddingProvider:
    """Count approximate tokens, cap spending, and cache repeated inputs.

    Cache hits are free: they do not call the provider and do not consume the
    embedding-token budget. Document and query embeddings are cached
    separately because providers such as Gemini embed them with different task
    instructions. Both caches are bounded LRU maps keyed by content hash.
    """

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        max_tokens: int = 300_000,
        max_cache_entries: int = 512,
    ):
        if max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        self.provider = provider
        self.max_tokens = max_tokens
        self.tokens_used = 0
        self.model = provider.model
        self.dimensions = provider.dimensions
        self.max_cache_entries = max(1, int(max_cache_entries))
        self._document_cache: "OrderedDict[str, List[float]]" = OrderedDict()
        self._query_cache: "OrderedDict[str, List[float]]" = OrderedDict()
        self.cache_hits = 0
        self.cache_misses = 0

    @staticmethod
    def _estimate(text: str) -> int:
        return max(1, len(text or "") // 4)

    @staticmethod
    def _cache_key(text: str) -> str:
        return hashlib.sha256(str(text).encode("utf-8")).hexdigest()

    def _spend(self, texts: Sequence[str]) -> None:
        self.tokens_used += sum(self._estimate(text) for text in texts)
        if self.tokens_used > self.max_tokens:
            raise EmbeddingBudgetExceeded(
                f"embedding token cap exceeded ({self.tokens_used} > "
                f"{self.max_tokens}); aborting the experiment"
            )

    def _remember(
        self, cache: "OrderedDict[str, List[float]]", key: str, vector: Sequence[float]
    ) -> None:
        cache[key] = [float(value) for value in vector]
        cache.move_to_end(key)
        while len(cache) > self.max_cache_entries:
            cache.popitem(last=False)

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        items = [text if isinstance(text, str) else str(text) for text in texts]
        if not items:
            return []
        results: List[Optional[List[float]]] = [None] * len(items)
        pending: "OrderedDict[str, str]" = OrderedDict()
        pending_indices: Dict[str, List[int]] = {}
        for index, text in enumerate(items):
            key = self._cache_key(text)
            cached = self._document_cache.get(key)
            if cached is not None:
                self._document_cache.move_to_end(key)
                results[index] = list(cached)
                self.cache_hits += 1
                continue
            if key in pending:
                self.cache_hits += 1
                pending_indices[key].append(index)
                continue
            self.cache_misses += 1
            pending[key] = text
            pending_indices[key] = [index]

        if pending:
            pending_texts = list(pending.values())
            self._spend(pending_texts)
            vectors = self.provider.embed_documents(pending_texts)
            if len(vectors) != len(pending_texts):
                raise EmbeddingError(
                    "embedding provider returned an unexpected number of vectors"
                )
            for (key, _text), vector in zip(pending.items(), vectors):
                self._remember(self._document_cache, key, vector)
                stored = list(self._document_cache[key])
                for index in pending_indices[key]:
                    results[index] = list(stored)
        return [result for result in results if result is not None]

    def embed_query(self, text: str) -> List[float]:
        key = self._cache_key(text)
        cached = self._query_cache.get(key)
        if cached is not None:
            self._query_cache.move_to_end(key)
            self.cache_hits += 1
            return list(cached)
        self.cache_misses += 1
        self._spend([text])
        vector = self.provider.embed_query(text)
        self._remember(self._query_cache, key, vector)
        return list(self._query_cache[key])
