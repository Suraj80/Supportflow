import io
import uuid

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.modules.knowledge.grounded import validate_draft
from app.modules.knowledge.retrieval import Evidence
from app.modules.knowledge.service import chunk_sources, extract


def test_extract_text_markdown_and_pdf_locations() -> None:
    text = chunk_sources(extract("policy.txt", b"Returns within 31 days."))
    assert text[0].page_number is None and text[0].content == "Returns within 31 days."
    markdown = chunk_sources(extract("policy.md", b"# Returns\nReturns within 31 days."))
    assert markdown[0].section == "Returns"

    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        }
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 30 100 Td (Returns within 31 days.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    buffer = io.BytesIO()
    writer.write(buffer)
    pdf = chunk_sources(extract("policy.pdf", buffer.getvalue()))
    assert pdf[0].page_number == 1
    assert "31 days" in pdf[0].content


def test_citations_require_valid_markers_in_each_sentence() -> None:
    evidence = [
        Evidence(
            chunk_id=uuid.uuid4(),
            document_id=uuid.uuid4(),
            filename="policy.md",
            page_number=None,
            section="Returns",
            content="Returns within 31 days.",
            score=0.8,
        )
    ]
    assert validate_draft("Returns are accepted within 31 days [1].", evidence)
    assert validate_draft("Returns are accepted within 31 days.", evidence) is None
    assert validate_draft("Returns are accepted [2].", evidence) is None
    assert validate_draft("Returns are accepted [1]. Shipping is free.", evidence) is None
