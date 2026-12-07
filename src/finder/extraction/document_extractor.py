
from pathlib import Path
import fitz
from docx import Document
from pptx import Presentation


def extract_pdf(file_path: Path) -> str:
    """Extract text from a PDF document."""

    text_parts = []

    with fitz.open(file_path) as pdf:
        for page in pdf:
            text_parts.append(page.get_text("text"))

    return "\n".join(text_parts)


def extract_docx(file_path: Path) -> str:
    """Extract text from a Word document."""

    document = Document(file_path)

    text_parts = []

    # Extract paragraphs
    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            text_parts.append(paragraph.text)

    # Extract tables
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            text_parts.append(" | ".join(cells))

    return "\n".join(text_parts)


def extract_pptx(file_path: Path) -> str:
    """Extract text from a PowerPoint presentation."""

    presentation = Presentation(file_path)

    text_parts = []

    for slide_number, slide in enumerate(presentation.slides, start=1):

        text_parts.append(f"\nSlide {slide_number}")

        for shape in slide.shapes:

            if shape.has_text_frame:
                text = shape.text.strip()

                if text:
                    text_parts.append(text)

            if shape.has_table:
                for row in shape.table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    text_parts.append(" | ".join(cells))

    return "\n".join(text_parts)


def extract_txt(file_path: Path) -> str:
    """Extract text from a plain text file."""

    try:
        return file_path.read_text(encoding="utf-8-sig")

    except UnicodeDecodeError:
        return file_path.read_text(encoding="cp1252")


def extract_text(file_path: Path) -> str:
    """Identify the document format and extract its contents."""

    extension = file_path.suffix.lower()

    extractors = {
        ".pdf": extract_pdf,
        ".docx": extract_docx,
        ".pptx": extract_pptx,
        ".txt": extract_txt
    }

    extractor = extractors.get(extension)

    if extractor is None:
        raise ValueError(f"Unsupported file format: {extension}")

    extracted = extractor(file_path)

    # Normalise line endings and remove null characters.
    extracted = extracted.replace("\x00", "")
    extracted = extracted.replace("\r\n", "\n").replace("\r", "\n")

    return extracted.strip()
