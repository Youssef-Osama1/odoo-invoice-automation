import sys
from pathlib import Path

from app.ai.extractor import build_extractor, extract_invoice
from app.ai.models import groq_model
from app.ai.reader import build_converter, pdf_to_markdown
from app.core.config import get_settings

settings = get_settings()
markdown = pdf_to_markdown(build_converter(), Path(sys.argv[1]), settings.max_invoice_pages)
agent = build_extractor(groq_model(settings, settings.extraction_model))
extraction = extract_invoice(agent, markdown)
print(extraction.model_dump_json(indent=2))
