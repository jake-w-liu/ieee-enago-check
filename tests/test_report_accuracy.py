"""Invented reports with distinct numbers for every score and count."""

from copy import deepcopy
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ieee_enago_check.model import CATEGORIES, InputError
from ieee_enago_check.reports import (
    comparison,
    make_binding,
    parse_report,
    read_report,
    verify_binding,
)

_LAYOUT = """Language check report
File: example draft.txt
Journal: Fictional Review
Checked on: 7 March 2040
Rating                        Correctness 82
                              Grammar & usage   16 errors
The scale runs from 0 to 100. Readability 93
                              Structure            4 errors
                              Conciseness
Briefer is better.                                76
                              Length              23 errors
Global score: 83              Formal tone 97
                              Register             1 error
                              Inclusive language 100
                              Word choice          0 errors
"""

_EXPECTED = {
    "mode": "saved_report",
    "document": "example draft.txt",
    "journal": "Fictional Review",
    "checked_on": "7 March 2040",
    "global_score": 83,
    "categories": {
        "correctness": {"score": 82, "errors": 16},
        "readability": {"score": 93, "errors": 4},
        "conciseness": {"score": 76, "errors": 23},
        "formal_tone": {"score": 97, "errors": 1},
        "inclusive_language": {"score": 100, "errors": 0},
    },
}


class Accuracy(TestCase):
    def test_wrapped_headings_and_compact_field_separators(self):
        text = (
            _LAYOUT.replace(": ", ":")
            .replace("Global score:", "Global\nscore:\n")
            .replace("Formal tone", "Formal\ntone")
            .replace("Inclusive language", "Inclusive\nlanguage:")
            .replace("16 errors", "16\nerrors")
        )
        self.assertEqual(parse_report(text), _EXPECTED)

    def test_explicit_page_and_scale_references_are_unambiguous(self):
        for scale in ("0–100", "(0 to 100)", "between 0 and 100"):
            text = _LAYOUT.replace("0 to 100", scale).replace("errors", "errors.")
            text += "Page 1 of 1\n"
            with self.subTest(scale=scale):
                self.assertEqual(parse_report(text), _EXPECTED)

    def test_binary_and_invalid_utf8_report_files(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "layout.txt"
            for tail in (b"\x00", b"\xfe", b"\x1b[2J"):
                with self.subTest(tail=tail), self.assertRaises(InputError):
                    path.write_bytes(_LAYOUT.encode() + tail)
                    read_report(path)

    def test_text_hash_covers_the_original_bytes(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "layout.TXT"
            data = _LAYOUT.replace("\n", "\r\n").encode("utf-8-sig")
            path.write_bytes(data)
            saved = read_report(path)
            self.assertEqual(saved, {**_EXPECTED, "report_sha256": sha256(data).hexdigest()})

    @skipUnless(find_spec("pypdf"), "optional PDF dependency")
    def test_pdf_pages_preserve_score_associations(self):
        if __package__:
            from .test_readers import _pdf
        else:
            from test_readers import _pdf

        rows = _LAYOUT.splitlines()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "layout.PDF"
            data = _pdf(rows[:8], rows[8:])
            path.write_bytes(data)
            saved = read_report(path)
            self.assertEqual(saved, {**_EXPECTED, "report_sha256": sha256(data).hexdigest()})

    def test_stray_numbers_do_not_go_unnoticed(self):
        for extra in ("64", "/ 100", "64%", "-3 errors", "4.9 errors", "Global score 88"):
            for after in ("7 March 2040", "16 errors", "0 errors"):
                with self.subTest(after=after, extra=extra), self.assertRaises(InputError):
                    parse_report(_LAYOUT.replace(after, after + "\n" + extra))

    def test_detached_signs_do_not_turn_invalid_values_positive(self):
        for bad in ("- 16", "+ 16", "− 16", "– 16", ". 16", "± 16"):
            with self.subTest(count=bad), self.assertRaises(InputError):
                parse_report(_LAYOUT.replace("16 errors", f"{bad} errors"))
        for bad in (". 82", "82\n%", "82\n/"):
            with self.subTest(score=bad), self.assertRaises(InputError):
                parse_report(_LAYOUT.replace("Correctness 82", "Correctness " + bad))

        for suffix in ("%", "/", "."):
            with self.subTest(suffix=suffix), self.assertRaises(InputError):
                parse_report(_LAYOUT.replace("83", "83\n" + suffix))

    def test_misplaced_or_repeated_metadata(self):
        for field in ("Global score: 77", "14 errors", "Formal tone 72"):
            with self.subTest(field=field), self.assertRaises(InputError):
                parse_report(_LAYOUT.replace("2040", "2040 " + field))
        for row in _LAYOUT.splitlines()[:4]:
            with self.subTest(row=row), self.assertRaises(InputError):
                parse_report(_LAYOUT + row)

    def test_blank_metadata_cannot_become_a_colon(self):
        for line in _LAYOUT.splitlines()[1:4]:
            with self.subTest(line=line), self.assertRaises(InputError):
                parse_report(_LAYOUT.replace(line, line.split(":")[0] + " : "))

    def test_report_changes_during_pdf_reading(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "scores.pdf"
            path.write_bytes(b"first")

            def replace_file(source):
                source.write_bytes(b"second")
                return _LAYOUT

            with (
                patch("ieee_enago_check.reports.pdf_text", side_effect=replace_file),
                self.assertRaisesRegex(InputError, "changed"),
            ):
                read_report(path)

    def test_pairing_requires_a_report_digest(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / _EXPECTED["document"]
            source.write_text("The wheel turns.", encoding="utf-8")
            unbound = parse_report(_LAYOUT)
            with self.assertRaises(InputError):
                make_binding(source, unbound)

    def test_unreadable_pairing_records_are_input_errors(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / _EXPECTED["document"]
            source.write_text("The wheel turns.", encoding="utf-8")
            report = Path(folder) / "saved.txt"
            report.write_text(_LAYOUT, encoding="utf-8")
            record = Path(folder) / "pair.json"
            for bad in ("[" * 5000 + "]" * 5000, "8" * 5000, "{"):
                record.write_text(bad, encoding="utf-8")
                with self.subTest(prefix=bad[:3]), self.assertRaises(InputError):
                    verify_binding(source, report, record)

    def test_each_value_contributes_independently_to_agreement(self):
        local = {
            "document": _EXPECTED["document"],
            "local_score": _EXPECTED["global_score"],
            "categories": deepcopy(_EXPECTED["categories"]),
        }
        self.assertTrue(comparison(local, _EXPECTED)["global_and_category_values_match"])
        for category in (*CATEGORIES, None):
            for key in ("score", "errors") if category else ("local_score",):
                with self.subTest(category=category, key=key):
                    changed = deepcopy(local)
                    field = changed["categories"][category] if category else changed
                    delta = 1 if key == "errors" else -1
                    field[key] += delta
                    diff = comparison(changed, _EXPECTED)
                    self.assertFalse(diff["global_and_category_values_match"])
                    label = f"{category}.{key}" if category else "global_score"
                    values = diff["local_minus_report"]
                    self.assertEqual(len(values), 11)
                    self.assertEqual({k: v for k, v in values.items() if v}, {label: delta})
