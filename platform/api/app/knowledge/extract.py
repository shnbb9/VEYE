"""Turning an uploaded document into the text the knowledge base indexes.

Until now this environment ingested plain text and Markdown only, which meant
an administrator could not load any of the client's actual source material:
Cara's documents are Word files and PDFs. A knowledge base that refuses the
documents it exists to hold is not a knowledge base.

Three formats, and a refusal for everything else:

- **text / Markdown** — decoded as UTF-8, unchanged from before.
- **DOCX** — read with the standard library. A .docx is a zip of XML, so this
  needs no dependency at all: paragraphs and table cells in document order.
- **PDF** — read with `pypdf`, page by page.

What is deliberately *not* done here:

- **No OCR.** A scanned PDF has no text layer, and silently indexing an empty
  document would leave an administrator believing the content was loaded. An
  empty extraction is reported as a failure that names the likely cause.
- **No images, no charts, no embedded objects.** The extractor says so in its
  note rather than leaving a reader to assume a diagram was understood.
- **No .doc.** The old binary format is a different problem entirely; the
  refusal says to save as .docx rather than failing obscurely.

Uploads are untrusted input, so both readers are bounded: a zip is checked for
its uncompressed size before anything is read out of it, and a PDF is capped
at a page count. The caller has already bounded the stored bytes; these bounds
are about what the bytes expand into.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

TEXT_CONTENT_TYPES = {"text/plain", "text/markdown", "text/x-markdown"}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown"}

DOCX_CONTENT_TYPES = {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
DOCX_EXTENSIONS = {".docx"}

PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf"}
PDF_EXTENSIONS = {".pdf"}

SUPPORTED_EXTENSIONS = sorted(TEXT_EXTENSIONS | DOCX_EXTENSIONS | PDF_EXTENSIONS)

# A .docx that expands to more than this is not a document anyone wrote.
MAX_UNCOMPRESSED_BYTES = 60 * 1024 * 1024
MAX_PDF_PAGES = 400

# How a note starts when part of the document was not read. The console shows
# such a note as a warning, not as a remark.
PARTLY_READ = "Not fully read"


class ExtractionError(Exception):
    """The bytes could not be turned into text. `status_code` is how the API
    should answer: 415 for a format, 422 for a file that is the right format
    but unreadable."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class Extracted:
    text: str
    kind: str   # "text" | "docx" | "pdf"
    # What was taken and what was not, kept with the document so an
    # administrator can see why a source reads thinner than the original.
    note: str


def extension_of(filename: str) -> str:
    return "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def kind_of(filename: str, content_type: str) -> str | None:
    """Which reader handles this, by extension, or by declared type without one
    that is known.

    The name comes first because browsers and operating systems disagree about
    types often enough that trusting the header rejects real documents, and
    would read a broken .pdf that calls itself text as if it were words.
    """
    declared = (content_type or "").split(";")[0].strip().lower()
    extension = extension_of(filename)
    kinds = (("text", TEXT_EXTENSIONS, TEXT_CONTENT_TYPES), ("docx", DOCX_EXTENSIONS, DOCX_CONTENT_TYPES), ("pdf", PDF_EXTENSIONS, PDF_CONTENT_TYPES))
    return next((kind for kind, extensions, _ in kinds if extension in extensions), None) or next((kind for kind, _, types in kinds if declared in types), None)


def extract(filename: str, content_type: str, data: bytes) -> Extracted:
    kind = kind_of(filename, content_type)
    if kind is None:
        if extension_of(filename) == ".doc":
            raise ExtractionError(
                415, "The old .doc format is not read. Save the file as .docx and upload it again.")
        raise ExtractionError(
            415,
            "That file type is not ingested. Supported: "
            + ", ".join(SUPPORTED_EXTENSIONS) + ".")
    if kind == "text":
        return _extract_text(data)
    if kind == "docx":
        return _extract_docx(data)
    return _extract_pdf(data)


# ---- text -------------------------------------------------------------------

