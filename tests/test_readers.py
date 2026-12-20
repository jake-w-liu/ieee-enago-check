"""The byte streams and prose below are generated entirely for these tests."""

from __future__ import annotations

import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from ieee_enago_check.model import Block, Document, InputError
from ieee_enago_check.readers import extract, pdf_text

_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_COMPAT = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _word(body: str, *, strict: bool = False) -> str:
    word = "http://purl.oclc.org/ooxml/wordprocessingml/main" if strict else _WORD
    math = "http://purl.oclc.org/ooxml/officeDocument/math" if strict else _MATH
    return (
        f'<w:document xmlns:w="{word}" xmlns:m="{math}" xmlns:mc="{_COMPAT}">'
        f"<w:body>{body}</w:body></w:document>"
    )


def _pdf(*pages: list[str]) -> bytes:
    """Small self-contained PDF with a built-in font, one text stream per page."""
    refs = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{refs}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for lines in pages:
        commands = " T* ".join(f"({text}) Tj" for text in lines)
        stream = f"BT /F1 12 Tf 48 750 Td 16 TL {commands} ET\n".encode()
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> "
            + f"/Contents {len(objects) + 2} 0 R >>".encode()
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream"
        )
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    size = len(objects) + 1
    data.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(data)


class ReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def archive(self, parts, *, compression=ZIP_DEFLATED):
        path = self.root / "sample.docx"
        with ZipFile(path, "w", compression=compression) as out:
            for key, value in parts.items():
                out.writestr(key, value)
        return path

    def test_plain_utf8_bom_lines_and_bibliography(self):
        path = self.root / "sample.TXT"
        path.write_bytes(
            "\ufeffOrange cones\r\nmark the route.\r\n\r\nA blue flag.\r\nReferences\r\nEntry".encode()
        )
        doc = extract(path)
        self.assertEqual(doc.sources, [path])
        self.assertEqual(
            doc.blocks,
            [
                Block("Orange cones\nmark the route.", path.name, 1),
                Block("A blue flag.", path.name, 4),
            ],
        )
        self.assertTrue(doc.warnings)

    def test_markdown_body_and_fenced_code(self):
        path = self.root / "sample.md"
        path.write_text(
            "# A toy model\n\nA **green** [tile](https://example.invalid) costs $x$.\n"
            "~~~python\nReferences\n~~~\n- First step\n- Second step\n"
            "| Colour | Count |\n|:---|---:|\n| Blue | 3 |\n## VII. REFERENCES\nEntry\n",
            encoding="utf-8",
        )
        with patch("socket.create_connection", side_effect=AssertionError):
            doc = extract(path)
        self.assertEqual(
            [(b.text, b.line, b.kind) for b in doc.blocks],
            [
                ("A toy model", 1, "heading"),
                ("A green tile costs ⟨math⟩.", 3, "body"),
                ("First step", 7, "body"),
                ("Second step", 8, "body"),
                ("Colour | Count", 9, "table"),
                ("Blue | 3", 11, "table"),
            ],
        )
        self.assertTrue(any("code" in w for w in doc.warnings))

    def test_setext_and_nonheading_references(self):
        path = self.root / "note.md"
        path.write_text(
            "Notes\n=====\nReferences help readers.\n\nWorks cited\n---\nEntry",
            encoding="utf-8",
        )
        self.assertEqual(
            [b.text for b in extract(path).blocks], ["Notes", "References help readers."]
        )

    def test_referencing_a_figure_does_not_start_a_caption(self):
        path = self.root / "note.txt"
        path.write_text(
            "Fig. 1. A small square.\nFig. 1 shows a tile.\nAnother line.", encoding="utf-8"
        )
        blocks = extract(path).blocks
        self.assertEqual([(b.line, b.kind) for b in blocks], [(1, "caption"), (2, "body")])

    def test_tex_is_delegated(self):
        path = self.root / "topic.TeX"
        path.touch()
        expected = Document([Block("Sample", path.name)])
        with patch("ieee_enago_check.latex.extract_tex", return_value=expected) as reader:
            self.assertIs(extract(path), expected)
            reader.assert_called_once_with(path)

    def test_invalid_files_are_input_errors(self):
        for key, data in (
            ("raw.txt", b"\xfe"),
            ("empty.txt", b"  "),
            ("raw.md", b"\x00"),
            ("wrong.docx", b"Not an archive"),
            ("unknown.bin", b"unknown"),
        ):
            path = self.root / key
            path.write_bytes(data)
            with self.subTest(name=key), self.assertRaises(InputError):
                extract(path)
        with self.assertRaises(InputError):
            extract(self.root / "absent.txt")
        with self.assertRaises(InputError):
            extract(self.root)

    def test_docx_visible_revisions_math_caption_and_table(self):
        body = """
        <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Overview</w:t></w:r></w:p>
        <w:p/>
        <w:p><w:r><w:t xml:space="preserve">Pick </w:t></w:r>
            <w:del><w:r><w:delText>pink</w:delText><w:t>pink</w:t></w:r></w:del>
            <w:moveFrom><w:r><w:t>grey</w:t></w:r></w:moveFrom>
            <w:ins><w:r><w:t>blue</w:t></w:r></w:ins>
            <w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r>
            <w:moveTo><w:r><w:t> tiles</w:t></w:r></w:moveTo>
            <w:r><w:tab/><w:t>for </w:t></w:r>
            <m:oMathPara><m:oMath><m:r><m:t>x</m:t></m:r></m:oMath></m:oMathPara>
            <w:r><w:t>.</w:t><w:br/><w:t>Done.</w:t></w:r></w:p>
        <w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr><w:r><w:t>Blue tiles</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>References</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>Three</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:trPr><w:del/></w:trPr><w:tc><w:p><w:r><w:t>Gone</w:t></w:r></w:p></w:tc></w:tr>
        </w:tbl>
        <w:p><w:r><w:t>Bibliography</w:t></w:r></w:p><w:p><w:r><w:t>Entry</w:t></w:r></w:p>
        """
        for strict in (True, False):
            with self.subTest(strict=strict):
                path = self.archive(
                    {
                        "word/document.xml": _word(body, strict=strict),
                        "word/header1.xml": _word(""),
                    }
                )
                doc = extract(path)
                self.assertEqual(
                    [b.text for b in doc.blocks],
                    [
                        "Overview",
                        "Pick blue tiles\tfor ⟨math⟩.\nDone.",
                        "Blue tiles",
                        "References",
                        "Three",
                    ],
                )
                self.assertEqual(
                    [b.kind for b in doc.blocks],
                    ["heading", "body", "caption", "table", "table"],
                )
                self.assertEqual([b.paragraph for b in doc.blocks], [1, 3, 4, 5, 6])
                self.assertTrue(
                    all(b.line == b.paragraph and b.page is None for b in doc.blocks)
                )
                self.assertTrue(all(b.source == path.name for b in doc.blocks))
                self.assertTrue(any("equation" in w for w in doc.warnings))
                self.assertTrue(any("Headers" in w for w in doc.warnings))

    def test_docx_deleted_paragraph_mark(self):
        body = """
        <w:p><w:pPr><w:rPr><w:del/></w:rPr></w:pPr><w:r><w:t>A blue </w:t></w:r></w:p>
        <w:p><w:r><w:t>tile.</w:t></w:r></w:p><w:p><w:r><w:t>Done.</w:t></w:r></w:p>
        """
        path = self.archive({"word/document.xml": _word(body)})
        self.assertEqual(
            [(b.paragraph, b.text) for b in extract(path).blocks],
            [(1, "A blue tile."), (3, "Done.")],
        )

    def test_docx_reads_no_linked_files_or_field_instructions(self):
        body = """
        <w:p><w:r><w:instrText>Field instructions</w:instrText></w:r>
          <w:hyperlink><w:r><w:t>Label </w:t></w:r></w:hyperlink>
          <mc:AlternateContent>
            <mc:Choice><w:r><w:t>duplicate</w:t></w:r></mc:Choice>
            <mc:Fallback><w:r><w:t>visible</w:t></w:r></mc:Fallback>
          </mc:AlternateContent></w:p>
        <w:altChunk/><w:p><w:r><w:drawing><w:t>graphic</w:t></w:drawing></w:r></w:p>
        <w:p><w:pPr><w:pStyle w:val="Bibliography"/></w:pPr><w:r><w:t>Entry</w:t></w:r></w:p>
        """
        path = self.archive(
            {
                "word/document.xml": _word(body),
                "word/_rels/document.xml.rels": '<Relationships><Relationship TargetMode="External" Target="https://example.invalid"/></Relationships>',
            },
            compression=ZIP_STORED,
        )
        with (
            patch("socket.create_connection", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            doc = extract(path)
        self.assertEqual([b.text for b in doc.blocks], ["Label visible"])
        self.assertTrue(any("omitted" in w for w in doc.warnings))

    def test_docx_rejects_unsafe_or_unsupported_archives(self):
        xml = _word("<w:p><w:r><w:t>One</w:t></w:r></w:p>")
        for parts in (
            {"other.xml": xml},
            {"word/document.xml": "<unclosed>"},
            {"word/document.xml": "<body/>"},
            {"word/document.xml": xml, "../odd.xml": "x"},
            {"word/document.xml": xml, "Word/document.xml": "duplicate"},
            {"word/document.xml": xml, "word/vbaProject.bin": "x"},
            {
                "word/document.xml": xml,
                "[Content_Types].xml": '<Types><Override ContentType="macroEnabled"/></Types>',
            },
            {"word/document.xml": ("<!DOCTYPE document>" + xml).encode("utf-16")},
            {"word/document.xml": _word("<w:p>" * 129 + "</w:p>" * 129)},
        ):
            with self.subTest(parts=list(parts)), self.assertRaises(InputError):
                extract(self.archive(parts))
        with (
            patch("ieee_enago_check.readers._MAX_XML", 12),
            self.assertRaisesRegex(InputError, "limit"),
        ):
            extract(self.archive({"word/document.xml": xml}))

    def test_pdf_dependency_is_optional(self):
        path = self.root / "tile.pdf"
        path.write_bytes(_pdf(["Sample"]))
        with patch.dict(sys.modules, {"pypdf": None}):
            for reader in (extract, pdf_text):
                with self.assertRaisesRegex(InputError, "pypdf>=5"):
                    reader(path)

    def test_pdf_modes_and_encryption(self):
        path = self.root / "toy.pdf"
        path.write_bytes(_pdf(["Sample"]))
        library = Mock()
        library.__version__ = "4.1.0"
        reader = library.PdfReader.return_value
        page = Mock()
        page.extract_text.return_value = "A small tile.\nReferences\nEntry"
        reader.pages = [page]
        with patch.dict(sys.modules, {"pypdf": library}):
            with self.assertRaisesRegex(InputError, "pypdf>=5"):
                extract(path)
            library.__version__ = "5.0.0"
            reader.is_encrypted = True
            with self.assertRaisesRegex(InputError, "encrypted"):
                pdf_text(path)
            page.extract_text.assert_not_called()
            reader.is_encrypted = False
            self.assertIn("Entry", pdf_text(path))
            page.extract_text.assert_called_once_with(extraction_mode="layout")
            self.assertEqual([b.text for b in extract(path).blocks], ["A small tile."])
            page.extract_text.assert_called_with(extraction_mode="plain")

    @unittest.skipUnless(find_spec("pypdf"), "optional PDF dependency")
    def test_pdf_raw_pages_retain_references_and_manuscripts_exclude_them(self):
        path = self.root / "toy.PDF"
        path.write_bytes(
            _pdf(
                ["Fig. 1. Red tiles.", "Blue tiles."],
                [],
                ["Green tiles.", "References", "Final entry."],
            )
        )
        raw = pdf_text(path)
        self.assertEqual(raw.count("\f"), 2)
        self.assertIn("Final entry.", raw)
        doc = extract(path)
        self.assertEqual([b.page for b in doc.blocks], [1, 1, 3])
        self.assertEqual([b.kind for b in doc.blocks], ["caption", "body", "body"])
        self.assertTrue(all(b.source == path.name for b in doc.blocks))
        self.assertEqual([b.line for b in doc.blocks], [1, 2, 1])
        self.assertEqual(doc.blocks[-1].text, "Green tiles.")
        self.assertTrue(any("no extractable" in message for message in doc.warnings))
        path.write_bytes(_pdf([]))
        with self.assertRaisesRegex(InputError, "OCR"):
            pdf_text(path)


if __name__ == "__main__":
    unittest.main()
