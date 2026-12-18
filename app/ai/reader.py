from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption


class UnreadableInvoice(Exception):
    pass


def build_converter() -> DocumentConverter:
    options = PdfPipelineOptions(
        do_ocr=True,
        do_table_structure=True,
        ocr_options=RapidOcrOptions(backend="onnxruntime"),
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def pdf_to_markdown(converter: DocumentConverter, path: Path, max_pages: int) -> str:
    try:
        result = converter.convert(path, max_num_pages=max_pages)
    except Exception as error:
        raise UnreadableInvoice(f"Docling could not read the file: {error}") from error
    markdown = result.document.export_to_markdown().strip()
    if not markdown:
        raise UnreadableInvoice("No text found in the file")
    return markdown