def _extract_text(data: bytes) -> Extracted:
    if data.startswith((b"%PDF-", b"PK\x03\x04")) or b"\x00" in data:
        raise ExtractionError(422, "This is not a plain text file, whatever its name says. Upload the original document.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExtractionError(422, "The document is not UTF-8 text.") from exc
    return Extracted(text=text, kind="text", note="Plain text, taken whole.")


# ---- docx -------------------------------------------------------------------

def _extract_docx(data: bytes) -> Extracted:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ExtractionError(422, "That file is not a readable .docx (a .docx is a zip archive).") from exc

    with archive:
        total = sum(info.file_size for info in archive.infolist())
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ExtractionError(413, "That .docx expands to more than 60 MB and was not read.")
        if "word/document.xml" not in archive.namelist():
            raise ExtractionError(422, "That .docx has no document body (word/document.xml is missing).")
        try:
            # defusedxml: an uploaded file is untrusted, and a DTD or an entity
            # in a document body has no business there (billion laughs,
            # external entities). Refused the same way as malformed XML.
            root = SafeET.fromstring(archive.read("word/document.xml"))
        except (ET.ParseError, DefusedXmlException) as exc:
            raise ExtractionError(422, "The .docx body could not be parsed.") from exc
        has_images = any(name.startswith("word/media/") for name in archive.namelist())
        levels = _heading_levels(archive)

    # Paragraphs in document order. `iter` is recursive, so paragraphs inside
    # tables and text boxes come through in place rather than being lost.
    paragraphs = []
    for node in root.iter(W + "p"):
        text = _paragraph_text(node)
        # Said the way the chunker reads one, so a passage keeps the heading
        # it stood under. Without it a Word file came out as one long section.
        level = _heading_level(node, levels) if text else None
        paragraphs.append(f"{'#' * level} {text}" if level else text)

    tables = sum(1 for _ in root.iter(W + "tbl"))
    body = _collapse_blank_runs(paragraphs)
    if not body.strip():
        raise ExtractionError(
            422,
            "No text was found in that .docx. If the content is images of text, it needs to be "
            "typed or run through OCR before it can be indexed.")

    note = f"Word document: {sum(1 for p in paragraphs if p)} paragraphs with text"
    if tables:
        note += f", {tables} table(s) read in place"
    if has_images:
        note += ". Images were not read"
    note += "."
    return Extracted(text=body, kind="docx", note=note)


def _paragraph_text(node) -> str:
    """Its words. A tab or a line break is a gap between two of them."""
    parts = []
    for run in node.iter(W + "r"):
        for item in run:
            if item.tag == W + "t":
                parts.append(item.text or "")
            elif item.tag in (W + "tab", W + "br", W + "cr"):
                parts.append(" ")
    return re.sub(r"[ \t]{2,}", " ", "".join(parts)).strip()


_HEADING_NAME = re.compile(r"^heading ?([1-9])$")


def _named_level(name: str) -> int | None:
    name = (name or "").strip().lower()
    match = _HEADING_NAME.match(name)
    return min(int(match.group(1)), 6) if match else 1 if name == "title" else None


def _heading_levels(archive: zipfile.ZipFile) -> dict[str, int]:
    """Which of the document's styles are headings. Word keeps the built-in
    names in English whatever language it runs in; the ids it translates. A
    style sheet that cannot be read costs the headings and nothing else."""
    if "word/styles.xml" not in archive.namelist():
        return {}
    try:
        root = SafeET.fromstring(archive.read("word/styles.xml"))
    except (ET.ParseError, DefusedXmlException):
        return {}
    levels: dict[str, int] = {}
    for style in root.iter(W + "style"):
        name = style.find(W + "name")
        level = _named_level(name.get(W + "val", "")) if name is not None else None
        if level and style.get(W + "styleId"):
            levels[style.get(W + "styleId")] = level
    return levels


def _heading_level(node, levels: dict[str, int]) -> int | None:
    style = node.find(f"{W}pPr/{W}pStyle")
    if style is None:
        return None
    key = style.get(W + "val", "")
    return levels.get(key) or _named_level(key)


def _collapse_blank_runs(paragraphs: list[str]) -> str:
    """One blank line between blocks, never three.

    The chunker splits on blank lines, so a Word file full of empty spacing
    paragraphs would otherwise chunk into fragments.
    """
    out: list[str] = []
    for text in paragraphs:
        if text:
            out.append(text)
        elif out and out[-1] != "":
            out.append("")
    return "\n".join(out).strip()


# ---- pdf --------------------------------------------------------------------

def _extract_pdf(data: bytes) -> Extracted:
    try:  # pragma: no cover - import guard
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError(
            415, "PDF reading is not available in this deployment (the 'pypdf' package is missing).") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            # An empty password opens most "protected" PDFs; a real one does not.
            try:
                reader.decrypt("")
            except Exception as exc:  # pragma: no cover - depends on the file
                raise ExtractionError(422, "That PDF is password protected and was not read.") from exc
        pages = reader.pages
    except ExtractionError:
        raise
    except PdfReadError as exc:
        raise ExtractionError(422, "That PDF could not be read.") from exc
    except Exception as exc:  # pragma: no cover - pypdf raises a wide range
        raise ExtractionError(422, "That PDF could not be read.") from exc

    count = len(pages)
    if count > MAX_PDF_PAGES:
        raise ExtractionError(413, f"That PDF has {count} pages; the limit is {MAX_PDF_PAGES}.")

    blocks: list[str] = []
    silent: list[int] = []
    for number, page in enumerate(pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # pragma: no cover - a single bad page
            text = ""
        text = _tidy_pdf_text(text)
        if text:
            blocks.append(text)
        else:
            silent.append(number)

    body = "\n\n".join(blocks).strip()
    if not body:
        raise ExtractionError(
            422,
            f"No text was found in those {count} page(s). A scanned PDF has no text layer and "
            f"needs OCR before it can be indexed.")

    note = f"PDF: {len(blocks)} of {count} page(s) carried text. Images and figures were not read."
    if silent:
        shown = ", ".join(str(n) for n in silent[:12]) + (" and more" if len(silent) > 12 else "")
        note = f"{PARTLY_READ}: no text was found on page(s) {shown}, which may be scans or pictures. {note}"
    return Extracted(text=body, kind="pdf", note=note)


_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
_SOFT_WRAP = re.compile(r"(?<![\n.:;!?])\n(?![\n\s•\-\d])")


def _tidy_pdf_text(text: str) -> str:
    """PDF extraction breaks lines where the page did, not where the sentence
    does. Rejoining them matters because the chunker works on paragraphs and
    the embedder works on words: "inflamm-\\nation" is not a word."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = _SOFT_WRAP.sub(" ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
