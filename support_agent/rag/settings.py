"""Environment-backed settings for the M4 RAG path.

The settings object never prints secrets and does not load ``.env`` itself. Call
sites decide whether they want python-dotenv semantics; tests and offline work
use explicit environment variables or defaults.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from typing import Mapping

SUPPORTED_BACKENDS = {"faiss", "pgvector"}
SUPPORTED_PROVIDERS = {"fake", "gemini", "ollama"}
SUPPORTED_ADAPTERS = {"google", "openai_compat"}
SUPPORTED_STRATEGIES = {
    "fixed",
    "recursive",
    "heading",
    "sentence",
    "structure",
    "sliding_window",
    "semantic_embedding",
    "parent_child",
    "semantic",
}
SUPPORTED_RERANK_STRATEGIES = {"lexical", "cross_encoder", "llm"}
MAX_VECTOR_DIM = 2000
DEFAULT_MAX_DOCUMENT_CHARS = 2_000_000
DEFAULT_MAX_DOCUMENT_PAGES = 2_000
DEFAULT_MAX_DOCUMENT_CHUNKS = 10_000


class ConfigurationError(ValueError):
    """Raised when an M4 setting is invalid or unsafe."""


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ConfigurationError(f"expected an integer, got {value!r}") from exc


@dataclass(frozen=True)
class RagSettings:
    retrieval_backend: str = "faiss"
    fallback_enabled: bool = False
    database_url: str = field(default="", repr=False)
    test_database_url: str = field(default="", repr=False)
    k: int = 4
    rerank_enabled: bool = False
    retrieval_top_k: int = 20
    rerank_top_n: int = 4
    rerank_strategy: str = "lexical"
    schema: str = "nexus"
    strategy: str = "recursive"
    embedding_provider: str = "gemini"
    embedding_adapter: str = "google"
    embedding_model: str = "gemini-embedding-2"
    embedding_dim: int = 1536
    allow_live_calls: bool = False
    max_embedding_tokens: int = 300_000
    max_answer_turns: int = 10
    max_document_chars: int = DEFAULT_MAX_DOCUMENT_CHARS
    max_document_pages: int = DEFAULT_MAX_DOCUMENT_PAGES
    max_document_chunks: int = DEFAULT_MAX_DOCUMENT_CHUNKS
    faiss_index_path: str = "faiss_index"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "RagSettings":
        env = environ if environ is not None else os.environ
        provider = (
            env.get("EMBEDDING_PROVIDER") or "gemini"
        ).strip().lower()
        if provider == "ollama":
            default_model = (
                env.get("OLLAMA_EMBEDDING_MODEL") or "nomic-embed-text"
            ).strip()
            default_dim = 768
        else:
            default_model = "gemini-embedding-2"
            default_dim = 1536
        model = (env.get("EMBEDDING_MODEL") or default_model).strip()
        raw_base = (
            env.get("OLLAMA_BASE_URL")
            or env.get("OLLAMA_HOST")
            or "http://127.0.0.1:11434"
        ).strip()
        if not raw_base.startswith(("http://", "https://")):
            raw_base = f"http://{raw_base}"
        try:
            timeout = float(env.get("OLLAMA_TIMEOUT") or 30.0)
        except (TypeError, ValueError) as exc:
            raise ConfigurationError("OLLAMA_TIMEOUT must be a number") from exc
        settings = cls(
            retrieval_backend=(env.get("RETRIEVAL_BACKEND") or "faiss").strip().lower(),
            fallback_enabled=_bool(env.get("RETRIEVAL_FALLBACK_ENABLED"), False),
            database_url=env.get("DATABASE_URL") or "",
            test_database_url=env.get("TEST_DATABASE_URL") or "",
            k=_int(env.get("RETRIEVAL_K"), 4),
            rerank_enabled=_bool(
                env.get("RETRIEVAL_RERANK_ENABLED")
                if env.get("RETRIEVAL_RERANK_ENABLED") not in (None, "")
                else env.get("RERANK_ENABLED"),
                False,
            ),
            retrieval_top_k=_int(env.get("RETRIEVAL_TOP_K"), 20),
            rerank_top_n=_int(env.get("RERANK_TOP_N"), 4),
            rerank_strategy=(
                env.get("RERANK_STRATEGY") or "lexical"
            ).strip().lower(),
            schema=(env.get("RAG_SCHEMA") or "nexus").strip(),
            strategy=(env.get("RAG_CHUNK_STRATEGY") or "recursive").strip().lower(),
            embedding_provider=provider,
            embedding_adapter=(
                env.get("EMBEDDING_ADAPTER") or "google"
            ).strip().lower(),
            embedding_model=model,
            embedding_dim=_int(env.get("EMBEDDING_DIM"), default_dim),
            allow_live_calls=_bool(
                env.get("ALLOW_LIVE_PROVIDER_CALLS"), False
            ),
            max_embedding_tokens=_int(
                env.get("M4_MAX_EMBEDDING_TOKENS"), 300_000
            ),
            max_answer_turns=_int(env.get("M4_MAX_ANSWER_TURNS"), 10),
            max_document_chars=_int(
                env.get("RAG_MAX_DOCUMENT_CHARS"),
                DEFAULT_MAX_DOCUMENT_CHARS,
            ),
            max_document_pages=_int(
                env.get("RAG_MAX_DOCUMENT_PAGES"),
                DEFAULT_MAX_DOCUMENT_PAGES,
            ),
            max_document_chunks=_int(
                env.get("RAG_MAX_DOCUMENT_CHUNKS"),
                DEFAULT_MAX_DOCUMENT_CHUNKS,
            ),
            faiss_index_path=(
                env.get("FAISS_INDEX_PATH") or "faiss_index"
            ).strip(),
            ollama_base_url=raw_base.rstrip("/"),
            ollama_timeout_seconds=timeout,
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.retrieval_backend not in SUPPORTED_BACKENDS:
            raise ConfigurationError(
                f"RETRIEVAL_BACKEND must be one of {sorted(SUPPORTED_BACKENDS)}"
            )
        if self.embedding_provider not in SUPPORTED_PROVIDERS:
            raise ConfigurationError(
                f"EMBEDDING_PROVIDER must be one of {sorted(SUPPORTED_PROVIDERS)}"
            )
        if self.embedding_adapter not in SUPPORTED_ADAPTERS:
            raise ConfigurationError(
                f"EMBEDDING_ADAPTER must be one of {sorted(SUPPORTED_ADAPTERS)}"
            )
        if self.strategy not in SUPPORTED_STRATEGIES:
            raise ConfigurationError(
                f"RAG_CHUNK_STRATEGY must be one of {sorted(SUPPORTED_STRATEGIES)}"
            )
        if not 1 <= self.k <= 20:
            raise ConfigurationError("RETRIEVAL_K must be between 1 and 20")
        if self.rerank_strategy not in SUPPORTED_RERANK_STRATEGIES:
            raise ConfigurationError(
                "RERANK_STRATEGY must be one of "
                f"{sorted(SUPPORTED_RERANK_STRATEGIES)}"
            )
        if not 1 <= self.retrieval_top_k <= 20:
            raise ConfigurationError(
                "RETRIEVAL_TOP_K must be between 1 and 20"
            )
        if not 1 <= self.rerank_top_n <= 20:
            raise ConfigurationError("RERANK_TOP_N must be between 1 and 20")
        if self.rerank_top_n > self.retrieval_top_k:
            raise ConfigurationError(
                "RERANK_TOP_N must not exceed RETRIEVAL_TOP_K"
            )
        if not 1 <= self.embedding_dim <= MAX_VECTOR_DIM:
            raise ConfigurationError(
                f"EMBEDDING_DIM must be between 1 and {MAX_VECTOR_DIM}; "
                "3072-dimensional halfvec experiments are deferred"
            )
        if self.embedding_provider == "ollama":
            if not self.embedding_model:
                raise ConfigurationError(
                    "EMBEDDING_MODEL or OLLAMA_EMBEDDING_MODEL is required "
                    "for Ollama embeddings"
                )
            if not self.ollama_base_url.startswith(("http://", "https://")):
                raise ConfigurationError(
                    "OLLAMA_BASE_URL must be an http(s) URL"
                )
            if self.ollama_timeout_seconds <= 0:
                raise ConfigurationError("OLLAMA_TIMEOUT must be positive")
        if self.max_embedding_tokens <= 0:
            raise ConfigurationError("M4_MAX_EMBEDDING_TOKENS must be positive")
        if self.max_answer_turns <= 0:
            raise ConfigurationError("M4_MAX_ANSWER_TURNS must be positive")
        if self.max_document_chars <= 0:
            raise ConfigurationError("RAG_MAX_DOCUMENT_CHARS must be positive")
        if self.max_document_pages <= 0:
            raise ConfigurationError("RAG_MAX_DOCUMENT_PAGES must be positive")
        if self.max_document_chunks <= 0:
            raise ConfigurationError("RAG_MAX_DOCUMENT_CHUNKS must be positive")
        if self.retrieval_backend == "pgvector" and not self.database_url:
            raise ConfigurationError(
                "RETRIEVAL_BACKEND=pgvector requires DATABASE_URL"
            )

    def with_overrides(self, **changes: object) -> "RagSettings":
        updated = replace(self, **changes)
        updated.validate()
        return updated

    def public_summary(self) -> dict[str, object]:
        """Return non-secret settings suitable for logs and reports."""

        return {
            "retrieval_backend": self.retrieval_backend,
            "fallback_enabled": self.fallback_enabled,
            "k": self.k,
            "rerank_enabled": self.rerank_enabled,
            "retrieval_top_k": self.retrieval_top_k,
            "rerank_top_n": self.rerank_top_n,
            "rerank_strategy": self.rerank_strategy,
            "schema": self.schema,
            "strategy": self.strategy,
            "embedding_provider": self.embedding_provider,
            "embedding_adapter": self.embedding_adapter,
            "embedding_model": self.embedding_model,
            "embedding_dim": self.embedding_dim,
            "allow_live_calls": self.allow_live_calls,
            "max_embedding_tokens": self.max_embedding_tokens,
            "max_answer_turns": self.max_answer_turns,
            "max_document_chars": self.max_document_chars,
            "max_document_pages": self.max_document_pages,
            "max_document_chunks": self.max_document_chunks,
            "ollama_base_url": self.ollama_base_url,
            "ollama_timeout_seconds": self.ollama_timeout_seconds,
        }
