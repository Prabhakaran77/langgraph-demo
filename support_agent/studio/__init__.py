"""Additive AI Agent Studio backend package.

Studio exposes real, access-scoped evidence from the existing runtime graph,
platform services, RAG primitives, and process-local trace/upload stores.  It
never changes the existing Chat contract.
"""

from .errors import StudioBackendError, StudioNotFoundError, StudioRequestError
from .rag_lab import StudioRagLab, UploadStore
from .service import StudioService, register_studio_routes
from .traces import TraceRecorder, TraceStore

__all__ = [
    "StudioBackendError",
    "StudioNotFoundError",
    "StudioRagLab",
    "StudioRequestError",
    "StudioService",
    "TraceRecorder",
    "TraceStore",
    "UploadStore",
    "register_studio_routes",
]
