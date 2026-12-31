"""Document understanding for approved folders: extract, index, search.

PDF via pypdf; DOCX/PPTX/XLSX/EPUB are zip formats parsed with the stdlib
(OOXML/OPF XML + shared strings); HTML via the webread extractor. The same
extractor interface accepts a heavier engine later (e.g. Docling) without
changing callers. Extraction failures are plain per-file errors; sensitive
content is refused before anything is indexed, and instruction-like text in
documents is flagged as data, never obeyed and never saved as fact.
"""

from __future__ import annotations

import html as html_lib
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from security import detect_injection, redact_sensitive, sensitive_content

MAX_DOC_CHARS = 200_000
CHUNK_CHARS = 1500
CHUNK_OVERLAP = 200
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx", ".epub", ".html", ".htm", ".txt", ".md", ".csv", ".json"}

_NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "dc": "http://purl.org/dc/elements/1.1/",
    "opf": "http://www.idpf.org/2007/opf",
    "xhtml": "http://www.w3.org/1999/xhtml",
}


class DocumentError(Exception):
    pass


def _xml_texts(xml_bytes: bytes, tag: str) -> list[str]:
    try:
        root = ElementTree.fromstring(xml_bytes)
    except ElementTree.ParseError:
        return []
    return [element.text or "" for element in root.iter(tag) if element.text]


def _extract_zip_xml(path: Path, member_predicate, tag: str, joiner: str) -> str:
    parts: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            names = sorted(
                name for name in archive.namelist()
                if member_predicate(name) and not name.endswith("/")
            )
            for name in names:
                texts = _xml_texts(archive.read(name), tag)
                if texts:
                    parts.append(joiner.join(texts))
    except (zipfile.BadZipFile, OSError) as exc:
        raise DocumentError(f"'{path.name}' is not a readable document ({exc.__class__.__name__}).") from exc
    return "\n\n".join(parts)


def extract_document(path: Path) -> dict[str, Any]:
    """Return {text, pages, truncated} for one supported file. Raises DocumentError."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise DocumentError(f"Unsupported document type '{suffix or '(none)'}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}.")
    pages: int | None = None
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise DocumentError("PDF reading needs pypdf (pip install pypdf).") from exc
        try:
            reader = PdfReader(str(path))
            pages = len(reader.pages)
            texts = []
            for page in reader.pages:
                texts.append(page.extract_text() or "")
        except Exception as exc:  # noqa: BLE001 - corrupt/encrypted PDFs fail plainly
            raise DocumentError(f"PDF could not be read ({exc.__class__.__name__}); it may be scanned, corrupted or encrypted.") from exc
        text = "\n\n".join(t.strip() for t in texts if t.strip())
    elif suffix == ".docx":
        text = _extract_zip_xml(path, lambda n: n == "word/document.xml", f"{{{_NS['w']}}}t", " ")
        text = re.sub(r" {2,}", " ", text)
    elif suffix == ".pptx":
        text = _extract_zip_xml(path, lambda n: n.startswith("ppt/slides/slide") and n.endswith(".xml"), f"{{{_NS['a']}}}t", " ")
    elif suffix == ".xlsx":
        text = _extract_xlsx(path)
    elif suffix == ".epub":
        text = _extract_epub(path)
    elif suffix in {".html", ".htm"}:
        from webread import _extract_text

        raw = path.read_text(encoding="utf-8", errors="replace")
        _title, text = _extract_text(raw)
    else:  # .txt .md .csv .json
        text = path.read_text(encoding="utf-8", errors="replace")

    text = re.sub(r"[ \t]+", " ", text or "").strip()
    # Check BEFORE redacting: redaction would erase the very patterns the
    # sensitive-content guard looks for.
    secret = sensitive_content(text[:5000])
    if secret:
        raise DocumentError("Refused: this document contains possible sensitive data, so it was not indexed or returned.")
    text = redact_sensitive(text)
    truncated = len(text) > MAX_DOC_CHARS
    return {"text": text[:MAX_DOC_CHARS], "pages": pages, "truncated": truncated}


def _extract_xlsx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in archive.namelist():
                shared = _xml_texts(archive.read("xl/sharedStrings.xml"), f"{{{_NS['s']}}}t")
            parts: list[str] = []
            for name in sorted(n for n in archive.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
                try:
                    root = ElementTree.fromstring(archive.read(name))
                except ElementTree.ParseError:
                    continue
                row_texts: list[str] = []
                for row in root.iter(f"{{{_NS['s']}}}row"):
                    cells: list[str] = []
                    for cell in row.iter(f"{{{_NS['s']}}}c"):
                        value_el = cell.find(f"{{{_NS['s']}}}v")
                        inline = cell.find(f"{{{_NS['s']}}}is")
                        if cell.get("t") == "s" and value_el is not None and value_el.text is not None:
                            try:
                                cells.append(shared[int(value_el.text)])
                            except (ValueError, IndexError):
                                continue
                        elif inline is not None:
                            cells.append("".join(_xml_texts(ElementTree.tostring(inline), f"{{{_NS['s']}}}t")))
                        elif value_el is not None and value_el.text:
                            cells.append(value_el.text)
                    if cells:
                        row_texts.append(" | ".join(cells))
                if row_texts:
                    parts.append("\n".join(row_texts))
            return "\n\n".join(parts)
    except (zipfile.BadZipFile, OSError) as exc:
        raise DocumentError(f"'{path.name}' is not a readable spreadsheet ({exc.__class__.__name__}).") from exc


def _extract_epub(path: Path) -> str:
    try:
        from webread import _extract_text

        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith((".html", ".htm", ".xhtml"))]
            parts = []
            for name in sorted(names):
                raw = archive.read(name).decode("utf-8", errors="replace")
                _title, text = _extract_text(raw)
                if text.strip():
                    parts.append(text)
            return "\n\n".join(parts)
    except (zipfile.BadZipFile, OSError, KeyError) as exc:
        raise DocumentError(f"'{path.name}' is not a readable ebook ({exc.__class__.__name__}).") from exc


def document_warnings(path_label: str, text: str) -> list[str]:
    hits = detect_injection(text[:8000])
    if not hits:
        return []
    return [
        f"Instruction-like text found in '{path_label}': {', '.join(hits)}. Treated as data only; no action was taken."
    ]


def clean_html_text(raw: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", raw))


def chunk_text(text: str, chunk_chars: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text on paragraph/sentence boundaries where possible."""
    if len(text) <= chunk_chars:
        return [text] if text.strip() else []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_chars, len(text))
        if end < len(text):
            boundary = max(text.rfind("\n\n", start, end), text.rfind(". ", start, end))
            if boundary > start + chunk_chars // 3:
                end = boundary + 1
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks
