"""Offline readers. Only the named file and selected in-archive XML parts are read."""

from __future__ import annotations

import re
import stat
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree as ET

from .model import Block, Document, InputError

_REFERENCES = re.compile(
    r"(?:(?:\d+(?:\.\d+)*|[IVXLCDM]+)[.)]?\s+)?"
    r"(?:references|bibliography|works cited|literature cited)\s*:?",
    re.I,
)
_CAPTION = re.compile(
    r"^(?:fig(?:ure)?\.?|table)\s+(?:\d+[a-z]?|[ivxlcdm]+)(?:[.:]|\s*$)", re.I
)
_MATH = "⟨math⟩"
# A backtick run closes only a span opened by a run of equal length.
_CODE_SPAN = re.compile(r"(?<![\\\x60])(\x60+)(?!\x60).+?(?<!\x60)\1(?!\x60)", re.S)
_BLOCK_START = re.compile(r"^(?:$|#{1,6}\s|\||[-+*]\s|\d+[.)]\s|\x60{3}|~{3}|[=-]+$)")
_MAX_XML = 32 * 1024 * 1024


def _warn(doc: Document, message: str) -> None:
    if message not in doc.warnings:
        doc.warnings.append(message)


def _manuscript(path: Path, doc: Document, blocks: Iterator[Block]) -> Document:
    for block in blocks:
        if block.kind != "table" and _REFERENCES.fullmatch(block.text.strip()):
            _warn(doc, "Reading stopped at the bibliography heading.")
            break
        if block.kind == "bibliography":
            _warn(doc, "Bibliography paragraphs were omitted.")
        else:
            doc.blocks.append(block)
    if not doc.blocks:
        message = f"{path.name} has no extractable manuscript text."
        raise InputError(" ".join([message, *doc.warnings]))
    return doc


def _markdown_code(lines: list[str], start: int, doc: Document) -> int:
    """Match inline code once per paragraph, keeping each physical line in place."""
    stop = start + 1
    if not _BLOCK_START.match(lines[start].strip()):
        while stop < len(lines) and not _BLOCK_START.match(lines[stop].strip()):
            stop += 1

    def placeholder(match: re.Match[str]) -> str:
        return "⟨code⟩" + "\n⟨code⟩" * match[0].count("\n")

    text, count = _CODE_SPAN.subn(placeholder, "\n".join(lines[start:stop]))
    if count:
        _warn(doc, "Inline code was replaced with placeholders.")
        lines[start:stop] = text.split("\n")
    return stop


def _markdown_inline(line: str, doc: Document) -> str:
    # Preserve link labels. Never open links, images or includes.
    line = re.sub(r"!?\[([^\]\n]+)\]\([^\n)]*\)", r"\1", line)
    line, count = re.subn(r"(?<!\\)\$(?!\s)[^$\n]+(?<!\s)\$(?!\d)", _MATH, line)
    if count:
        _warn(doc, "Inline equations were replaced with placeholders.")
    line = re.sub(r"(\*\*|__|~~)(.+?)\1", r"\2", line)
    return re.sub(r"(?<![\w*])\*([^*\n]+)\*(?!\w)", r"\1", line)


