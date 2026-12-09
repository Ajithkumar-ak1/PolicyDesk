import asyncio
import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.db import db_manager
from app.llm.router import LLMRouter
from app.schemas.retrieval import RetrievedChunk
from app.services.chat import SYSTEM_PROMPT, build_sources_prompt, validate_and_map_citations
from app.services.embeddings import EmbeddingService
from app.services.retrieval import RetrievalService

EVAL_FILE = Path(__file__).resolve().parent / "questions.jsonl"


class EvalQuestion(BaseModel):
    """Single evaluation case from questions.jsonl."""

    id: str
    question: str
    answerable: bool
    expected_title: Optional[str] = None
    expected_pages: list[int] = Field(default_factory=list)
    expected_keywords: list[str] = Field(default_factory=list)


class EvalSummary(BaseModel):
    """Aggregated evaluation metrics against Section 13 targets."""

    total: int
    answerable_total: int
    unanswerable_total: int
    retrieval_hit_at_5: float
    answer_accuracy: float
    refusal_accuracy: float
    meets_targets: bool


def load_eval_questions(path: Path = EVAL_FILE) -> list[EvalQuestion]:
    """Load evaluation cases from a JSONL file."""
    questions: list[EvalQuestion] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                questions.append(EvalQuestion.model_validate_json(stripped))
    return questions


def is_retrieval_hit(case: EvalQuestion, chunks: list[RetrievedChunk]) -> bool:
    """Return True if any top-5 retrieved chunk matches an expected page."""
    if not case.expected_pages:
        return False
    expected = set(case.expected_pages)
    return any(ch.page in expected for ch in chunks[:5])


def is_answer_correct(
    case: EvalQuestion,
    found: bool,
    answer: str,
    cited_pages: list[int],
) -> bool:
    """Check whether an answerable case was answered with expected keywords and page."""
    if not found:
        return False
    lower_ans = answer.lower()
    keywords_ok = all(kw.lower() in lower_ans for kw in case.expected_keywords)
    page_ok = not case.expected_pages or any(p in case.expected_pages for p in cited_pages)
    return keywords_ok and page_ok


def compute_eval_summary(
    cases: list[EvalQuestion],
    retrieval_hits: int,
    correct_answers: int,
    correct_refusals: int,
) -> EvalSummary:
    """Compute hit@5, answer accuracy, refusal accuracy, and target pass/fail."""
    answerable_total = sum(1 for c in cases if c.answerable)
    unanswerable_total = sum(1 for c in cases if not c.answerable)

    hit_rate = round((retrieval_hits / answerable_total) * 100.0, 2) if answerable_total else 0.0
    ans_rate = round((correct_answers / answerable_total) * 100.0, 2) if answerable_total else 0.0
    ref_rate = round((correct_refusals / unanswerable_total) * 100.0, 2) if unanswerable_total else 0.0

    meets = hit_rate >= 90.0 and ans_rate >= 85.0 and ref_rate >= 90.0
    return EvalSummary(
        total=len(cases),
        answerable_total=answerable_total,
        unanswerable_total=unanswerable_total,
        retrieval_hit_at_5=hit_rate,
        answer_accuracy=ans_rate,
        refusal_accuracy=ref_rate,
        meets_targets=meets,
    )


async def run_evaluation(settings: Optional[Settings] = None) -> EvalSummary:
    """Run live evaluation against Qdrant and the LLM router."""
    cfg = settings or get_settings()
    cases = load_eval_questions()
    await db_manager.connect(cfg)
    if db_manager.qdrant_client is None:
        raise RuntimeError("QDRANT_URL must be configured to run live evaluation")

    retrieval = RetrievalService(
        qdrant=db_manager.qdrant_client,
        embedder=EmbeddingService(cfg),
        settings=cfg,
    )
    router = LLMRouter.from_settings(cfg)

    retrieval_hits = 0
    correct_answers = 0
    correct_refusals = 0

    try:
        for case in cases:
            res = await retrieval.retrieve(case.question)
            if case.answerable and is_retrieval_hit(case, res.chunks):
                retrieval_hits += 1

            if not res.sufficient_evidence:
                if not case.answerable:
                    correct_refusals += 1
                continue

            prompt = build_sources_prompt(
                case.question, res.chunks, max_context_chars=cfg.max_context_chars
            )
            llm_out, _ = await router.generate(SYSTEM_PROMPT, prompt)
            citations = validate_and_map_citations(llm_out.citation_ids, res.chunks)
            cited_pages = [c.page for c in citations]

            if case.answerable:
                if is_answer_correct(case, llm_out.found, llm_out.answer, cited_pages):
                    correct_answers += 1
            else:
                if not llm_out.found:
                    correct_refusals += 1
    finally:
        await db_manager.close()

    return compute_eval_summary(cases, retrieval_hits, correct_answers, correct_refusals)


if __name__ == "__main__":
    summary = asyncio.run(run_evaluation())
    print(summary.model_dump_json(indent=2))
