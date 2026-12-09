from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """User question payload for POST /chat."""

    question: str = Field(min_length=1, max_length=500)


class Citation(BaseModel):
    """Source citation mapped in code from retrieved Qdrant chunks."""

    document_id: str
    title: str
    page: int
    snippet: str


class ChatResponse(BaseModel):
    """Response payload for POST /chat."""

    query_id: str
    found: bool
    answer: str
    provider: str
    citations: list[Citation] = Field(default_factory=list)
    ticket_created: bool = False
