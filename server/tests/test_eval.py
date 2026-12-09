from eval.run_eval import (
    EvalQuestion,
    compute_eval_summary,
    is_answer_correct,
    is_retrieval_hit,
    load_eval_questions,
)
from app.schemas.retrieval import RetrievedChunk


def test_questions_jsonl_counts_and_schema() -> None:
    cases = load_eval_questions()
    assert len(cases) == 40
    answerable = [c for c in cases if c.answerable]
    unanswerable = [c for c in cases if not c.answerable]
    assert len(answerable) == 30
    assert len(unanswerable) == 10
    assert all(len(c.expected_pages) >= 1 for c in answerable)


def test_eval_metrics_and_targets() -> None:
    cases = load_eval_questions()
    passing = compute_eval_summary(
        cases,
        retrieval_hits=28,   # 93.33% >= 90%
        correct_answers=26,  # 86.67% >= 85%
        correct_refusals=9,  # 90.00% >= 90%
    )
    assert passing.meets_targets is True
    assert passing.retrieval_hit_at_5 >= 90.0
    assert passing.answer_accuracy >= 85.0
    assert passing.refusal_accuracy >= 90.0

    failing = compute_eval_summary(
        cases,
        retrieval_hits=25,
        correct_answers=24,
        correct_refusals=8,
    )
    assert failing.meets_targets is False


def test_is_retrieval_hit_and_answer_correct() -> None:
    case = EvalQuestion(
        id="q01",
        question="How many annual leave days?",
        answerable=True,
        expected_pages=[2],
        expected_keywords=["20", "annual leave"],
    )
    chunk = RetrievedChunk(
        citation_id="C1",
        point_id="p1",
        document_id="d1",
        title="Employee Handbook",
        page=2,
        chunk_index=0,
        text="Full-time employees receive 20 days of annual leave.",
        score=0.85,
    )
    assert is_retrieval_hit(case, [chunk]) is True
    assert is_answer_correct(case, True, "Employees get 20 days of annual leave.", [2]) is True
    assert is_answer_correct(case, True, "Employees get 20 days of annual leave.", [5]) is False
    assert is_answer_correct(case, False, "", []) is False
