import sys
from pathlib import Path

from app.ai.reader import build_converter, pdf_to_markdown

converter = build_converter()
markdown = pdf_to_markdown(converter, Path(sys.argv[1]), max_pages=20)
print(markdown)
