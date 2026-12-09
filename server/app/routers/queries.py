import math

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.asynchronous.database import AsyncDatabase

from app.core.security import require_any_permission, require_permission
from app.db import get_database
from app.schemas.auth import UserResponse
from app.schemas.chat import Citation
from app.schemas.queries import (
    FeedbackRequest,
    FeedbackResponse,
    MyQuestionItem,
    PaginatedMyQuestionsResponse,
)

router = APIRouter(prefix="/queries", tags=["queries"])


@router.get("/mine", response_model=PaginatedMyQuestionsResponse)
async def list_my_questions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=5, ge=1, le=50),
    current_user: UserResponse = Depends(require_permission("queries:read_own")),
    db: AsyncDatabase = Depends(get_database),
) -> PaginatedMyQuestionsResponse:
    """List the current user's questions with server-side pagination."""
    filter_q = {"user_id": current_user.id}
    total = await db["queries"].count_documents(filter_q)
    total_pages = max(1, math.ceil(total / page_size))
    skip = (page - 1) * page_size

    query_docs = (
        await db["queries"]
        .find(filter_q)
        .sort("created_at", -1)
        .skip(skip)
        .limit(page_size)
        .to_list(length=page_size)
    )
    query_ids = [str(q["_id"]) for q in query_docs]
    ticket_docs = (
        await db["tickets"]
        .find(
            {"query_id": {"$in": query_ids}},
            {"query_id": 1, "status": 1, "admin_reply": 1},
        )
        .to_list(length=len(query_ids))
        if query_ids
        else []
    )
    tickets_by_query = {t["query_id"]: t for t in ticket_docs}

    items: list[MyQuestionItem] = []
    for q in query_docs:
        qid = str(q["_id"])
        ticket = tickets_by_query.get(qid)
        citations = [Citation.model_validate(c) for c in q.get("citations", [])]
        items.append(
            MyQuestionItem(
                id=qid,
                question=q["question"],
                answer=q["answer"],
                status=q["status"],
                provider=q.get("provider", "none"),
                citations=citations,
                feedback=q.get("feedback"),
                ticket_status=ticket["status"] if ticket else None,
                admin_reply=ticket.get("admin_reply") if ticket else None,
                created_at=q["created_at"],
            )
        )
    return PaginatedMyQuestionsResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post("/{query_id}/feedback", response_model=FeedbackResponse)
async def submit_feedback(
    query_id: str,
    payload: FeedbackRequest,
    current_user: UserResponse = Depends(
        require_any_permission("queries:feedback_own", "queries:feedback_all")
    ),
    db: AsyncDatabase = Depends(get_database),
) -> FeedbackResponse:
    """Record thumbs-up/down feedback for a query owned by the current user."""
    oid = ObjectId(query_id) if ObjectId.is_valid(query_id) else query_id
    query_doc = await db["queries"].find_one({"_id": oid})
    if query_doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query not found",
        )
    if (
        query_doc.get("user_id") != current_user.id
        and "queries:feedback_all" not in current_user.permissions
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only rate your own queries",
        )

    await db["queries"].update_one(
        {"_id": oid},
        {"$set": {"feedback": payload.feedback}},
    )
    return FeedbackResponse(query_id=query_id, feedback=payload.feedback)
