"""FastAPI routes for the AI Engineering Playground.

Every endpoint resolves the caller's authenticated access context and applies
the shared rate limit before touching the access-scoped store. No response
includes access fingerprints, secrets, or another caller's data.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..rag.access import RetrievalAccess
from ..session_context import (
    normalize_module_id,
    normalize_session_id,
    set_studio_session_id,
)
from .service import PlaygroundService


class ExperimentCreateRequest(BaseModel):
    lab_id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    config: Dict[str, Any] = Field(default_factory=dict)
    tags: List[str] = Field(default_factory=list)


class ExperimentUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    config: Optional[Dict[str, Any]] = None
    tags: Optional[List[str]] = None


class LabExecuteRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    config: Optional[Dict[str, Any]] = None
    experiment_id: str = ""
    name: str = Field(default="", max_length=120)
    run_async: bool = Field(default=True, alias="async")


class ExperimentExecuteRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(default="", max_length=120)
    run_async: bool = Field(default=True, alias="async")


class RetrieveCandidatesRequest(BaseModel):
    config: Optional[Dict[str, Any]] = None


class RerankCandidatesRequest(BaseModel):
    retrieval_id: str = Field(min_length=1, max_length=80)
    rerank_strategy: Optional[str] = Field(default=None, max_length=40)


class CompareRequest(BaseModel):
    run_ids: List[str] = Field(default_factory=list)
    experiment_ids: List[str] = Field(default_factory=list)


class ProgressRequest(BaseModel):
    lab_id: str = Field(min_length=1, max_length=80)
    steps: List[str] = Field(min_length=1)
    merge: bool = False


class DocumentUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    content: Optional[str] = None
    content_base64: Optional[str] = None
    chunk_strategy: str = Field(default="recursive", max_length=40)
    chunk_size: Optional[int] = Field(default=None, ge=100, le=8000)
    chunk_overlap: Optional[int] = Field(default=None, ge=0, le=8000)
    process_embeddings: bool = True


class DocumentBatchUploadRequest(BaseModel):
    documents: List[DocumentUploadRequest] = Field(min_length=1, max_length=20)


class DocumentReprocessRequest(BaseModel):
    chunk_strategy: Optional[str] = Field(default=None, max_length=40)
    chunk_size: Optional[int] = Field(default=None, ge=100, le=8000)
    chunk_overlap: Optional[int] = Field(default=None, ge=0, le=8000)
    process_embeddings: bool = True


class DocumentQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    strategy: str = Field(default="hybrid", max_length=40)
    top_k: int = Field(default=5, ge=1, le=50)


class DatasetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    kind: str = Field(default="qa", max_length=40)
    items: Any = None
    document_ids: List[str] = Field(default_factory=list)


class DatasetAttachDocumentsRequest(BaseModel):
    document_ids: List[str] = Field(min_length=1)


def register_playground_routes(
    app: FastAPI,
    service: PlaygroundService,
    *,
    resolve_access: Callable[[Request], RetrievalAccess],
    enforce_rate_limit: Callable[[RetrievalAccess], None],
) -> None:
    """Register all ``/api/playground`` endpoints on the FastAPI app."""

    def session_id_for(http_request: Request) -> str:
        return normalize_session_id(
            http_request.headers.get("X-Studio-Session-Id")
        )

    def module_id_for(http_request: Request, default: str = "default") -> str:
        return normalize_module_id(
            http_request.headers.get("X-Studio-Module-Id")
            or http_request.query_params.get("module_id"),
            default=default,
        )

    def authorize(http_request: Request) -> RetrievalAccess:
        # Runs as a router dependency before body validation so an
        # unauthenticated caller always receives 401, never a validation error.
        access = resolve_access(http_request)
        enforce_rate_limit(access)
        set_studio_session_id(http_request.headers.get("X-Studio-Session-Id"))
        http_request.state.playground_access = access
        return access

    def context(http_request: Request) -> RetrievalAccess:
        cached = getattr(http_request.state, "playground_access", None)
        if isinstance(cached, RetrievalAccess):
            return cached
        return authorize(http_request)

    router = APIRouter(
        prefix="/api/playground",
        tags=["playground"],
        dependencies=[Depends(authorize)],
    )

    @router.get("/dashboard")
    def playground_dashboard(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.dashboard(access, session_id=session_id_for(http_request))

    @router.get("/labs")
    def playground_labs(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return service.list_labs()

    @router.get("/modules")
    def playground_modules(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return service.list_modules()

    @router.get("/labs/{lab_id}")
    def playground_lab(lab_id: str, http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.lab_detail(access, lab_id)

    @router.post("/labs/{lab_id}/execute")
    def playground_execute(
        lab_id: str, payload: LabExecuteRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.execute_lab(
            access,
            lab_id,
            config=payload.config,
            experiment_id=payload.experiment_id.strip(),
            name=payload.name,
            async_mode=payload.run_async,
            trigger="manual",
            session_id=session_id_for(http_request),
        )

    @router.get("/labs/rag-engineering/rerank-strategies")
    def playground_rerank_strategies(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return service.rerank_strategy_availability()

    @router.post("/labs/rag-engineering/retrieve")
    def playground_retrieve_rerank_candidates(
        payload: RetrieveCandidatesRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.retrieve_rerank_candidates(
            access,
            config=payload.config,
            session_id=session_id_for(http_request),
        )

    @router.post("/labs/rag-engineering/rerank")
    def playground_rerank_candidates(
        payload: RerankCandidatesRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.rerank_retrieved_candidates(
            access,
            retrieval_id=payload.retrieval_id.strip(),
            rerank_strategy=payload.rerank_strategy or "lexical",
            session_id=session_id_for(http_request),
        )

    @router.delete("/labs/rag-engineering/retrievals/{retrieval_id}")
    def playground_delete_rerank_retrieval(
        retrieval_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.delete_retrieval_session(
            access, retrieval_id, session_id=session_id_for(http_request)
        )

    @router.get("/experiments")
    def playground_experiments(
        http_request: Request,
        lab_id: Optional[str] = Query(default=None),
        tag: Optional[str] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.list_experiments(
            access, lab_id=lab_id or None, tag=tag or None, limit=limit
        )

    @router.post("/experiments")
    def playground_create_experiment(
        payload: ExperimentCreateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.create_experiment(
            access,
            lab_id=payload.lab_id.strip(),
            name=payload.name,
            description=payload.description,
            config=payload.config,
            tags=payload.tags,
        )

    @router.get("/experiments/{experiment_id}")
    def playground_experiment(
        experiment_id: str, http_request: Request
    ) -> Dict[str, Any]:
        return service.get_experiment(context(http_request), experiment_id)

    @router.patch("/experiments/{experiment_id}")
    def playground_update_experiment(
        experiment_id: str, payload: ExperimentUpdateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.update_experiment(
            access,
            experiment_id,
            name=payload.name,
            description=payload.description,
            config=payload.config,
            tags=payload.tags,
        )

    @router.delete("/experiments/{experiment_id}")
    def playground_delete_experiment(
        experiment_id: str, http_request: Request
    ) -> Dict[str, Any]:
        return service.delete_experiment(context(http_request), experiment_id)

    @router.post("/experiments/{experiment_id}/duplicate")
    def playground_duplicate_experiment(
        experiment_id: str, http_request: Request
    ) -> Dict[str, Any]:
        return service.duplicate_experiment(context(http_request), experiment_id)

    @router.post("/experiments/{experiment_id}/execute")
    def playground_execute_experiment(
        experiment_id: str,
        payload: ExperimentExecuteRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.execute_experiment(
            access,
            experiment_id,
            name=payload.name,
            async_mode=payload.run_async,
        )

    @router.get("/runs")
    def playground_runs(
        http_request: Request,
        lab_id: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
        experiment_id: Optional[str] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.list_runs(
            access,
            lab_id=lab_id or None,
            status=status or None,
            experiment_id=experiment_id or None,
            limit=limit,
        )

    @router.get("/runs/{run_id}")
    def playground_run(
        run_id: str,
        http_request: Request,
        include_result: bool = Query(default=True),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.get_run(access, run_id, include_result=include_result)

    @router.post("/runs/{run_id}/cancel")
    def playground_cancel_run(run_id: str, http_request: Request) -> Dict[str, Any]:
        return service.cancel_run(context(http_request), run_id)

    @router.post("/compare")
    def playground_compare(
        payload: CompareRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.compare(
            access,
            run_ids=payload.run_ids,
            experiment_ids=payload.experiment_ids,
        )

    @router.get("/progress")
    def playground_progress(http_request: Request) -> Dict[str, Any]:
        return service.get_progress(context(http_request))

    @router.post("/progress")
    def playground_record_progress(
        payload: ProgressRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.record_progress(
            access,
            payload.lab_id.strip(),
            payload.steps,
            merge=payload.merge,
        )


    # -- session-scoped, module-scoped documents and datasets --------------
    @router.get("/documents")
    def playground_documents(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.list_documents(
            access,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.post("/documents")
    def playground_upload_document(
        payload: DocumentUploadRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.upload_document(
            access,
            filename=payload.filename,
            content=payload.content,
            content_base64=payload.content_base64,
            chunk_strategy=payload.chunk_strategy,
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
            process_embeddings=payload.process_embeddings,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.post("/documents/batch")
    def playground_upload_documents_batch(
        payload: DocumentBatchUploadRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.upload_documents_batch(
            access,
            [item.model_dump() for item in payload.documents],
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.delete("/documents")
    def playground_clear_documents(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.clear_module_documents(
            access,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.delete("/session")
    def playground_clear_session(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.clear_session_documents(
            access, session_id=session_id_for(http_request)
        )

    @router.get("/documents/{document_id}")
    def playground_document(
        document_id: str,
        http_request: Request,
        include_chunks: bool = Query(default=True),
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.get_document(
            access,
            document_id,
            include_chunks=include_chunks,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.delete("/documents/{document_id}")
    def playground_delete_document(
        document_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.delete_document(
            access,
            document_id,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.post("/documents/{document_id}/reprocess")
    def playground_reprocess_document(
        document_id: str,
        payload: DocumentReprocessRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.reprocess_document(
            access,
            document_id,
            chunk_strategy=payload.chunk_strategy,
            chunk_size=payload.chunk_size,
            chunk_overlap=payload.chunk_overlap,
            process_embeddings=payload.process_embeddings,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.post("/documents/{document_id}/query")
    def playground_query_document(
        document_id: str,
        payload: DocumentQueryRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.query_document(
            access,
            document_id,
            query=payload.query,
            strategy=payload.strategy,
            top_k=payload.top_k,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.get("/datasets")
    def playground_datasets(http_request: Request) -> Dict[str, Any]:
        access = context(http_request)
        return service.list_datasets(
            access,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.post("/datasets")
    def playground_create_dataset(
        payload: DatasetCreateRequest, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.create_dataset(
            access,
            name=payload.name,
            description=payload.description,
            kind=payload.kind,
            items=payload.items,
            document_ids=payload.document_ids,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.get("/datasets/{dataset_id}")
    def playground_dataset(
        dataset_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.get_dataset(
            access,
            dataset_id,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.post("/datasets/{dataset_id}/documents")
    def playground_attach_dataset_documents(
        dataset_id: str,
        payload: DatasetAttachDocumentsRequest,
        http_request: Request,
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.attach_dataset_documents(
            access,
            dataset_id,
            payload.document_ids,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    @router.delete("/datasets/{dataset_id}")
    def playground_delete_dataset(
        dataset_id: str, http_request: Request
    ) -> Dict[str, Any]:
        access = context(http_request)
        return service.delete_dataset(
            access,
            dataset_id,
            session_id=session_id_for(http_request),
            module_id=module_id_for(http_request),
        )

    app.include_router(router)