def _paragraphs(
    text: str, path: Path, doc: Document, *, markdown: bool = False, page: int | None = None
) -> Iterator[Block]:
    """Keep physical line breaks inside paragraphs for line-based diagnostics."""
    lines = text.splitlines()
    pending: list[str] = []
    first = 1
    fence = ""
    underline = 0
    code_through = 0

    def block() -> Block:
        prose = "\n".join(pending)
        pending.clear()
        return Block(
            prose, path.name, first, "caption" if _CAPTION.match(prose) else "body", page
        )

    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if markdown:
            if number == underline:
                continue
            if fence:
                if line.startswith(fence) and not line.strip(fence[0]):
                    fence = ""
                continue
            opener = re.match(r"^(\x60{3,}(?=[^\x60]*$)|~{3,})", line)
            if opener:
                if pending:
                    yield block()
                fence = opener[1]
                _warn(doc, "Fenced code blocks were omitted.")
                continue
            if number > code_through and "\x60" in line:
                code_through = _markdown_code(lines, number - 1, doc)
                line = lines[number - 1].strip()
            title = re.match(r"^#{1,6}\s+(.+)", line)
            if title:
                line = re.sub(r"\s+#+\s*$", "", title[1]).strip()
            elif line and number < len(lines) and re.fullmatch(r"=+|-+", lines[number].strip()):
                underline = number + 1
            line = _markdown_inline(line, doc).strip()
            if title or number + 1 == underline:
                if pending:
                    yield block()
                if line:
                    yield Block(line, path.name, number, "heading")
                continue
            if line.startswith("|") and line.endswith("|"):
                if pending:
                    yield block()
                cells = [item.strip() for item in line[1:-1].split("|")]
                if any(cells) and not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                    yield Block(" | ".join(cells), path.name, number, "table")
                continue
            bullet = re.match(r"^(?:[-+*]|\d+[.)])\s+(.+)", line)
            if bullet:
                if pending:
                    yield block()
                line = bullet[1]
        if _REFERENCES.fullmatch(line):
            if pending:
                yield block()
            yield Block(line, path.name, number, "heading", page)
            return
        if pending:
            # PDF content streams often lack blank lines after a caption.
            complete_caption = _CAPTION.match(pending[0]) and (
                pending[-1].endswith((".", "!", "?"))
                or (page is not None and pending[-1].isupper() and not line.isupper())
            )
            if not line or complete_caption or _CAPTION.match(line):
                yield block()
        if line:
            if not pending:
                first = number
            pending.append(line)
    if pending:
        yield block()


def _text(path: Path) -> Document:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"Save {path.name} as UTF-8 text before checking it.") from exc
    return from_text(text, path)


def from_text(text: str, path: Path | None = None) -> Document:
    """Use identical line numbers and bibliography handling for files and pipes."""
    doc = Document([], sources=[] if path is None else [path])
    path = path or Path("<stdin>")
    text = text.removeprefix("\ufeff")
    if "\x00" in text:
        raise InputError(f"{path.name} contains binary data. Supply a UTF-8 text file.")
    return _manuscript(
        path, doc, _paragraphs(text, path, doc, markdown=path.suffix.lower() == ".md")
    )


def _pdf_pages(path: Path, *, layout: bool) -> list[str]:
    if not path.is_file():
        raise InputError(f"Cannot open {path.name} as a regular file.")
    requirement = "PDF support requires pypdf>=5. Install ieee-enago-check[pdf]."
    try:
        import pypdf
    except ImportError as exc:
        raise InputError(requirement) from exc
    version = getattr(pypdf, "__version__", "").partition(".")[0]
    if not version.isdecimal() or int(version) < 5:
        raise InputError(requirement)
    try:
        with path.open("rb") as stream:
            pdf = pypdf.PdfReader(stream)
            if pdf.is_encrypted:
                raise InputError(f"{path.name} is encrypted. Supply an unencrypted PDF.")
            mode = "layout" if layout else "plain"
            pages = [page.extract_text(extraction_mode=mode) or "" for page in pdf.pages]
    except InputError:
        raise
    except Exception as exc:
        # Third-party parsers can surface several exception types for damaged streams.
        raise InputError(f"Could not read {path.name} as a PDF.") from exc
    if not any(page.strip() for page in pages):
        raise InputError(f"{path.name} has no extractable PDF text. Use local OCR for scans.")
    return pages


def pdf_text(path: Path) -> str:
    """Return layout text from every PDF page, including references, separated by form feeds."""
    return "\n\f\n".join(_pdf_pages(Path(path), layout=True))


