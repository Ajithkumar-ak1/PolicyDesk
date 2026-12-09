import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from qdrant_client import models

from app.config import Settings, get_settings
from app.core.security import create_access_token
from app.db import get_database, get_gridfs_bucket, get_qdrant_client
from app.main import create_app
from app.routers.documents import get_embedding_service
from app.services.ingest import make_point_id


def _make_minimal_pdf(text: str = "Remote work policy allows 2 days per week.") -> bytes:
    """Build a minimal valid single-page PDF containing extractable text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        ),
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray()
    for obj in objects:
        offsets.append(len(header) + len(body))
        body.extend(obj)

    xref_pos = len(header) + len(body)
    xref = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1")]
    for off in offsets:
        xref.append(f"{off:010d} 00000 n \n".encode("latin-1"))

    trailer = (
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode("latin-1")
    return header + bytes(body) + b"".join(xref) + trailer


class FakeCursor:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs
        self._skip = 0
        self._limit: int | None = None

    def sort(self, field: str, direction: int) -> "FakeCursor":
        self._docs.sort(key=lambda d: d.get(field, ""), reverse=(direction < 0))
        return self

    def skip(self, count: int) -> "FakeCursor":
        self._skip = count
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._limit = count
        return self

    async def to_list(self, length: int | None = None) -> list[dict]:
        sliced = self._docs[self._skip :]
        cap = self._limit if self._limit is not None else length
        return list(sliced[:cap] if cap is not None else sliced)


class FakeInsertResult:
    def __init__(self, inserted_id: str) -> None:
        self.inserted_id = inserted_id


class FakeCollection:
    def __init__(self) -> None:
        self.docs: list[dict] = []
        self._counter = 0

    def _matches(self, doc: dict, query: dict) -> bool:
        for k, v in query.items():
            if isinstance(v, dict) and "$lt" in v:
                if not (doc.get(k, 0) < v["$lt"]):
                    return False
            elif doc.get(k) != v:
                return False
        return True

    def find(self, query: dict | None = None) -> FakeCursor:
        q = query or {}
        matched = [d for d in self.docs if self._matches(d, q)]
        return FakeCursor(matched)

    async def count_documents(self, query: dict | None = None) -> int:
        q = query or {}
        return sum(1 for d in self.docs if self._matches(d, q))

    async def find_one(self, query: dict) -> dict | None:
        for doc in self.docs:
            if self._matches(doc, query):
                return doc
        return None

    async def insert_one(self, doc: dict) -> FakeInsertResult:
        self._counter += 1
        new_id = f"doc-{self._counter}"
        stored = {"_id": new_id, **doc}
        self.docs.append(stored)
        return FakeInsertResult(new_id)

    async def update_one(self, query: dict, update: dict, upsert: bool = False) -> None:
        doc = await self.find_one(query)
        if doc is not None:
            doc.update(update.get("$set", {}))
        elif upsert:
            self._counter += 1
            stored = {"_id": f"doc-{self._counter}", **query, **update.get("$set", {})}
            self.docs.append(stored)

    async def update_many(self, query: dict, update: dict) -> None:
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set", {}))

    async def delete_one(self, query: dict) -> None:
        self.docs = [d for d in self.docs if not self._matches(d, query)]

    async def delete_many(self, query: dict) -> None:
        self.docs = [d for d in self.docs if not self._matches(d, query)]


class FakeDatabase:
    def __init__(self) -> None:
        users = FakeCollection()
        users.docs.extend(
            [
                {"_id": "u1", "email": "user@example.com", "role": "user", "status": "active", "token_version": 0},
                {"_id": "a1", "email": "admin@example.com", "role": "admin", "status": "active", "token_version": 0},
            ]
        )
        self.collections: dict[str, FakeCollection] = {
            "documents": FakeCollection(),
            "chunks": FakeCollection(),
            "users": users,
            "roles": FakeCollection(),
            "sessions": FakeCollection(),
            "audit_logs": FakeCollection(),
            "rate_limits": FakeCollection(),
        }

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


class FakeUploadStream:
    def __init__(self, bucket: "FakeGridFSBucket", file_id: str) -> None:
        self._bucket = bucket
        self._id = file_id
        self._buf = bytearray()

    async def __aenter__(self) -> "FakeUploadStream":
        return self

    async def __aexit__(self, *args: object) -> None:
        self._bucket.files[self._id] = bytes(self._buf)

    async def write(self, data: bytes) -> None:
        self._buf.extend(data)


class FakeDownloadStream:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def read(self) -> bytes:
        return self._data


class FakeGridFSBucket:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self._counter = 0

    def open_upload_stream(self, filename: str, metadata: dict | None = None) -> FakeUploadStream:
        self._counter += 1
        return FakeUploadStream(self, f"file-{self._counter}")

    async def open_download_stream(self, file_id: str) -> FakeDownloadStream:
        if file_id not in self.files:
            raise FileNotFoundError(file_id)
        return FakeDownloadStream(self.files[file_id])

    async def delete(self, file_id: str) -> None:
        self.files.pop(str(file_id), None)


def _test_settings() -> Settings:
    return Settings(
        JWT_SECRET="test-secret-for-ingestion-32bytes!!",
        QDRANT_COLLECTION="policy_chunks",
        EMBED_DIM=768,
        EMBED_MODEL="gemini-embedding-2",
        MAX_PDF_BYTES=10 * 1024 * 1024,
    )


def _make_fake_embedder() -> MagicMock:
    embedder = MagicMock()
    embedder.embed_document_chunk = AsyncMock(return_value=[0.01] * 768)
    embedder.embed_bm25_document = AsyncMock(
        return_value=models.SparseVector(indices=[1, 5], values=[1.0, 0.5])
    )
    return embedder


def _make_fake_qdrant() -> MagicMock:
    qdrant = MagicMock()
    qdrant.upsert = AsyncMock()
    qdrant.set_payload = AsyncMock()
    qdrant.delete = AsyncMock()
    return qdrant


def test_deterministic_point_id() -> None:
    p1 = make_point_id("doc-1", 1, 0)
    p2 = make_point_id("doc-1", 1, 0)
    p3 = make_point_id("doc-1", 2, 0)
    assert p1 == p2
    assert p1 != p3
    uuid.UUID(p1)  # valid UUID


def test_upload_rejects_non_admin_and_invalid_pdf() -> None:
    settings = _test_settings()
    user_token = create_access_token("u1", settings=settings)
    admin_token = create_access_token("a1", settings=settings)

    fake_db = FakeDatabase()
    fake_bucket = FakeGridFSBucket()
    fake_qdrant = _make_fake_qdrant()
    fake_embedder = _make_fake_embedder()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_database] = lambda: fake_db
    app.dependency_overrides[get_gridfs_bucket] = lambda: fake_bucket
    app.dependency_overrides[get_qdrant_client] = lambda: fake_qdrant
    app.dependency_overrides[get_embedding_service] = lambda: fake_embedder

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        with TestClient(app) as client:
            forbidden = client.post(
                "/documents",
                headers={"Authorization": f"Bearer {user_token}"},
                files={"file": ("bad.pdf", _make_minimal_pdf(), "application/pdf")},
            )
            assert forbidden.status_code == 403

            bad_file = client.post(
                "/documents",
                headers={"Authorization": f"Bearer {admin_token}"},
                files={"file": ("not_a_pdf.pdf", b"plain text", "application/pdf")},
            )
            assert bad_file.status_code == 400


def test_upload_replace_download_and_delete_document() -> None:
    settings = _test_settings()
    user_token = create_access_token("u1", settings=settings)
    admin_token = create_access_token("a1", settings=settings)

    fake_db = FakeDatabase()
    fake_bucket = FakeGridFSBucket()
    fake_qdrant = _make_fake_qdrant()
    fake_embedder = _make_fake_embedder()

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_database] = lambda: fake_db
    app.dependency_overrides[get_gridfs_bucket] = lambda: fake_bucket
    app.dependency_overrides[get_qdrant_client] = lambda: fake_qdrant
    app.dependency_overrides[get_embedding_service] = lambda: fake_embedder

    pdf_v1 = _make_minimal_pdf("Vacation policy grants 20 days per year.")
    pdf_v2 = _make_minimal_pdf("Updated vacation policy grants 25 days per year.")

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        with TestClient(app) as client:
            # 1. Upload v1
            up = client.post(
                "/documents",
                headers={"Authorization": f"Bearer {admin_token}"},
                data={"title": "Leave Policy"},
                files={"file": ("leave.pdf", pdf_v1, "application/pdf")},
            )
            assert up.status_code == 201
            doc = up.json()
            assert doc["title"] == "Leave Policy"
            assert doc["version"] == 1
            assert doc["status"] == "ready"
            assert doc["active"] is True
            assert doc["chunk_count"] == 1
            doc_id = doc["id"]

            # Verify 768-dim dense + bm25 upsert
            fake_qdrant.upsert.assert_awaited()
            point = fake_qdrant.upsert.call_args.kwargs["points"][0]
            assert len(point.vector["dense"]) == 768
            assert point.payload["active"] is True
            assert point.payload["page"] == 1

            # 2. Logged-in user can download the PDF
            dl = client.get(
                f"/documents/{doc_id}/file",
                headers={"Authorization": f"Bearer {user_token}"},
            )
            assert dl.status_code == 200
            assert dl.headers["content-type"] == "application/pdf"
            assert dl.content == pdf_v1

            # 3. Replace with v2
            rep = client.put(
                f"/documents/{doc_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
                files={"file": ("leave_v2.pdf", pdf_v2, "application/pdf")},
            )
            assert rep.status_code == 200
            rep_doc = rep.json()
            assert rep_doc["version"] == 2
            assert rep_doc["status"] == "ready"
            assert fake_qdrant.set_payload.await_count == 2  # activate v2, deactivate v1

            # 4. Delete document
            dlt = client.delete(
                f"/documents/{doc_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert dlt.status_code == 200
            assert dlt.json() == {"deleted": True, "id": doc_id}
            fake_qdrant.delete.assert_awaited_once()
            assert len(fake_db["documents"].docs) == 0
            assert len(fake_db["chunks"].docs) == 0
