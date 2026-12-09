import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import HTTPException, status
from gridfs.asynchronous import AsyncGridFSBucket
from pymongo.asynchronous.database import AsyncDatabase
from qdrant_client import AsyncQdrantClient, models

from app.config import Settings
from app.services.chunker import PageChunk, chunk_pdf_pages, extract_pages_from_pdf
from app.services.embeddings import EmbeddingService

logger = logging.getLogger(__name__)


def make_point_id(document_id: str, version: int, chunk_index: int) -> str:
    """Generate a deterministic UUID string for a chunk point in Qdrant."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{document_id}:{version}:{chunk_index}"))


def validate_pdf_bytes(pdf_bytes: bytes, max_bytes: int) -> list[tuple[int, str]]:
    """Validate PDF size, magic header, and extractable text.

    Raises HTTPException(400/413/422) on invalid input.
    """
    if not pdf_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )
    if len(pdf_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"PDF exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB",
        )
    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only PDF files are accepted.",
        )

    try:
        pages = extract_pages_from_pdf(pdf_bytes)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not parse PDF file. Ensure it is a valid, unencrypted PDF.",
        ) from exc

    return pages


async def _save_to_gridfs(bucket: AsyncGridFSBucket, filename: str, data: bytes) -> str:
    async with bucket.open_upload_stream(
        filename,
        metadata={"content_type": "application/pdf"},
    ) as stream:
        await stream.write(data)
        return str(stream._id)


async def _delete_from_gridfs(bucket: AsyncGridFSBucket, file_id: str) -> None:
    try:
        oid = ObjectId(file_id) if ObjectId.is_valid(file_id) else file_id
        await bucket.delete(oid)
    except Exception as exc:
        logger.warning("GridFS delete skipped/failed for %s: %s", file_id, exc)


async def _ingest_chunks(
    db: AsyncDatabase,
    qdrant: AsyncQdrantClient,
    embedder: EmbeddingService,
    settings: Settings,
    document_id: str,
    title: str,
    version: int,
    chunks: list[PageChunk],
    active: bool,
) -> list[str]:
    """Embed and upsert each chunk one-by-one to Qdrant and MongoDB."""
    point_ids: list[str] = []
    chunks_col = db["chunks"]

    for chunk in chunks:
        point_id = make_point_id(document_id, version, chunk.chunk_index)
        dense_vec = await embedder.embed_document_chunk(title, chunk.text)
        bm25_vec = await embedder.embed_bm25_document(chunk.text)

        await qdrant.upsert(
            collection_name=settings.qdrant_collection,
            points=[
                models.PointStruct(
                    id=point_id,
                    vector={
                        "dense": dense_vec,
                        "bm25": bm25_vec,
                    },
                    payload={
                        "document_id": document_id,
                        "title": title,
                        "page": chunk.page,
                        "chunk_index": chunk.chunk_index,
                        "text": chunk.text,
                        "version": version,
                        "active": active,
                    },
                )
            ],
        )

        await chunks_col.update_one(
            {"point_id": point_id},
            {
                "$set": {
                    "document_id": document_id,
                    "title": title,
                    "page": chunk.page,
                    "chunk_index": chunk.chunk_index,
                    "text": chunk.text,
                    "point_id": point_id,
                    "embed_model": settings.embed_model,
                    "version": version,
                    "active": active,
                }
            },
            upsert=True,
        )
        point_ids.append(point_id)

    return point_ids


async def ingest_new_document(
    db: AsyncDatabase,
    bucket: AsyncGridFSBucket,
    qdrant: AsyncQdrantClient,
    embedder: EmbeddingService,
    settings: Settings,
    title: str,
    filename: str,
    pdf_bytes: bytes,
) -> dict:
    """Validate, store in GridFS, chunk, embed, and index a new PDF document."""
    pages = validate_pdf_bytes(pdf_bytes, settings.max_pdf_bytes)
    file_id = await _save_to_gridfs(bucket, filename, pdf_bytes)
    now = datetime.now(timezone.utc)

    doc_record = {
        "title": title,
        "file_id": file_id,
        "version": 1,
        "status": "processing",
        "active": False,
        "error": None,
        "chunk_count": 0,
        "created_at": now,
    }
    insert_res = await db["documents"].insert_one(doc_record)
    document_id = str(insert_res.inserted_id)

    if not pages:
        error_msg = "No extractable text found in PDF. Scanned PDFs/OCR are not supported in V1."
        await db["documents"].update_one(
            {"_id": insert_res.inserted_id},
            {"$set": {"status": "failed", "active": False, "error": error_msg}},
        )
        return {**doc_record, "_id": insert_res.inserted_id, "status": "failed", "error": error_msg}

    chunks = chunk_pdf_pages(
        pages,
        chunk_size=settings.chunk_size,
        overlap=settings.chunk_overlap,
    )

    try:
        point_ids = await _ingest_chunks(
            db=db,
            qdrant=qdrant,
            embedder=embedder,
            settings=settings,
            document_id=document_id,
            title=title,
            version=1,
            chunks=chunks,
            active=True,
        )
        await db["documents"].update_one(
            {"_id": insert_res.inserted_id},
            {
                "$set": {
                    "status": "ready",
                    "active": True,
                    "error": None,
                    "chunk_count": len(point_ids),
                }
            },
        )
        return {
            **doc_record,
            "_id": insert_res.inserted_id,
            "status": "ready",
            "active": True,
            "chunk_count": len(point_ids),
        }
    except Exception as exc:
        logger.exception("Ingestion failed for document %s: %s", document_id, exc)
        await db["documents"].update_one(
            {"_id": insert_res.inserted_id},
            {"$set": {"status": "failed", "active": False, "error": str(exc)}},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Document ingestion failed: {exc}",
        ) from exc


async def replace_existing_document(
    db: AsyncDatabase,
    bucket: AsyncGridFSBucket,
    qdrant: AsyncQdrantClient,
    embedder: EmbeddingService,
    settings: Settings,
    existing_doc: dict,
    new_title: Optional[str],
    filename: str,
    pdf_bytes: bytes,
) -> dict:
    """Replace an existing document safely without downtime for active chunks."""
    pages = validate_pdf_bytes(pdf_bytes, settings.max_pdf_bytes)
    if not pages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No extractable text found in PDF. Scanned PDFs/OCR are not supported in V1.",
        )

    document_id = str(existing_doc["_id"])
    old_version = int(existing_doc["version"])
    old_file_id = existing_doc["file_id"]
    new_version = old_version + 1
    title = new_title.strip() if new_title and new_title.strip() else existing_doc["title"]

    new_file_id = await _save_to_gridfs(bucket, filename, pdf_bytes)
    chunks = chunk_pdf_pages(
        pages,
        chunk_size=settings.chunk_size,
        overlap=settings.chunk_overlap,
    )

    try:
        # 1. Upsert new version with active=False
        new_point_ids = await _ingest_chunks(
            db=db,
            qdrant=qdrant,
            embedder=embedder,
            settings=settings,
            document_id=document_id,
            title=title,
            version=new_version,
            chunks=chunks,
            active=False,
        )

        # 2. Activate new version
        await qdrant.set_payload(
            collection_name=settings.qdrant_collection,
            payload={"active": True},
            points=new_point_ids,
        )
        await db["chunks"].update_many(
            {"document_id": document_id, "version": new_version},
            {"$set": {"active": True}},
        )

        # 3. Deactivate old version
        old_chunks = await db["chunks"].find(
            {"document_id": document_id, "version": {"$lt": new_version}}
        ).to_list(length=None)
        old_point_ids = [c["point_id"] for c in old_chunks]
        if old_point_ids:
            await qdrant.set_payload(
                collection_name=settings.qdrant_collection,
                payload={"active": False},
                points=old_point_ids,
            )
            await db["chunks"].update_many(
                {"document_id": document_id, "version": {"$lt": new_version}},
                {"$set": {"active": False}},
            )

        # 4. Update document metadata and remove old GridFS file
        await db["documents"].update_one(
            {"_id": existing_doc["_id"]},
            {
                "$set": {
                    "title": title,
                    "file_id": new_file_id,
                    "version": new_version,
                    "status": "ready",
                    "active": True,
                    "error": None,
                    "chunk_count": len(new_point_ids),
                }
            },
        )
        await _delete_from_gridfs(bucket, old_file_id)

        return {
            **existing_doc,
            "title": title,
            "file_id": new_file_id,
            "version": new_version,
            "status": "ready",
            "active": True,
            "error": None,
            "chunk_count": len(new_point_ids),
        }
    except Exception as exc:
        logger.exception("Replace failed for document %s: %s", document_id, exc)
        await _delete_from_gridfs(bucket, new_file_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Document replacement failed: {exc}",
        ) from exc


async def delete_existing_document(
    db: AsyncDatabase,
    bucket: AsyncGridFSBucket,
    qdrant: AsyncQdrantClient,
    settings: Settings,
    existing_doc: dict,
) -> None:
    """Idempotently delete a document's Qdrant points, Mongo chunks, GridFS file, and record."""
    document_id = str(existing_doc["_id"])

    await qdrant.delete(
        collection_name=settings.qdrant_collection,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id",
                        match=models.MatchValue(value=document_id),
                    )
                ]
            )
        ),
    )
    await db["chunks"].delete_many({"document_id": document_id})
    await _delete_from_gridfs(bucket, existing_doc["file_id"])
    await db["documents"].delete_one({"_id": existing_doc["_id"]})