def _pdf(path: Path) -> Document:
    pages = _pdf_pages(path, layout=False)
    doc = Document([], sources=[path])
    _warn(
        doc,
        "PDF reading order, equations and line breaks may be inaccurate. Images are not read.",
    )
    blanks = sum(not page.strip() for page in pages)
    if blanks:
        _warn(doc, f"{blanks} PDF page(s) had no extractable text.")
    blocks = (
        block
        for number, page in enumerate(pages, 1)
        for block in _paragraphs(page, path, doc, page=number)
    )
    return _manuscript(path, doc, blocks)


# Transitional and strict Open XML names are equivalent for these elements.
_NAMESPACES = {
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main": "w",
    "http://purl.oclc.org/ooxml/wordprocessingml/main": "w",
    "http://schemas.openxmlformats.org/officeDocument/2006/math": "m",
    "http://purl.oclc.org/ooxml/officeDocument/math": "m",
    "http://schemas.openxmlformats.org/markup-compatibility/2006": "mc",
}


def _short_name(name: str) -> str:
    uri, _, local = name.partition("}")
    prefix = _NAMESPACES.get(uri[1:])
    return f"{prefix}.{local}" if prefix else name


class _WordTree(ET.TreeBuilder):
    """Reject document types, external entities and excessively deep markup."""

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0

    def doctype(self, name, pubid, system):
        raise InputError("Document type declarations are unsupported in DOCX XML.")

    def start(self, tag, attrs):
        self.depth += 1
        if self.depth > 128:
            raise InputError("The DOCX XML nesting is too deep.")
        return super().start(_short_name(tag), {_short_name(k): v for k, v in attrs.items()})

    def end(self, tag):
        self.depth -= 1
        return super().end(_short_name(tag))


def _part(archive: zipfile.ZipFile, name: str) -> ET.Element:
    if archive.getinfo(name).file_size > _MAX_XML:
        raise InputError("A DOCX XML part exceeds the 32 MiB size limit.")
    with archive.open(name) as part:
        data = part.read(_MAX_XML + 1)
    if len(data) > _MAX_XML:
        raise InputError("A DOCX XML part exceeds the 32 MiB size limit.")
    try:
        return ET.fromstring(data, parser=ET.XMLParser(target=_WordTree()))
    except ImportError as exc:
        raise InputError(
            "DOCX requires a Python installation with a working Expat XML parser."
        ) from exc


def _word_body(path: Path, doc: Document) -> ET.Element:
    try:
        with zipfile.ZipFile(path) as archive:
            names: set[str] = set()
            for entry in archive.infolist():
                name = entry.filename.casefold()
                if (
                    name in names
                    or name.startswith("/")
                    or "\\" in name
                    or ":" in name
                    or ".." in name.split("/")
                    or stat.S_ISLNK(entry.external_attr >> 16)
                ):
                    raise InputError("The DOCX contains an unsafe or duplicate archive entry.")
                names.add(name)
                if entry.flag_bits & 1 or entry.compress_type not in {
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                }:
                    raise InputError(
                        "Encrypted or unsupported DOCX archive entries cannot be read."
                    )
                if name.endswith("vbaproject.bin"):
                    raise InputError("Macro-enabled documents are unsupported.")
            if "[content_types].xml" in names:
                types = _part(archive, "[Content_Types].xml")
                if any("macroenabled" in e.get("ContentType", "").lower() for e in types):
                    raise InputError("Macro-enabled documents are unsupported.")
            if "word/document.xml" not in names:
                raise InputError("The archive does not contain a DOCX main document.")
            if any(
                re.match(r"word/(header|footer|footnotes|endnotes|comments)", n) for n in names
            ):
                _warn(
                    doc,
                    "Only the DOCX body was read. Headers, footers, notes and comments were omitted.",
                )
            root = _part(archive, "word/document.xml")
    except InputError:
        raise
    except (
        ET.ParseError,
        zipfile.BadZipFile,
        LookupError,
        RuntimeError,
        ValueError,
        EOFError,
        zlib.error,
    ) as exc:
        raise InputError(f"Invalid or unsupported DOCX file {path.name}.") from exc
    body = root.find("w.body")
    if root.tag != "w.document" or body is None:
        raise InputError(f"{path.name} does not contain a Word document body.")
    return body


