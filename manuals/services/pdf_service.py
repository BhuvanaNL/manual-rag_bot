import re
from pathlib import Path
import fitz  # PyMuPDF

class PDFValidationError(Exception):
    """Raised when PDF file validation fails."""
    pass

def validate_pdf_file(file_obj, max_size_mb: int = 50):
    """
    Validates uploaded file: checks file extension, %PDF magic bytes, and size limit.
    """
    name = getattr(file_obj, 'name', '')
    if not name.lower().endswith('.pdf'):
        raise PDFValidationError("Invalid file extension. Only .pdf files are accepted.")

    size = getattr(file_obj, 'size', None)
    if size and size > max_size_mb * 1024 * 1024:
        raise PDFValidationError(f"File size ({size / (1024*1024):.1f}MB) exceeds limit of {max_size_mb}MB.")

    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    header = file_obj.read(5)
    if hasattr(file_obj, 'seek'):
        file_obj.seek(pos)

    if not header.startswith(b'%PDF'):
        raise PDFValidationError("Invalid PDF header. File is corrupted or not a valid PDF document.")

def normalize_text(text: str) -> str:
    """Normalizes whitespace and cleans extracted text."""
    if not text:
        return ""
    # Normalize unicode spaces, line breaks, tabs
    text = re.sub(r'\r\n|\r', '\n', text)
    # Replace multiple horizontal spaces with single space
    text = re.sub(r'[ \t]+', ' ', text)
    # Collapse multiple blank lines to two
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()

def split_text_into_chunks(text: str, target_chunk_size: int = 1000, overlap: int = 150) -> list[str]:
    """
    Splits long text into overlapping chunks on sentence or paragraph boundaries.
    """
    if len(text) <= 1200:
        return [text]

    chunks = []
    # Split roughly by paragraph or sentence
    paragraphs = re.split(r'(\n\n+|\.\s+)', text)
    segments = []
    for i in range(0, len(paragraphs), 2):
        seg = paragraphs[i]
        delimiter = paragraphs[i+1] if i+1 < len(paragraphs) else ""
        combined = seg + delimiter
        if combined.strip():
            segments.append(combined)

    current_chunk = ""
    for seg in segments:
        if not current_chunk:
            current_chunk = seg
        elif len(current_chunk) + len(seg) <= target_chunk_size:
            current_chunk += seg
        else:
            chunks.append(current_chunk.strip())
            # Prepare next chunk with overlap
            if len(current_chunk) > overlap:
                # Find space in the overlap zone
                overlap_text = current_chunk[-overlap:]
                first_space = overlap_text.find(' ')
                if first_space != -1:
                    overlap_text = overlap_text[first_space+1:]
                current_chunk = overlap_text + " " + seg
            else:
                current_chunk = seg

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    return chunks if chunks else [text]

def extract_pdf_content(file_path_or_bytes) -> tuple[list[dict], int, list[str]]:
    """
    Extracts text per page from PDF using PyMuPDF.
    Returns:
      (chunks, total_pages, ingestion_warnings)
    Where each chunk is:
      {'page_number': int (1-based), 'chunk_index': int, 'text': str}
    """
    warnings = []
    chunks = []
    global_chunk_idx = 0

    if isinstance(file_path_or_bytes, (str, Path)):
        doc = fitz.open(str(file_path_or_bytes))
    elif isinstance(file_path_or_bytes, bytes):
        doc = fitz.open(stream=file_path_or_bytes, filetype="pdf")
    else:
        # File-like object
        content = file_path_or_bytes.read()
        doc = fitz.open(stream=content, filetype="pdf")

    total_pages = len(doc)
    empty_pages = []

    for page_idx in range(total_pages):
        page_num = page_idx + 1  # 1-based page numbers matching physical PDF pages
        page = doc[page_idx]
        raw_text = page.get_text("text")
        cleaned_text = normalize_text(raw_text)

        if not cleaned_text:
            empty_pages.append(page_num)
            continue

        page_chunks = split_text_into_chunks(cleaned_text, target_chunk_size=1000, overlap=150)
        for sub_idx, chunk_text in enumerate(page_chunks):
            chunks.append({
                'page_number': page_num,
                'chunk_index': global_chunk_idx,
                'page_sub_index': sub_idx,
                'text': chunk_text
            })
            global_chunk_idx += 1

    doc.close()

    if empty_pages:
        warnings.append(f"Pages with no extractable text skipped: {empty_pages}")

    return chunks, total_pages, warnings

