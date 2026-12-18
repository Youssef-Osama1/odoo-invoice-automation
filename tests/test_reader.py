from pathlib import Path

import pytest

from app.ai.reader import UnreadableInvoice, build_converter, pdf_to_markdown


class FakeDocument:
    def __init__(self, markdown: str) -> None:
        self.markdown = markdown

    def export_to_markdown(self) -> str:
        return self.markdown


class FakeResult:
    def __init__(self, markdown: str) -> None:
        self.document = FakeDocument(markdown)


class FakeConverter:
    def __init__(self, markdown: str = "", error: Exception | None = None) -> None:
        self.markdown = markdown
        self.error = error
        self.calls: list[tuple[Path, int]] = []

    def convert(self, path: Path, max_num_pages: int) -> FakeResult:
        self.calls.append((path, max_num_pages))
        if self.error is not None:
            raise self.error
        return FakeResult(self.markdown)


def test_returns_the_markdown_stripped():
    converter = FakeConverter("\n## VOID - Tax Invoice\n\nTotal: 24,367.50\n\n")

    markdown = pdf_to_markdown(converter, Path("a.pdf"), max_pages=5)

    assert markdown == "## VOID - Tax Invoice\n\nTotal: 24,367.50"


def test_passes_the_page_limit():
    converter = FakeConverter("text")

    pdf_to_markdown(converter, Path("a.pdf"), max_pages=7)

    assert converter.calls == [(Path("a.pdf"), 7)]


@pytest.mark.parametrize("markdown", ["", "   \n\n "])
def test_file_without_text_is_unreadable(markdown):
    with pytest.raises(UnreadableInvoice, match="No text"):
        pdf_to_markdown(FakeConverter(markdown), Path("a.pdf"), max_pages=5)


def test_docling_error_is_unreadable():
    converter = FakeConverter(error=RuntimeError("broken xref"))

    with pytest.raises(UnreadableInvoice, match="broken xref"):
        pdf_to_markdown(converter, Path("a.pdf"), max_pages=5)


def test_converter_runs_ocr_and_tables():
    from docling.datamodel.base_models import InputFormat

    options = build_converter().format_to_options[InputFormat.PDF].pipeline_options

    assert options.do_ocr is True
    assert options.do_table_structure is True


def test_ocr_runs_on_onnxruntime_not_torch():
    from docling.datamodel.base_models import InputFormat

    options = build_converter().format_to_options[InputFormat.PDF].pipeline_options

    assert options.ocr_options.kind == "rapidocr"
    assert options.ocr_options.backend == "onnxruntime"
