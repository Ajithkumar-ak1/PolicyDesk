import io
import re

from pydantic import BaseModel
from pypdf import PdfReader


class PageChunk(BaseModel):
    """A single text chunk extracted from a specific 1-indexed PDF page."""

    page: int
    chunk_index: int
    text: str


def _clean_page_text(raw: str) -> str:
    """Normalize line endings and collapse excessive whitespace while preserving paragraphs."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pages_from_pdf(pdf_bytes: bytes) -> list[tuple[int, str]]:
    """Extract (1-indexed page number, cleaned text) pairs from PDF bytes."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        extracted = page.extract_text() or ""
        cleaned = _clean_page_text(extracted)
        if cleaned:
            pages.append((idx, cleaned))
    return pages


def _find_split_point(text: str, start: int, max_end: int) -> int:
    """Find a natural boundary near `max_end` without cutting words mid-token."""
    if max_end >= len(text):
        return len(text)

    window_start = start + max(1, int((max_end - start) * 0.75))
    window = text[window_start:max_end]

    for sep in ("\n\n", "\n", ". ", "? ", "! ", " "):
        pos = window.rfind(sep)
        if pos != -1:
            return window_start + pos + len(sep)

    return max_end


def chunk_page_text(
    text: str,
    chunk_size: int = 1800,
    overlap: int = 250,
) -> list[str]:
    """Split a single page's text into overlapping chunks."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size")

    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    length = len(cleaned)

    while start < length:
        max_end = min(start + chunk_size, length)
        end = _find_split_point(cleaned, start, max_end)
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= length:
            break

        next_start = max(end - overlap, start + 1)
        start = next_start

    return chunks


def chunk_pdf_pages(
    pages: list[tuple[int, str]],
    chunk_size: int = 1800,
    overlap: int = 250,
) -> list[PageChunk]:
    """Chunk each PDF page independently and assign sequential chunk indices."""
    result: list[PageChunk] = []
    chunk_index = 0
    for page_num, page_text in pages:
        for piece in chunk_page_text(page_text, chunk_size=chunk_size, overlap=overlap):
            result.append(
                PageChunk(
                    page=page_num,
                    chunk_index=chunk_index,
                    text=piece,
                )
            )
            chunk_index += 1
    return result