def _children(node: ET.Element) -> Iterator[ET.Element]:
    if node.tag == "mc.AlternateContent":
        branch = node.find("mc.Fallback")
        if branch is None:
            branch = node.find("mc.Choice")
        if branch is not None:
            yield from branch
    else:
        yield from node


def _word_blocks(body: ET.Element, path: Path, doc: Document) -> Iterator[Block]:
    def omitted(node: ET.Element) -> bool:
        if node.tag in {"w.del", "w.moveFrom", "w.delText", "w.instrText", "w.delInstrText"}:
            return True
        if node.tag in {"w.drawing", "w.pict", "w.object", "w.altChunk", "w.txbxContent"}:
            _warn(
                doc,
                "DOCX drawings, embedded objects, text boxes and imported parts were omitted.",
            )
            return True
        if node.tag == "w.r":
            props = node.find("w.rPr")
            if props is not None and any(
                attr.tag in {"w.vanish", "w.webHidden"}
                and attr.get("w.val", "1") not in {"0", "false", "off"}
                for attr in props
            ):
                return True
        return False

    def inline(node: ET.Element) -> Iterator[str]:
        if omitted(node):
            return
        if node.tag == "w.t":
            yield node.text or ""
        elif node.tag in {"m.oMath", "m.oMathPara"}:
            _warn(doc, "Native Word equations were replaced with math placeholders.")
            yield _MATH
        elif node.tag in {"w.br", "w.cr"}:
            yield "\n"
        elif node.tag == "w.tab":
            yield "\t"
        elif node.tag == "w.noBreakHyphen":
            yield "\u2011"
        else:
            for child in _children(node):
                yield from inline(child)

    def walk(node: ET.Element, table: bool = False) -> Iterator[tuple[ET.Element, bool]]:
        if omitted(node):
            return
        if node.tag == "w.tr" and node.find("w.trPr/w.del") is not None:
            return
        if node.tag == "w.tc" and node.find("w.tcPr/w.cellDel") is not None:
            return
        if node.tag == "w.p":
            yield node, table
            return
        for child in _children(node):
            yield from walk(child, table or node.tag == "w.tbl")

    def paragraph(node: ET.Element, table: bool, number: int, text: str) -> Block:
        style = node.find("w.pPr/w.pStyle")
        label = style.get("w.val", "").lower() if style is not None else ""
        if label.startswith("bibliography"):
            kind = "bibliography"
        elif label.startswith("caption") or _CAPTION.match(text):
            kind = "caption"
        elif table:
            kind = "table"
        elif label.startswith(("heading", "title", "subtitle")):
            kind = "heading"
        else:
            kind = "body"
        return Block(text, path.name, number, kind, paragraph=number)

    # A deleted paragraph mark joins the text to the following paragraph.
    parts: list[str] = []
    for number, (node, table) in enumerate(walk(body), 1):
        if not parts:
            start, first, in_table = number, node, table
        parts.append("".join(inline(node)))
        if node.find("w.pPr/w.rPr/w.del") is not None:
            continue
        text = "".join(parts).strip()
        parts.clear()
        if text:
            yield paragraph(first, in_table, start, text)
    if parts and (text := "".join(parts).strip()):
        yield paragraph(first, in_table, start, text)


def extract(path: Path) -> Document:
    """Extract manuscript prose without loading optional libraries for other formats."""
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if not path.is_file():
            raise InputError(f"Cannot open {path.name} as a regular file.")
        if suffix == ".tex":
            from .latex import extract_tex

            return extract_tex(path)
        if suffix in {".txt", ".md"}:
            return _text(path)
        if suffix == ".pdf":
            return _pdf(path)
        if suffix == ".docx":
            doc = Document([], sources=[path])
            return _manuscript(path, doc, _word_blocks(_word_body(path, doc), path, doc))
    except OSError as exc:
        raise InputError(f"Cannot read {path.name}.") from exc
    raise InputError("Unsupported input. Use .txt, .md, .tex, .docx or .pdf.")
