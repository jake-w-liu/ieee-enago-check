"""Protect file identity and numeric values in synthetic report text."""

import unittest

from ieee_enago_check.model import CATEGORIES, InputError
from ieee_enago_check.reports import parse_report


def report(overall="92", count="13"):
    rows = [
        "Language check report",
        "File: sample.txt",
        "Journal: Example",
        "Checked on: 1 May 2030",
        f"Global score: {overall}",
    ]
    for name in CATEGORIES:
        rows.extend([name.replace("_", " ").title(), "86", f"{count} errors"])
    return "\n".join(rows)


class ReportEdges(unittest.TestCase):
    def test_filename_spaces_belong_to_the_name(self):
        name = "two  spaces.txt"
        saved = parse_report(report().replace("sample.txt", name))
        self.assertEqual(saved["document"], name)

    def test_split_scores_and_integer_counts(self):
        saved = parse_report(report())
        self.assertEqual(saved["global_score"], 92)
        for name in CATEGORIES:
            self.assertEqual(saved["categories"][name], {"score": 86, "errors": 13})

    def test_do_not_truncate_numbers(self):
        for text in (report("92.5"), report(count="-3"), report(count="2.5")):
            with self.subTest(text=text), self.assertRaises(InputError):
                parse_report(text)

    def test_grouped_count_keeps_leading_digits(self):
        saved = parse_report(report(count="1,234"))
        self.assertEqual(saved["categories"]["correctness"]["errors"], 1234)

    def test_extra_score_rows_before_or_after_the_table(self):
        for extra in (
            "Global score: 31",
            "Global score: 31 / 100",
            "8 errors",
            "Correctness 90",
        ):
            for text in (
                extra + "\n" + report(),
                report().replace("Global score:", extra + "\nGlobal score:"),
                report() + "\n" + extra,
            ):
                with self.subTest(extra=extra, text=text), self.assertRaises(InputError):
                    parse_report(text)

    def test_metadata_can_contain_terms_in_the_scoring_vocabulary(self):
        saved = parse_report(
            report()
            .replace("sample.txt", "Correctness 21.txt")
            .replace("Example", "Readability Quarterly")
        )
        self.assertEqual(saved["document"], "Correctness 21.txt")
        self.assertEqual(saved["journal"], "Readability Quarterly")

    def test_ambiguous_score_or_scale(self):
        for tail in (
            "62 / 100",
            "62 of 100",
            "62 100",
            "62% 100",
            "62.5\nScale 0 to 100",
            "Scale 0 to 100",
            "Out of 100",
            "100\n62",
            "62\n/ 100",
        ):
            with self.subTest(tail=tail), self.assertRaises(InputError):
                parse_report(report().replace("Correctness\n86", f"Correctness {tail}"))
        for total in ("62 / 100", "62 of 100", "62 100"):
            with self.subTest(total=total), self.assertRaises(InputError):
                parse_report(report(total))
