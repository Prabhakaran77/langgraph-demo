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


class CompareRequest(BaseModel):
    run_ids: List[str] = Field(default_factory=list)
    experiment_ids: List[str] = Field(default_factory=list)


class ProgressRequest(BaseModel):
    lab_id: str = Field(min_length=1, max_length=80)
    steps: List[str] = Field(min_length=1)
    merge: bool = False


def register_playground_routes(
    app: FastAPI,
    service: PlaygroundService,
    *,
    resolve_access: Callable[[Request], RetrievalAccess],
    enforce_rate_limit: Callable[[RetrievalAccess], None],
) -> None:
    """Register all ``/api/playground`` endpoints on the FastAPI app."""

    def authorize(http_request: Request) -> RetrievalAccess:
        # Runs as a router dependency before body validation so an
        # unauthenticated caller always receives 401, never a validation error.
        access = resolve_access(http_request)
        enforce_rate_limit(access)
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
        return service.dashboard(context(http_request))

    @router.get("/labs")
    def playground_labs(http_request: Request) -> Dict[str, Any]:
        context(http_request)
        return service.list_labs()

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

    app.include_router(router)
