import math
from pathlib import Path
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from gridfs.asynchronous import AsyncGridFSBucket
from pymongo.asynchronous.database import AsyncDatabase
from qdrant_client import AsyncQdrantClient

from app.config import Settings, get_settings
from app.core.security import require_permission
from app.db import get_database, get_gridfs_bucket, get_qdrant_client
from app.schemas.auth import UserResponse
from app.schemas.documents import (
    DeleteDocumentResponse,
    DocumentResponse,
    PaginatedDocumentsResponse,
)
from app.services.embeddings import EmbeddingService
from app.services.ingest import (
    delete_existing_document,
    ingest_new_document,
    replace_existing_document,
)

router = APIRouter(prefix="/documents", tags=["documents"])


def get_embedding_service(settings: Settings = Depends(get_settings)) -> EmbeddingService:
    """Provide an EmbeddingService configured from environment settings."""
    return EmbeddingService(settings=settings)


def _to_document_response(doc: dict) -> DocumentResponse:
    return DocumentResponse(
        id=str(doc["_id"]),
        title=doc["title"],
        file_id=doc["file_id"],
        version=int(doc["version"]),
        status=doc["status"],
        active=bool(doc["active"]),
        error=doc.get("error"),
        chunk_count=int(doc.get("chunk_count", 0)),
        created_at=doc["created_at"],
    )


async def _find_document_or_404(db: AsyncDatabase, document_id: str) -> dict:
    query_id: ObjectId | str = ObjectId(document_id) if ObjectId.is_valid(document_id) else document_id
    doc = await db["documents"].find_one({"_id": query_id})
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    return doc


@router.get("", response_model=PaginatedDocumentsResponse)
async def list_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=6, ge=1, le=50),
    _actor: UserResponse = Depends(require_permission("documents:write")),
    db: AsyncDatabase = Depends(get_database),
) -> PaginatedDocumentsResponse:
    """List uploaded policy documents with server-side pagination (admin only)."""
    total = await db["documents"].count_documents({})
    total_pages = max(1, math.ceil(total / page_size))
    skip = (page - 1) * page_size

    docs = (
        await db["documents"]
        .find()
        .sort("created_at", -1)
        .skip(skip)
        .limit(page_size)
        .to_list(length=page_size)
    )
    return PaginatedDocumentsResponse(
        items=[_to_document_response(d) for d in docs],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    _actor: UserResponse = Depends(require_permission("documents:write")),
    db: AsyncDatabase = Depends(get_database),
    bucket: AsyncGridFSBucket = Depends(get_gridfs_bucket),
    qdrant: AsyncQdrantClient = Depends(get_qdrant_client),
    embedder: EmbeddingService = Depends(get_embedding_service),
    settings: Settings = Depends(get_settings),
) -> DocumentResponse:
    """Upload and ingest a policy PDF (admin only)."""
    pdf_bytes = await file.read()
    filename = file.filename or "policy.pdf"
    resolved_title = (title or "").strip() or Path(filename).stem or "Untitled Policy"

    doc = await ingest_new_document(
        db=db,
        bucket=bucket,
        qdrant=qdrant,
        embedder=embedder,
        settings=settings,
        title=resolved_title,
        filename=filename,
        pdf_bytes=pdf_bytes,
    )
    return _to_document_response(doc)


@router.put("/{document_id}", response_model=DocumentResponse)
async def replace_document(
    document_id: str,
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    _actor: UserResponse = Depends(require_permission("documents:write")),
    db: AsyncDatabase = Depends(get_database),
    bucket: AsyncGridFSBucket = Depends(get_gridfs_bucket),
    qdrant: AsyncQdrantClient = Depends(get_qdrant_client),
    embedder: EmbeddingService = Depends(get_embedding_service),
    settings: Settings = Depends(get_settings),
) -> DocumentResponse:
    """Replace an existing policy PDF with a new version (admin only)."""
    existing = await _find_document_or_404(db, document_id)
    pdf_bytes = await file.read()
    filename = file.filename or "policy.pdf"

    updated = await replace_existing_document(
        db=db,
        bucket=bucket,
        qdrant=qdrant,
        embedder=embedder,
        settings=settings,
        existing_doc=existing,
        new_title=title,
        filename=filename,
        pdf_bytes=pdf_bytes,
    )
    return _to_document_response(updated)


@router.delete("/{document_id}", response_model=DeleteDocumentResponse)
async def delete_document(
    document_id: str,
    _actor: UserResponse = Depends(require_permission("documents:write")),
    db: AsyncDatabase = Depends(get_database),
    bucket: AsyncGridFSBucket = Depends(get_gridfs_bucket),
    qdrant: AsyncQdrantClient = Depends(get_qdrant_client),
    settings: Settings = Depends(get_settings),
) -> DeleteDocumentResponse:
    """Delete a policy document and all its indexed chunks (admin only)."""
    existing = await _find_document_or_404(db, document_id)
    await delete_existing_document(
        db=db,
        bucket=bucket,
        qdrant=qdrant,
        settings=settings,
        existing_doc=existing,
    )
    return DeleteDocumentResponse(deleted=True, id=document_id)


@router.get("/{document_id}/file")
async def download_document_file(
    document_id: str,
    _user: UserResponse = Depends(require_permission("documents:read")),
    db: AsyncDatabase = Depends(get_database),
    bucket: AsyncGridFSBucket = Depends(get_gridfs_bucket),
) -> StreamingResponse:
    """Stream the stored PDF file for an authenticated user."""
    existing = await _find_document_or_404(db, document_id)
    file_id = existing["file_id"]
    oid = ObjectId(file_id) if ObjectId.is_valid(file_id) else file_id

    try:
        stream = await bucket.open_download_stream(oid)
        content = await stream.read()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored PDF file not found",
        ) from exc

    safe_name = f"{existing['title']}.pdf".replace('"', "")
    return StreamingResponse(
        iter([content]),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
    )
