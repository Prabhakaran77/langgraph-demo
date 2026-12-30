"""AI Agent Studio service composition and FastAPI route registration."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ..db import PROJECT_ROOT
from ..rag.access import RetrievalAccess
from ..rag.settings import RagSettings
from ..session_context import set_studio_session_id
from . import inspector_kb
from .analytics import inspect_analytics
from .errors import StudioNotFoundError, StudioRequestError
from .evaluation import (
    GOLD_SET_REL,
    evaluation_report,
    inspect_datasets,
    run_evaluation,
)
from .experiments import ExperimentStore, compare_experiments
from .infrastructure import inspect_infrastructure
from .llm import inspect_llm
from .memory import (
    inspect_checkpoints,
    inspect_memory_records,
    inspect_session,
    inspect_sessions,
)
from .rag_lab import StudioRagLab, UploadStore
from .security import inspect_security, inspect_text
from .tools import inspect_tools
from .traces import TraceRecorder, TraceStore
from .workflow import inspect_workflow


class UploadRequest(BaseModel):
    filename: str
    content: Optional[str] = None
    content_base64: Optional[str] = None


class UploadBatchItem(BaseModel):
    filename: str
    content: Optional[str] = None
    content_base64: Optional[str] = None


class UploadBatchRequest(BaseModel):
    documents: List[UploadBatchItem] = Field(min_length=1, max_length=20)


class InspectorReprocessRequest(BaseModel):
    operation: Optional[str] = Field(default=None, max_length=40)
    strategy: Optional[str] = Field(default=None, max_length=40)
    chunk_size: Optional[int] = Field(default=None, ge=1, le=20_000)
    chunk_overlap: Optional[int] = Field(default=None, ge=0, le=20_000)
    boundary_policy: Optional[str] = Field(default=None, max_length=40)
    provider: Optional[str] = Field(default=None, max_length=60)
    model: Optional[str] = Field(default=None, max_length=200)
    dimensions: Optional[int] = None
    note: str = Field(default="", max_length=400)


class InspectorReplaceRequest(BaseModel):
    filename: str
    content: Optional[str] = None
    content_base64: Optional[str] = None
    confirm: bool = False
    note: str = Field(default="", max_length=400)


class InspectorRollbackRequest(BaseModel):
    version_id: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=400)


class ChunkingRunRequest(BaseModel):
    document_id: str
    strategies: List[str] = Field(min_length=1, max_length=12)
    chunk_size: Optional[int] = Field(default=None, ge=1, le=20_000)
    chunk_overlap: Optional[int] = Field(default=None, ge=0, le=20_000)
    boundary_policy: Optional[str] = None


class EmbeddingCompareRequest(BaseModel):
    texts: Optional[List[str]] = None
    query: Optional[str] = None
    document_id: Optional[str] = None
    dimensions: Optional[List[int]] = None


class EmbeddingModelRequest(BaseModel):
    provider: str = Field(max_length=60)
    model: str = Field(max_length=200)
    dimensions: Optional[int] = None


class EmbeddingTokenizeRequest(EmbeddingModelRequest):
    text: str = Field(max_length=8000)


class EmbeddingGenerateRequest(EmbeddingModelRequest):
    document_id: str
    chunk_ids: Optional[List[str]] = Field(default=None, max_length=200)


class EmbeddingModelSpec(BaseModel):
    provider: str = Field(max_length=60)
    model: str = Field(max_length=200)
    dimensions: Optional[int] = None


class EmbeddingCompareModelsRequest(BaseModel):
    models: List[EmbeddingModelSpec] = Field(min_length=1, max_length=6)
    text: Optional[str] = Field(default=None, max_length=8000)
    document_id: Optional[str] = None
    chunk_id: Optional[str] = None
    dimensions: Optional[int] = None


class EmbeddingSimilarityRequest(EmbeddingModelRequest):
    sentences: List[str] = Field(min_length=2, max_length=6)


class EmbeddingInfluenceRequest(EmbeddingModelRequest):
    text: str = Field(max_length=8000)
    token_index: Optional[int] = None
    word: Optional[str] = Field(default=None, max_length=120)


class OllamaPullRequest(BaseModel):
    model: str = Field(max_length=120)


class RetrievalQueryRequest(BaseModel):
    query: str = Field(max_length=2000)
    k: int = Field(default=4, ge=1, le=20)
    source: str = "configured"
    technique: str = "basic"
    document_id: Optional[str] = None
    retrieval_top_k: Optional[int] = Field(default=None, ge=1, le=20)
    rerank_top_n: Optional[int] = Field(default=None, ge=1, le=20)
    rerank_strategy: Optional[str] = Field(default=None, max_length=40)
    enable_reranking: bool = False


class VectorSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    metric: str = Field(default="cosine", pattern="^(cosine|l2|inner_product)$")
    document_id: Optional[str] = None
    include_experiments: bool = False


class VectorSqlRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=8000)


class VectorCompareRequest(BaseModel):
    left_id: str = Field(min_length=1, max_length=160)
    right_id: str = Field(min_length=1, max_length=160)
    metric: str = Field(default="cosine", pattern="^(cosine|l2|inner_product)$")


class VectorExperimentCreateRequest(BaseModel):
    label: str = Field(default="", max_length=160)
    content: str = Field(min_length=1, max_length=8000)


class VectorExperimentUpdateRequest(BaseModel):
    label: Optional[str] = Field(default=None, max_length=160)
    content: Optional[str] = Field(default=None, max_length=8000)


class InspectorRuntimeSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=4, ge=1, le=20)


class ChunkCleanPreviewRequest(BaseModel):
    options: Optional[List[str]] = Field(default=None, max_length=20)


class ChunkCleanApplyRequest(BaseModel):
    cleaned_content: str = Field(min_length=1, max_length=2_000_000)
    options: Optional[List[str]] = Field(default=None, max_length=20)
    confirm: bool = False
    note: str = Field(default="", max_length=400)
    provider: Optional[str] = Field(default=None, max_length=80)
    model: Optional[str] = Field(default=None, max_length=160)
    dimensions: Optional[int] = Field(default=None, ge=1, le=8192)


class SecurityInspectRequest(BaseModel):
    text: str = Field(max_length=8000)


class EvaluationRunRequest(BaseModel):
    k: int = Field(default=4, ge=1, le=20)


class ExperimentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = "chunking"
    document_id: str = ""
    document_title: str = ""
    config: Dict[str, Any] = Field(default_factory=dict)
    metrics: Dict[str, Any] = Field(default_factory=dict)
    status: str = "completed"
    error: str = ""


class StudioService:
    """Composes the read-only Studio modules around one runtime."""

    def __init__(
        self,
        *,
        runtime: Any,
        store: Any = None,
        platform: Any = None,
        checkpointer: Any = None,
        traces: Optional[TraceStore] = None,
        rag: Optional[StudioRagLab] = None,
        agent_rag: Optional[StudioRagLab] = None,
        experiments: Optional[ExperimentStore] = None,
        project_root: Path = PROJECT_ROOT,
        settings: Any = None,
        manifest_path: Optional[Path] = None,
        upload_store: Any = None,
    ) -> None:
        self.runtime = runtime
        self.store = store
        self.platform = platform if platform is not None else getattr(
            runtime, "platform", None
        )
        self.project_root = Path(project_root)
        agent = getattr(runtime, "production_agent", None)
        self.checkpointer = (
            checkpointer
            if checkpointer is not None
            else (
                getattr(runtime, "checkpointer", None)
                or getattr(agent, "checkpointer", None)
            )
        )
        self.traces = traces or TraceStore()
        self.experiments = experiments or ExperimentStore()
        if rag is not None:
            self.rag = rag
            if getattr(self.rag, "platform", None) is None:
                try:
                    self.rag.platform = self.platform
                except Exception:  # noqa: BLE001 - injected test doubles may be read-only
                    pass
        else:
            retriever = (
                getattr(self.platform, "retriever", None)
                if self.platform is not None
                else None
            )
            self.rag = StudioRagLab(
                retriever=retriever,
                uploads=upload_store,
                project_root=self.project_root,
                settings=settings,
                manifest_path=manifest_path,
                platform=self.platform,
            )
        # The Agent Inspector manages the VPN Support Agent's own document
        # scope. It never reads RAG Studio's upload store or pgvector table.
        self.agent_rag = agent_rag or StudioRagLab(
            uploads=UploadStore(),
            project_root=self.project_root,
            settings=RagSettings(database_url=""),
            manifest_path=manifest_path,
        )

    # -- RAG session clearing ---------------------------------------------
    def clear_rag_session(self, access: RetrievalAccess) -> Dict[str, Any]:
        """Clear only this caller's RAG learning session artifacts."""

        rag_report = self.rag.clear_session(access)
        removed = dict(rag_report.get("removed") or {})
        errors = list(rag_report.get("errors") or [])
        experiments_removed = 0
        try:
            experiments_removed = self.experiments.delete_all_for_access(
                access.fingerprint()
            )
        except Exception:  # noqa: BLE001 - fail closed; never leak details
            errors.append("Saved experiments could not be cleared.")
        removed["experiments"] = int(experiments_removed or 0)
        cleared = bool(rag_report.get("cleared")) and not errors
        return {
            "cleared": cleared,
            "scope": "access_fingerprint",
            "removed": removed,
            "preserved": dict(rag_report.get("preserved") or {}),
            "errors": errors,
            "note": (
                "Cleared this caller's RAG learning session only: uploads, "
                "extracted content, chunks, embeddings, session vectors, and "
                "saved experiments. Shared corpus documents and other callers' "
                "data are preserved."
                if cleared
                else (
                    "The session was not fully cleared; review the errors and "
                    "try again. Shared corpus documents and other callers' "
                    "data are never removed."
                )
            ),
        }

    # -- chat tracing ------------------------------------------------------
    def begin_chat_trace(
        self,
        access: RetrievalAccess,
        *,
        session_id: str = "",
        request_id: str = "",
        turn_id: str = "",
        surface: str = "chat",
    ) -> TraceRecorder:
        model = str(getattr(self.runtime, "model_name", "") or "")
        tool_descriptions: Dict[str, str] = {}
        pricing: Optional[Dict[str, Any]] = None
        context_window: Optional[int] = None
        tools_registry = (
            getattr(self.platform, "registry", None)
            if self.platform is not None
            else None
        )
        if tools_registry is not None and hasattr(tools_registry, "public"):
            try:
                for item in tools_registry.public():
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "")
                    description = str(item.get("description") or "")
                    if name and description:
                        tool_descriptions[name] = description[:400]
            except Exception:
                pass
        providers = (
            getattr(self.platform, "providers", None)
            if self.platform is not None
            else None
        )
        if providers is not None and hasattr(providers, "public"):
            try:
                for item in providers.public():
                    if not isinstance(item, dict) or item.get("name") != model:
                        continue
                    if item.get("context_window"):
                        context_window = int(item["context_window"])
                    if (
                        item.get("input_cost_per_1k") is not None
                        or item.get("output_cost_per_1k") is not None
                    ):
                        pricing = {
                            "input_cost_per_1k": item.get("input_cost_per_1k"),
                            "output_cost_per_1k": item.get("output_cost_per_1k"),
                            "source": "configured_model_spec",
                        }
                    break
            except Exception:
                pass
        return TraceRecorder(
            self.traces,
            access_fingerprint=access.fingerprint(),
            session_id=session_id,
            request_id=request_id,
            turn_id=turn_id,
            model=model,
            surface=surface,
            tool_descriptions=tool_descriptions,
            pricing=pricing,
            context_window=context_window,
        )

    # -- overview ----------------------------------------------------------
    def overview(self, access: RetrievalAccess) -> Dict[str, Any]:
        platform = self.platform
        runtime = self.runtime
        is_admin = "admin" in set(access.acl_tags)
        rag_counts = self.rag.corpus_counts(access)
        uploads = len(self.rag.uploads.list_for_access(access.fingerprint()))
        workflow = inspect_workflow(runtime)
        if self.store is not None and hasattr(self.store, "list_sessions"):
            try:
                sessions = self.store.list_sessions(access.fingerprint(), limit=200)
            except Exception:  # noqa: BLE001 - overview is best-effort summary
                sessions = []
        else:
            sessions = []
        registry = (
            getattr(platform, "registry", None) if platform is not None else None
        )
        tool_count = 0
        if registry is not None:
            try:
                tool_count = len(registry.public())
            except Exception:  # noqa: BLE001
                tool_count = 0
        providers = (
            getattr(platform, "providers", None) if platform is not None else None
        )
        provider_count = 0
        if providers is not None:
            try:
                provider_count = len(providers.public())
            except Exception:  # noqa: BLE001
                provider_count = 0
        datasets_available = any(
            (self.project_root / rel).exists()
            for rel in (GOLD_SET_REL, "experiments/eval/answer_cases_v1.json")
        )
        return {
            "available": True,
            "model": str(getattr(runtime, "model_name", "")),
            "environment": str(getattr(runtime, "environment", "")),
            "is_admin": is_admin,
            "capabilities": {
                "rag": {
                    "available": True,
                    "manifest_available": bool(rag_counts.get("available")),
                    "corpus_document_count": int(
                        rag_counts.get("accessible_documents") or 0
                    ),
                    "upload_count": uploads,
                    "retriever_configured": bool(
                        self.rag.retriever is not None
                        and hasattr(self.rag.retriever, "search")
                    ),
                },
                "workflow": {
                    "available": bool(workflow.get("available")),
                    "node_count": int(workflow.get("node_count") or 0),
                    "edge_count": int(workflow.get("edge_count") or 0),
                    "reason": str(workflow.get("reason") or ""),
                },
                "tools": {
                    "available": registry is not None,
                    "tool_count": tool_count,
                },
                "llm": {
                    "available": platform is not None and providers is not None,
                    "provider_count": provider_count,
                },
                "memory": {
                    "available": self.store is not None,
                    "session_count": len(sessions),
                    "memory_store_available": bool(
                        platform is not None
                        and getattr(platform, "memory", None) is not None
                    ),
                },
                "security": {
                    "available": True,
                    "is_admin": is_admin,
                },
                "evaluation": {
                    "available": platform is not None,
                    "datasets_available": bool(datasets_available),
                },
                "traces": {
                    "available": True,
                    "trace_count": self.traces.count_for_access(
                        access.fingerprint()
                    ),
                    **self.traces.stats(),
                },
                "infrastructure": {"available": True},
                "analytics": {"available": True},
            },
            "process_local": True,
            "note": (
                "Counts are computed from this process and local repository "
                "data for the resolved access context."
            ),
        }


