"""Check configured live embeddings and grounded chat without printing credentials."""

import asyncio
import uuid

import httpx

from app.modules.knowledge.grounded import REFUSAL, answer_question
from app.modules.knowledge.retrieval import Evidence
from app.modules.knowledge.service import embed_texts


async def main() -> None:
    try:
        vectors = await embed_texts(["When can the violet kettle be returned?"])
        print(f"Embedding dimensions: {len(vectors[0])}")
        evidence = [
            Evidence(
                chunk_id=uuid.uuid4(),
                document_id=uuid.uuid4(),
                filename="sample.md",
                page_number=None,
                section="Returns",
                content="The violet kettle can be returned within 31 days of delivery.",
                score=0.9,
            )
        ]
        answer = await answer_question(
            "When can the violet kettle be returned?",
            evidence,
        )
        print(f"Grounded reply: {answer.text}")
        print(f"Citation count: {len(answer.citations)}")
        unsupported = await answer_question("What is the international shipping price?", evidence)
        print(f"Unsupported question refused: {unsupported.text == REFUSAL}")
    except httpx.HTTPStatusError as exc:
        print(f"Provider rejected the request (HTTP {exc.response.status_code}).")
    except (httpx.ConnectError, httpx.TimeoutException) as exc:
        print(f"Provider connection failed: {type(exc).__name__}.")


if __name__ == "__main__":
    asyncio.run(main())
