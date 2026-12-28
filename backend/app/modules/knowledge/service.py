import hashlib
import io
import math
import re
from dataclasses import dataclass

import httpx
from pypdf import PdfReader

from app.core.config import get_settings

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PAGES = 100
MAX_EXTRACTED_CHARS = 500_000
EMBEDDING_DIMENSION = 1536


@dataclass(frozen=True)
class SourceText:
    text: str
    page_number: int | None = None
    section: str | None = None


@dataclass(frozen=True)
class ChunkText:
    content: str
    ordinal: int
    page_number: int | None = None
    section: str | None = None


class ExtractionError(ValueError):
    pass


def extract(filename: str, data: bytes) -> list[SourceText]:
    suffix = filename.rsplit(".", 1)[-1].lower()
    if suffix == "pdf":
        try:
            reader = PdfReader(io.BytesIO(data), strict=False)
            if reader.is_encrypted:
                raise ExtractionError("Encrypted PDFs are not supported.")
            if len(reader.pages) > MAX_PAGES:
                raise ExtractionError("PDF exceeds the 100-page limit.")
            parts = [
                SourceText(page.extract_text() or "", page_number=index + 1)
                for index, page in enumerate(reader.pages)
            ]
        except ExtractionError:
            raise
        except Exception as exc:
            raise ExtractionError("PDF text could not be extracted.") from exc
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ExtractionError("Text files must use UTF-8.") from exc
        if suffix == "md":
            section = None
            parts = []
            buffer: list[str] = []
            for line in text.splitlines():
                if line.lstrip().startswith("#") and line.lstrip("# ").strip():
                    if buffer:
                        parts.append(SourceText("\n".join(buffer), section=section))
                    section = line.lstrip("# ").strip()[:200]
                    buffer = []
                else:
                    buffer.append(line)
            if buffer:
                parts.append(SourceText("\n".join(buffer), section=section))
        else:
            parts = [SourceText(text)]
    total = sum(len(part.text) for part in parts)
    if total > MAX_EXTRACTED_CHARS:
        raise ExtractionError("Extracted text exceeds the 500,000-character limit.")
    if not any(part.text.strip() for part in parts):
        raise ExtractionError("No selectable text was found. Scanned PDFs need OCR.")
    return parts


def chunk_sources(parts: list[SourceText]) -> list[ChunkText]:
    chunks: list[ChunkText] = []
    for part in parts:
        words = re.findall(r"\S+", re.sub(r"\s+", " ", part.text).strip())
        for start in range(0, len(words), 350):
            window = words[max(0, start - 50) : start + 400]
            if not window:
                continue
            chunks.append(
                ChunkText(
                    content=" ".join(window),
                    ordinal=len(chunks),
                    page_number=part.page_number,
                    section=part.section,
                )
            )
    if not chunks:
        raise ExtractionError("No usable text was found.")
    return chunks


def fake_embedding(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSION
    words = re.findall(r"[a-z0-9]+", text.lower())
    for word in words:
        index = (
            int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big") % EMBEDDING_DIMENSION
        )
        vector[index] += 1.0
    if not words:
        vector[0] = 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


async def embed_texts(texts: list[str]) -> list[list[float]]:
    settings = get_settings()
    if settings.embedding_model == "fake":
        return [fake_embedding(text) for text in texts]
    key = settings.embedding_api_key or settings.chat_model_api_key
    if not key:
        raise RuntimeError("Embedding API key is not configured")
    vectors: list[list[float]] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client:
        for start in range(0, len(texts), 16):
            batch = texts[start : start + 16]
            response = await client.post(
                settings.embedding_url,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": settings.embedding_model, "input": batch, "dimensions": 1536},
            )
            response.raise_for_status()
            data = sorted(response.json()["data"], key=lambda item: item["index"])
            if len(data) != len(batch):
                raise RuntimeError("Embedding provider returned an incomplete batch")
            for item in data:
                vector = item["embedding"]
                if len(vector) != EMBEDDING_DIMENSION or not all(math.isfinite(v) for v in vector):
                    raise RuntimeError("Embedding dimensions or values are invalid")
                vectors.append(vector)
    return vectors