def register_studio_routes(
    app: FastAPI,
    service: StudioService,
    *,
    resolve_access: Callable[[Request], RetrievalAccess],
    enforce_rate_limit: Callable[[RetrievalAccess], None],
) -> None:
    """Register every Studio endpoint on the existing FastAPI app."""

    def context(http_request: Request) -> RetrievalAccess:
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        set_studio_session_id(
            http_request.headers.get("X-Studio-Session-Id")
        )
        return access

    @app.get("/api/studio/overview")
    def studio_overview(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.overview(access)

    # -- RAG Studio --------------------------------------------------------
    @app.get("/api/studio/rag")
    def studio_rag(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.overview(access)

    @app.get("/api/studio/rag/rerank-strategies")
    def studio_rag_rerank_strategies(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return service.rag.rerank_strategy_availability()

    @app.post("/api/studio/rag/documents")
    def studio_rag_upload(
        payload: UploadRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.upload_document(
            access,
            filename=payload.filename,
            content=payload.content,
            content_base64=payload.content_base64,
        )

    @app.post("/api/studio/rag/documents/batch")
    def studio_rag_upload_batch(
        payload: UploadBatchRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.upload_documents(
            access,
            [item.model_dump() for item in payload.documents],
        )

    @app.post("/api/studio/rag/session/clear")
    @app.delete("/api/studio/rag/session")
    def studio_rag_clear_session(http_request: Request) -> Any:
        access = context(http_request)
        payload = service.clear_rag_session(access)
        if not payload.get("cleared"):
            content = dict(payload)
            content.setdefault(
                "detail",
                (
                    "The learning session could not be fully cleared. Some "
                    "session data may remain; refresh and try again."
                ),
            )
            return JSONResponse(status_code=500, content=content)
        return payload

    @app.post("/api/studio/rag/chunking/run")
    def studio_rag_chunking(
        payload: ChunkingRunRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        document_id = str(payload.document_id or "").strip()
        if not document_id:
            raise StudioRequestError("document_id is required.")
        return service.rag.chunking_run(
            access,
            document_id=document_id,
            strategies=list(payload.strategies),
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
            boundary_policy=payload.boundary_policy,
        )

    @app.post("/api/studio/rag/embedding/compare")
    def studio_rag_embeddings(
        payload: EmbeddingCompareRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_compare(
            access,
            texts=payload.texts,
            query=payload.query,
            document_id=payload.document_id,
            dimensions=payload.dimensions,
        )

    @app.get("/api/studio/rag/embedding/models")
    def studio_rag_embedding_models(
        http_request: Request, refresh: bool = False
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_models(access, refresh=refresh)

    @app.post("/api/studio/rag/embedding/test")
    def studio_rag_embedding_test(
        payload: EmbeddingModelRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_test_connection(
            access,
            provider=payload.provider,
            model=payload.model,
            dimensions=payload.dimensions,
        )

    @app.post("/api/studio/rag/embedding/tokenize")
    def studio_rag_embedding_tokenize(
        payload: EmbeddingTokenizeRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_tokenize(
            access,
            provider=payload.provider,
            model=payload.model,
            text=payload.text,
        )

    @app.post("/api/studio/rag/embedding/token-representations")
    def studio_rag_embedding_token_representations(
        payload: EmbeddingTokenizeRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_token_representations(
            access,
            provider=payload.provider,
            model=payload.model,
            text=payload.text,
        )

    @app.post("/api/studio/rag/embedding/generate")
    def studio_rag_embedding_generate(
        payload: EmbeddingGenerateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_generate(
            access,
            document_id=payload.document_id,
            provider=payload.provider,
            model=payload.model,
            chunk_ids=payload.chunk_ids,
            dimensions=payload.dimensions,
        )

    @app.post("/api/studio/rag/embedding/compare-models")
    def studio_rag_embedding_compare_models(
        payload: EmbeddingCompareModelsRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_compare_models(
            access,
            models=[item.model_dump() for item in payload.models],
            text=payload.text,
            document_id=payload.document_id,
            chunk_id=payload.chunk_id,
            dimensions=payload.dimensions,
        )

    @app.post("/api/studio/rag/embedding/similarity")
    def studio_rag_embedding_similarity(
        payload: EmbeddingSimilarityRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_similarity(
            access,
            provider=payload.provider,
            model=payload.model,
            sentences=payload.sentences,
            dimensions=payload.dimensions,
        )

    @app.post("/api/studio/rag/embedding/influence")
    def studio_rag_embedding_influence(
        payload: EmbeddingInfluenceRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.embedding_influence(
            access,
            provider=payload.provider,
            model=payload.model,
            text=payload.text,
            token_index=payload.token_index,
            word=payload.word,
            dimensions=payload.dimensions,
        )

    @app.post("/api/studio/rag/embedding/ollama/pull")
    def studio_rag_ollama_pull(
        payload: OllamaPullRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.ollama_pull_start(access, model=payload.model)

    @app.get("/api/studio/rag/embedding/ollama/pull/{job_id}")
    def studio_rag_ollama_pull_status(
        job_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.ollama_pull_status(access, job_id=job_id)

    @app.get("/api/studio/rag/vector-store")
    def studio_rag_vector_store(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_store(access)

    @app.get("/api/studio/rag/documents/{document_id}")
    def studio_rag_document(
        document_id: str,
        http_request: Request,
        text_limit: int = Query(default=1200, ge=100, le=20_000),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.document_detail(
            access, document_id, text_limit=text_limit
        )

    @app.post("/api/studio/rag/retrieval/query")
    def studio_rag_retrieval(
        payload: RetrievalQueryRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        query = str(payload.query or "").strip()
        if not query:
            raise StudioRequestError("query is required.")
        return service.rag.retrieval_query(
            access,
            query=query,
            k=payload.k,
            source=payload.source,
            technique=payload.technique,
            document_id=payload.document_id,
            retrieval_top_k=payload.retrieval_top_k,
            rerank_top_n=payload.rerank_top_n,
            rerank_strategy=payload.rerank_strategy,
            enable_reranking=payload.enable_reranking,
        )

    # -- Vector database playground --------------------------------------
    @app.get("/api/studio/rag/vector-db")
    def studio_vector_db(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_database_overview(access)

    @app.get("/api/studio/rag/vector-db/records")
    def studio_vector_db_records(
        http_request: Request,
        document_id: Optional[str] = None,
        limit: int = Query(default=200, ge=1, le=500),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_database_records(
            access, document_id=document_id, limit=limit
        )

    @app.get("/api/studio/rag/vector-db/tables")
    def studio_vector_db_tables(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_table_list(access)

    @app.get("/api/studio/rag/vector-db/tables/{table_name}")
    def studio_vector_db_table(
        table_name: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_table_metadata(
            access, table_name=table_name
        )

    @app.get("/api/studio/rag/vector-db/tables/{table_name}/records")
    def studio_vector_db_table_records(
        table_name: str,
        http_request: Request,
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=5, le=100),
        sort_column: Optional[str] = None,
        sort_direction: str = "asc",
        search: str = "",
        filter_column: Optional[str] = None,
        filter_value: str = "",
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_table_records(
            access,
            table_name=table_name,
            page=page,
            page_size=page_size,
            sort_column=sort_column,
            sort_direction=sort_direction,
            search=search,
            filter_column=filter_column,
            filter_value=filter_value,
        )

    @app.get("/api/studio/rag/vector-db/tables/{table_name}/records/{row_id}")
    def studio_vector_db_table_record(
        table_name: str, row_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_table_record(
            access, table_name=table_name, row_id=row_id
        )

    @app.post("/api/studio/rag/vector-db/search")
    def studio_vector_db_search(
        payload: VectorSearchRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_database_search(
            access,
            query=payload.query,
            top_k=payload.top_k,
            metric=payload.metric,
            document_id=payload.document_id,
            include_experiments=payload.include_experiments,
        )

    @app.post("/api/studio/rag/vector-db/sql")
    def studio_vector_db_sql(
        payload: VectorSqlRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_database_sql(access, sql_text=payload.sql)

    @app.post("/api/studio/rag/vector-db/compare")
    def studio_vector_db_compare(
        payload: VectorCompareRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_database_compare(
            access,
            left_id=payload.left_id,
            right_id=payload.right_id,
            metric=payload.metric,
        )

    @app.get("/api/studio/rag/vector-db/experiments")
    def studio_vector_db_experiments(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_experiment_list(access)

    @app.post("/api/studio/rag/vector-db/experiments")
    def studio_vector_db_experiment_create(
        payload: VectorExperimentCreateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_experiment_create(
            access, label=payload.label, content=payload.content
        )

    @app.post("/api/studio/rag/vector-db/experiments/reset")
    def studio_vector_db_experiment_reset(
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_experiment_reset(access)

    @app.patch("/api/studio/rag/vector-db/experiments/{experiment_id}")
    def studio_vector_db_experiment_update(
        experiment_id: str,
        payload: VectorExperimentUpdateRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_experiment_update(
            access,
            experiment_id=experiment_id,
            label=payload.label,
            content=payload.content,
        )

    @app.delete("/api/studio/rag/vector-db/experiments/{experiment_id}")
    def studio_vector_db_experiment_delete(
        experiment_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rag.vector_experiment_delete(
            access, experiment_id=experiment_id
        )

    # -- Agent Inspector: Knowledge Base management & explorers ----------
    @app.get("/api/studio/inspector/kb")
    def studio_inspector_kb(
        http_request: Request,
        search: str = Query(default="", max_length=200),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.kb_overview(service.agent_rag, access, search=search)

    @app.get("/api/studio/inspector/kb/embeddings")
    def studio_inspector_kb_embeddings(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.embeddings_overview(service.rag, access)

    @app.get("/api/studio/inspector/kb/runtime-vectors")
    def studio_inspector_runtime_vectors(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.runtime_vectors(service.rag, access)

    @app.post("/api/studio/inspector/kb/runtime-search")
    def studio_inspector_runtime_search(
        payload: InspectorRuntimeSearchRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.runtime_search(
            service.rag, access, query=payload.query, k=payload.k
        )

    @app.get("/api/studio/inspector/kb/documents/{document_id}/history")
    def studio_inspector_kb_history(
        document_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.document_history(service.agent_rag, access, document_id)

    @app.get("/api/studio/inspector/kb/documents/{document_id}/versions/compare")
    def studio_inspector_kb_compare_versions(
        document_id: str,
        http_request: Request,
        left: str = Query(min_length=1, max_length=80),
        right: str = Query(min_length=1, max_length=80),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.compare_versions(
            service.agent_rag,
            access,
            document_id=document_id,
            left=left,
            right=right,
        )

    @app.post("/api/studio/inspector/kb/documents/{document_id}/reprocess")
    def studio_inspector_kb_reprocess(
        document_id: str,
        payload: InspectorReprocessRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.reprocess_document(
            service.agent_rag,
            access,
            document_id=document_id,
            operation=payload.operation,
            strategy=payload.strategy,
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
            boundary_policy=payload.boundary_policy,
            provider=payload.provider,
            model=payload.model,
            dimensions=payload.dimensions,
            note=payload.note,
        )

    @app.post("/api/studio/inspector/kb/documents/{document_id}/replace")
    def studio_inspector_kb_replace(
        document_id: str,
        payload: InspectorReplaceRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.replace_document(
            service.agent_rag,
            access,
            document_id=document_id,
            filename=payload.filename,
            content=payload.content,
            content_base64=payload.content_base64,
            confirm=payload.confirm,
            note=payload.note,
        )

    @app.post("/api/studio/inspector/kb/documents/{document_id}/rollback")
    def studio_inspector_kb_rollback(
        document_id: str,
        payload: InspectorRollbackRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.rollback_document(
            service.agent_rag,
            access,
            document_id=document_id,
            version_id=payload.version_id,
            note=payload.note,
        )

    @app.delete("/api/studio/inspector/kb/documents/{document_id}")
    def studio_inspector_kb_delete(
        document_id: str,
        http_request: Request,
        confirm: bool = Query(default=False),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.delete_document(
            service.agent_rag,
            access,
            document_id=document_id,
            confirm=confirm,
        )

    @app.get("/api/studio/inspector/kb/documents/{document_id}/file")
    def studio_inspector_kb_file(
        document_id: str,
        http_request: Request,
        download: bool = Query(default=False),
    ) -> Response:
        access = context(http_request)
        payload = inspector_kb.document_file(
            service.agent_rag, access, document_id=document_id
        )
        disposition = "attachment" if download else "inline"
        safe_name = str(payload.get("filename") or "document").replace('"', "")
        headers = {
            "Content-Disposition": f'{disposition}; filename="{safe_name}"',
            "Cache-Control": "no-store",
            "X-Nexus-Source-Collection": str(payload.get("source_collection") or ""),
            "X-Nexus-Reconstructed": (
                "true" if payload.get("reconstructed") else "false"
            ),
        }
        return Response(
            content=payload["content"],
            media_type=str(payload.get("media_type") or "application/octet-stream"),
            headers=headers,
        )

    @app.get("/api/studio/inspector/kb/documents/{document_id}/chunks")
    def studio_inspector_kb_chunks(
        document_id: str,
        http_request: Request,
        search: str = Query(default="", max_length=400),
        section: str = Query(default="", max_length=300),
        page_number: Optional[int] = Query(default=None, ge=1),
        strategy: str = Query(default="", max_length=60),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=200),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.list_chunks(
            service.agent_rag,
            access,
            document_id=document_id,
            search=search,
            section=section,
            page_number=page_number,
            strategy=strategy,
            page=page,
            page_size=page_size,
        )

    @app.get(
        "/api/studio/inspector/kb/documents/{document_id}/chunks/{chunk_id}"
    )
    def studio_inspector_kb_chunk_detail(
        document_id: str, chunk_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.chunk_detail(
            service.agent_rag, access, document_id=document_id, chunk_id=chunk_id
        )

    @app.post(
        "/api/studio/inspector/kb/documents/{document_id}/chunks/{chunk_id}"
        "/clean-preview"
    )
    def studio_inspector_kb_chunk_clean_preview(
        document_id: str,
        chunk_id: str,
        payload: ChunkCleanPreviewRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.clean_chunk_preview(
            service.agent_rag,
            access,
            document_id=document_id,
            chunk_id=chunk_id,
            options=payload.options,
        )

    @app.post(
        "/api/studio/inspector/kb/documents/{document_id}/chunks/{chunk_id}"
        "/apply-cleaning"
    )
    def studio_inspector_kb_chunk_apply_cleaning(
        document_id: str,
        chunk_id: str,
        payload: ChunkCleanApplyRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.apply_chunk_cleaning(
            service.agent_rag,
            access,
            document_id=document_id,
            chunk_id=chunk_id,
            cleaned_content=payload.cleaned_content,
            options=payload.options,
            confirm=payload.confirm,
            note=payload.note,
            provider=payload.provider,
            model=payload.model,
            dimensions=payload.dimensions,
        )

    @app.get("/api/studio/inspector/kb/documents/{document_id}/embeddings")
    def studio_inspector_kb_document_embeddings(
        document_id: str,
        http_request: Request,
        include_values: bool = Query(default=True),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspector_kb.document_embeddings(
            service.rag,
            access,
            document_id=document_id,
            include_values=include_values,
        )

    # -- Agent Inspector: execution performance & cost summary ------------
    @app.get("/api/studio/inspector/performance")
    def studio_inspector_performance(
        http_request: Request,
        session_id: str = Query(default="", max_length=120),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> Dict[str, Any]:
        access = context(http_request)
        summaries = service.traces.list_for_access(
            access.fingerprint(), limit=limit, session_id=session_id
        )
        history: List[Dict[str, Any]] = []
        total_duration = 0.0
        total_tokens = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        total_llm_calls = 0
        total_tool_calls = 0
        total_nodes = 0
        total_retries = 0
        cost_total = 0.0
        cost_available_count = 0
        status_counts: Dict[str, int] = {}
        providers_models: Dict[str, int] = {}
        for summary in summaries:
            detail = service.traces.get_for_access(
                str(summary.get("trace_id") or ""), access.fingerprint()
            )
            tokens = dict(summary.get("token_totals") or {})
            for key in total_tokens:
                try:
                    total_tokens[key] += int(tokens.get(key) or 0)
                except (TypeError, ValueError):
                    pass
            duration = float(summary.get("duration_ms") or 0.0)
            total_duration += duration
            total_llm_calls += int(summary.get("llm_calls") or 0)
            total_tool_calls += int(summary.get("tool_calls") or 0)
            total_nodes += int(summary.get("node_count") or 0)
            total_retries += int(summary.get("correction_attempts") or 0)
            status = str(summary.get("status") or "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
            cost = dict(summary.get("cost") or {})
            if cost.get("available") and cost.get("amount_usd") is not None:
                cost_total += float(cost["amount_usd"])
                cost_available_count += 1
            call_details: List[Dict[str, Any]] = []
            if detail is not None:
                debug = detail.get("debug") or {}
                for call in ((debug.get("llm") or {}).get("calls") or []):
                    if not isinstance(call, dict):
                        continue
                    provider = str(call.get("provider") or "unknown")
                    model = str(call.get("model") or "unknown")
                    key = f"{provider}/{model}"
                    providers_models[key] = providers_models.get(key, 0) + 1
                    call_details.append(
                        {
                            "id": call.get("id"),
                            "node": call.get("node"),
                            "provider": provider,
                            "model": model,
                            "status": call.get("status"),
                            "latency_ms": call.get("latency_ms"),
                            "usage": dict(call.get("usage") or {}),
                        }
                    )
            history.append(
                {
                    "trace_id": summary.get("trace_id"),
                    "request_id": summary.get("request_id"),
                    "turn_id": summary.get("turn_id"),
                    "session_id": summary.get("session_id"),
                    "status": status,
                    "started_at": summary.get("started_at"),
                    "finished_at": summary.get("finished_at"),
                    "duration_ms": duration,
                    "model": summary.get("model"),
                    "token_totals": tokens,
                    "llm_calls": int(summary.get("llm_calls") or 0),
                    "tool_calls": int(summary.get("tool_calls") or 0),
                    "correction_attempts": int(
                        summary.get("correction_attempts") or 0
                    ),
                    "verification": summary.get("verification"),
                    "cost": cost,
                    "providers_models": call_details,
                }
            )
        count = len(history)
        return {
            "available": True,
            "session_id": str(session_id or "").strip(),
            "count": count,
            "summary": {
                "traces": count,
                "total_duration_ms": round(total_duration, 2),
                "avg_duration_ms": round(total_duration / count, 2) if count else 0.0,
                "token_totals": total_tokens,
                "llm_calls": total_llm_calls,
                "tool_calls": total_tool_calls,
                "node_count": total_nodes,
                "retry_count": total_retries,
                "status_counts": status_counts,
                "providers_models": providers_models,
                "estimated_cost_usd": round(cost_total, 6)
                if cost_available_count
                else None,
                "cost_available_traces": cost_available_count,
                "cost_note": (
                    "Cost is an estimate from configured model prices and actual "
                    "reported token usage; unavailable when pricing metadata is "
                    "missing."
                ),
            },
            "history": history,
            "process_local": True,
            "scope": "access_fingerprint",
            "note": (
                "Conversation-level performance is aggregated from real traces "
                "owned by the caller; no token or cost values are invented."
            ),
        }

    # -- Workflow / Tools / LLM -------------------------------------------
    @app.get("/api/studio/workflow")
    def studio_workflow(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return inspect_workflow(service.runtime)

    @app.get("/api/studio/tools")
    def studio_tools(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_tools(service.runtime, service.traces, access)

    @app.get("/api/studio/llm")
    def studio_llm(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_llm(service.runtime, access)

    # -- Memory & State ----------------------------------------------------
    @app.get("/api/studio/memory/sessions")
    def studio_memory_sessions(
        http_request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_sessions(service.store, access, limit=limit)

    @app.get("/api/studio/memory/sessions/{session_id}")
    def studio_memory_session(
        session_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_session(service.store, access, session_id)

    @app.get("/api/studio/memory/sessions/{session_id}/checkpoints")
    def studio_memory_checkpoints(
        session_id: str,
        http_request: Request,
        limit: int = Query(default=20, ge=1, le=100),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_checkpoints(
            service.store,
            access,
            session_id,
            service.checkpointer,
            limit=limit,
        )

    @app.get("/api/studio/memory/records")
    def studio_memory_records(
        http_request: Request,
        query: str = "",
        session_id: Optional[str] = None,
        limit: int = Query(default=50, ge=1, le=200),
        k: int = Query(default=5, ge=1, le=50),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_memory_records(
            service.platform,
            access,
            query=query,
            session_id=session_id,
            limit=limit,
            k=k,
        )

    # -- Security & Guardrails --------------------------------------------
    @app.get("/api/studio/security")
    def studio_security(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_security(service.runtime, access)

    @app.post("/api/studio/security/inspect")
    def studio_security_inspect(
        payload: SecurityInspectRequest, http_request: Request
    ) -> Dict[str, Any]:
        context(http_request)
        text = str(payload.text or "")
        if not text.strip():
            raise StudioRequestError("text is required.")
        return inspect_text(service.runtime, text)

    # -- Evaluation Lab ----------------------------------------------------
    @app.get("/api/studio/evaluation/datasets")
    def studio_evaluation_datasets(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return inspect_datasets(service.project_root)

    @app.get("/api/studio/evaluation/report")
    def studio_evaluation_report_route(
        http_request: Request,
        k: int = Query(default=4, ge=1, le=20),
    ) -> Dict[str, Any]:
        context(http_request)
        return evaluation_report(service.runtime, k=k)

    @app.post("/api/studio/evaluation/run")
    def studio_evaluation_run(
        payload: EvaluationRunRequest, http_request: Request
    ) -> Dict[str, Any]:
        context(http_request)
        return run_evaluation(service.runtime, k=payload.k)

    # -- Execution Tracing -------------------------------------------------
    @app.get("/api/studio/traces")
    def studio_traces(
        http_request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        session_id: str = "",
    ) -> Dict[str, Any]:
        access = context(http_request)
        items = service.traces.list_for_access(
            access.fingerprint(),
            limit=limit,
            session_id=session_id,
            offset=offset,
        )
        total = service.traces.count_for_access(
            access.fingerprint(), session_id=session_id
        )
        return {
            "available": True,
            "traces": items,
            "count": len(items),
            "total": total,
            "limit": limit,
            "offset": offset,
            "session_id": str(session_id or "").strip(),
            "store": service.traces.stats(),
            "process_local": True,
            "scope": "access_fingerprint",
            "note": (
                "Trace summaries for the caller's access fingerprint only. "
                "Full trace detail is returned only to the same caller and "
                "keeps prompts, responses, and chunk text bounded and redacted."
            ),
        }

    @app.get("/api/studio/traces/{trace_id}")
    def studio_trace_detail(
        trace_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        detail = service.traces.get_for_access(trace_id, access.fingerprint())
        if detail is None:
            raise StudioNotFoundError("Trace not found.")
        return {
            "available": True,
            "trace": detail,
            "process_local": True,
            "scope": "access_fingerprint",
        }

    # -- Experiments -------------------------------------------------------
    @app.get("/api/studio/experiments")
    def studio_experiments(
        http_request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        kind: Optional[str] = None,
        document_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        access = context(http_request)
        items = service.experiments.list_for_access(
            access.fingerprint(),
            limit=limit,
            kind=kind,
            document_id=document_id,
        )
        return {
            "available": True,
            "experiments": items,
            "count": len(items),
            "scope": "access_fingerprint",
            "durable": True,
            "backend": "sqlite",
            "note": (
                "Experiments are stored in the existing SQLite database and "
                "scoped to the caller's access fingerprint."
            ),
        }

    @app.post("/api/studio/experiments")
    def studio_experiment_create(
        payload: ExperimentCreateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        try:
            return service.experiments.save(
                access,
                name=payload.name,
                kind=payload.kind,
                document_id=payload.document_id,
                document_title=payload.document_title,
                config=payload.config,
                metrics=payload.metrics,
                status=payload.status,
                error=payload.error,
            )
        except ValueError as exc:
            raise StudioRequestError(str(exc)) from exc

    @app.get("/api/studio/experiments/compare")
    def studio_experiment_compare(
        http_request: Request, left: str, right: str
    ) -> Dict[str, Any]:
        access = context(http_request)
        left_item = service.experiments.get_for_access(
            left, access.fingerprint()
        )
        right_item = service.experiments.get_for_access(
            right, access.fingerprint()
        )
        if left_item is None or right_item is None:
            raise StudioNotFoundError("Experiment not found.")
        return {"available": True, **compare_experiments(left_item, right_item)}

    @app.get("/api/studio/experiments/{experiment_id}")
    def studio_experiment_detail(
        experiment_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        item = service.experiments.get_for_access(
            experiment_id, access.fingerprint()
        )
        if item is None:
            raise StudioNotFoundError("Experiment not found.")
        return {"available": True, "experiment": item}

    @app.delete("/api/studio/experiments/{experiment_id}")
    def studio_experiment_delete(
        experiment_id: str, http_request: Request
    ) -> Dict[str, bool]:
        access = context(http_request)
        deleted = service.experiments.delete_for_access(
            experiment_id, access.fingerprint()
        )
        if not deleted:
            raise StudioNotFoundError("Experiment not found.")
        return {"deleted": True}

    # -- Infrastructure / Analytics ---------------------------------------
    @app.get("/api/studio/infrastructure")
    def studio_infrastructure(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_infrastructure(
            service.runtime,
            service.store,
            access,
            checkpointer=service.checkpointer,
            project_root=service.project_root,
            traces=service.traces,
        )

    @app.get("/api/studio/analytics")
    def studio_analytics(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return inspect_analytics(service.runtime, service.traces, access)
