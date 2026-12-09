from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.chat import Citation

FeedbackValue = Literal["up", "down"]
TicketStatus = Literal["open", "resolved"]
QueryStatus = Literal["answered", "unanswered", "error"]


class FeedbackRequest(BaseModel):
    """Owner feedback payload for POST /queries/{id}/feedback."""

    feedback: FeedbackValue


class FeedbackResponse(BaseModel):
    """Response after recording query feedback."""

    query_id: str
    feedback: FeedbackValue


class MyQuestionItem(BaseModel):
    """User-facing question history item including any admin ticket reply."""

    id: str
    question: str
    answer: str
    status: QueryStatus
    provider: str
    citations: list[Citation] = Field(default_factory=list)
    feedback: Optional[FeedbackValue] = None
    ticket_status: Optional[TicketStatus] = None
    admin_reply: Optional[str] = None
    created_at: datetime


class TicketResponse(BaseModel):
    """Admin-facing support ticket representation."""

    id: str
    query_id: str
    user_id: str
    question: str
    status: TicketStatus
    admin_reply: Optional[str] = None
    created_at: datetime
    resolved_at: Optional[datetime] = None


class ResolveTicketRequest(BaseModel):
    """Payload for PATCH /admin/tickets/{id}."""

    admin_reply: str = Field(min_length=1, max_length=2000)
    status: TicketStatus = "resolved"


class UnansweredItem(BaseModel):
    """Summary of an unanswered question for the admin dashboard."""

    query_id: str
    question: str
    created_at: datetime
    ticket_status: Optional[TicketStatus] = None


class AdminStatsResponse(BaseModel):
    """Aggregated metrics for the admin dashboard."""

    total_queries: int
    answered_count: int
    answered_pct: float
    unanswered_count: int
    open_tickets_count: int
    feedback_up: int
    feedback_down: int
    avg_latency_ms: float
    fallback_count: int
    unanswered_list: list[UnansweredItem] = Field(default_factory=list)
    unanswered_total: int = 0
    unanswered_page: int = 1
    unanswered_page_size: int = 5
    unanswered_total_pages: int = 1


class PaginatedMyQuestionsResponse(BaseModel):
    """Paginated list of a user's questions."""

    items: list[MyQuestionItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class PaginatedTicketsResponse(BaseModel):
    """Paginated list of admin support tickets."""

    items: list[TicketResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
