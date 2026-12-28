"""Run retrieval/citation/refusal evaluation against an existing organization."""

import argparse
import asyncio
import json
import uuid
from pathlib import Path

from app.db.session import engine
from app.modules.knowledge.grounded import REFUSAL, answer_question
from app.modules.knowledge.retrieval import retrieve


async def evaluate(organization_id: uuid.UUID, dataset: Path) -> dict:
    cases = json.loads(dataset.read_text(encoding="utf-8"))
    results = []
    for case in cases:
        evidence = await retrieve(organization_id, case["question"])
        answer = await answer_question(case["question"], evidence)
        expected = case["expected_document"]
        positions = [
            index for index, item in enumerate(evidence, start=1) if item.filename == expected
        ]
        cited = [citation["filename"] for citation in answer.citations]
        results.append(
            {
                "question": case["question"],
                "expected_document": expected,
                "retrieved": [item.filename for item in evidence],
                "answer": answer.text,
                "citations": cited,
                "recall_at_5": bool(positions) if expected else None,
                "reciprocal_rank": 1 / min(positions) if positions else 0.0 if expected else None,
                "correct_refusal": (answer.text == REFUSAL) if expected is None else None,
                "correct_citation": (bool(cited) and all(name == expected for name in cited))
                if expected
                else None,
            }
        )
    answerable = [row for row in results if row["expected_document"]]
    unanswerable = [row for row in results if row["expected_document"] is None]
    metrics = {
        "cases": len(results),
        "recall_at_5": sum(row["recall_at_5"] for row in answerable) / len(answerable)
        if answerable
        else None,
        "mrr": sum(row["reciprocal_rank"] for row in answerable) / len(answerable)
        if answerable
        else None,
        "citation_accuracy": sum(row["correct_citation"] for row in answerable) / len(answerable)
        if answerable
        else None,
        "refusal_accuracy": sum(row["correct_refusal"] for row in unanswerable) / len(unanswerable)
        if unanswerable
        else None,
    }
    return {"metrics": metrics, "results": results}


async def run(organization_id: uuid.UUID, dataset: Path) -> None:
    try:
        print(json.dumps(await evaluate(organization_id, dataset), indent=2))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("organization_id", type=uuid.UUID)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "evals" / "knowledge_cases.json",
    )
    args = parser.parse_args()
    asyncio.run(run(args.organization_id, args.dataset))


if __name__ == "__main__":
    main()
