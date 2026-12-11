"""NEXUS M4 retrieval-augmented generation package."""

from .citations import build_citations, citation_key, format_context
from .embeddings import (
    BudgetedEmbeddingProvider,
    EmbeddingBudgetExceeded,
    EmbeddingError,
    FakeEmbeddingProvider,
    LiveProviderBlocked,
    build_embedding_provider,
)
from .manifest import Manifest, ManifestError, load_manifest, manifest_summary
from .models import (
    Chunk,
    DocumentSpec,
    LoadedDocument,
    RetrievalHit,
    RetrievalOutcome,
    TextBlock,
)
from .retrieval import (
    FaissRetriever,
    FallbackRetriever,
    InMemoryRetriever,
    PgVectorRetriever,
    RetrievalError,
    build_retriever,
)
from .settings import ConfigurationError, RagSettings
from .tool import KnowledgeBaseTool, build_kb_tool, build_runtime_kb_tool

__all__ = [
    "BudgetedEmbeddingProvider",
    "Chunk",
    "ConfigurationError",
    "DocumentSpec",
    "EmbeddingBudgetExceeded",
    "EmbeddingError",
    "FakeEmbeddingProvider",
    "FaissRetriever",
    "FallbackRetriever",
    "InMemoryRetriever",
    "KnowledgeBaseTool",
    "LiveProviderBlocked",
    "LoadedDocument",
    "Manifest",
    "ManifestError",
    "PgVectorRetriever",
    "RagSettings",
    "RetrievalError",
    "RetrievalHit",
    "RetrievalOutcome",
    "TextBlock",
    "build_citations",
    "build_embedding_provider",
    "build_kb_tool",
    "build_retriever",
    "build_runtime_kb_tool",
    "citation_key",
    "format_context",
    "load_manifest",
    "manifest_summary",
]
