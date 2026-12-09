from typing import Literal, Optional

from pydantic import BaseModel


class DependencyStatus(BaseModel):
    """Health status for a single external dependency."""

    connected: bool
    error: Optional[str] = None


class QdrantStatus(DependencyStatus):
    """Health status for Qdrant including collection readiness."""

    collection_exists: bool = False


class HealthResponse(BaseModel):
    """Response model for the /health endpoint."""

    status: Literal["ok", "degraded"]
    mongodb: DependencyStatus
    qdrant: QdrantStatus
