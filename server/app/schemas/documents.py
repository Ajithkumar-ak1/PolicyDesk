from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

DocumentStatus = Literal["processing", "ready", "failed"]


class DocumentResponse(BaseModel):
    """Public representation of an uploaded policy document."""

    id: str
    title: str
    file_id: str
    version: int
    status: DocumentStatus
    active: bool
    error: Optional[str] = None
    chunk_count: int = 0
    created_at: datetime


class DeleteDocumentResponse(BaseModel):
    """Response returned after deleting a document."""

    deleted: bool
    id: str


class PaginatedDocumentsResponse(BaseModel):
    """Paginated list of uploaded policy documents."""

    items: list[DocumentResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
