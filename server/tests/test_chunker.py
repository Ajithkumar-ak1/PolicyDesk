import pytest

from app.services.chunker import chunk_page_text, chunk_pdf_pages


def test_chunk_page_text_short_returns_single_chunk() -> None:
    text = "Short policy paragraph."
    assert chunk_page_text(text, chunk_size=1800, overlap=250) == [text]


def test_chunk_page_text_empty_returns_empty() -> None:
    assert chunk_page_text("   \n\t  ") == []


def test_chunk_page_text_overlapping_chunks() -> None:
    sentence = "Employees may carry over up to 5 unused vacation days per year. "
    text = sentence * 40  # ~2600 chars
    chunks = chunk_page_text(text, chunk_size=1000, overlap=200)

    assert len(chunks) >= 3
    for c in chunks:
        assert len(c) <= 1000

    # Verify overlap exists between consecutive chunks
    assert chunks[0][-80:] in chunks[1]


def test_chunk_page_text_invalid_params() -> None:
    with pytest.raises(ValueError):
        chunk_page_text("hello", chunk_size=0, overlap=0)
    with pytest.raises(ValueError):
        chunk_page_text("hello", chunk_size=100, overlap=100)


def test_chunk_pdf_pages_stays_within_page_boundaries() -> None:
    pages = [
        (1, "Page one content. " * 120),  # ~2160 chars -> 2 chunks
        (2, "Page two short content."),
    ]
    chunks = chunk_pdf_pages(pages, chunk_size=1800, overlap=250)

    assert len(chunks) == 3
    assert [c.chunk_index for c in chunks] == [0, 1, 2]
    assert chunks[0].page == 1
    assert chunks[1].page == 1
    assert chunks[2].page == 2
    assert chunks[2].text == "Page two short content."
