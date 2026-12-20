"""Independent examples, near misses and span checks for scholarly prose."""

import unittest

from ieee_enago_check.model import Block
from ieee_enago_check.rules import builtin
from ieee_enago_check.technical import technical


def check(text, kind="body"):
    return list(technical(Block(text, "example", kind=kind)))


class TechnicalTest(unittest.TestCase):
    def test_numbered_subject_agreement(self):
        for text, bad, replacement in [
            ("Equation (14) define the index.", "define", "defines"),
            ("Figs. 4 and 5 shows the two orchards.", "shows", "show"),
            ("Tables III–VI contains the readings.", "contains", "contain"),
            ("Fig. 3(b) are missing.", "are", "is"),
            ("Eqs. (7) and (9) has no solution.", "has", "have"),
        ]:
            with self.subTest(text=text):
                source = "A café opened.\n  " + text
                (item,) = check(source)
                self.assertEqual(item.rule, "reference-agreement")
                self.assertEqual(item.severity, "warning")
                self.assertEqual(source[item.start : item.end], bad)
                self.assertEqual(item.suggestion, replacement)
                self.assertEqual(
                    check(source[: item.start] + replacement + source[item.end :]), []
                )

    def test_agreement_only_when_references_are_the_subject(self):
        for text in [
            "The difference between Tables 1 and 3 is small.",
            "Comparing Figs. 1 and 2 shows no damage.",
            "In Eq. (4) we treat rainfall as constant.",
            "Figure 7 and Table 8 describe different groups.",
            "Fig. 2 has three panels.",
            "The estimates in Eq. (1) are biased.",
        ]:
            self.assertEqual(check(text), [], text)

    def test_symbolic_range_and_counterexamples(self):
        text = "The density varied between ⟨math⟩ to ⟨math⟩."
        (item,) = check(text)
        self.assertEqual(item.rule, "symbolic-range")
        self.assertEqual(text[item.start : item.end], "between ⟨math⟩ to ⟨math⟩")
        for valid in [
            "The ages ranged between ⟨math⟩ and ⟨math⟩.",
            "The ages ranged from ⟨math⟩ to ⟨math⟩.",
            "We mapped the interval from ⟨math⟩ to ⟨math⟩.",
        ]:
            self.assertEqual(check(valid), [])

    def test_rate_change_and_rounding(self):
        for text in [
            "Enrollment rose from 20% to 25%, an increase of 5%.",
            "Loss fell from 75.2% to 55.1%, a decrease of 20.1%.",
        ]:
            (item,) = check(text)
            self.assertEqual((item.rule, item.severity), ("percentage-points", "info"))
        for valid in [
            "Enrollment rose from 20% to 25%, an increase of 25%.",
            "Enrollment rose from 20% to 25%, an increase of 5 percentage points.",
            "The rate went from 99% to 100%, an increase of 1%.",
            "The rate went from 0% to 5%, an increase of 5%.",
        ]:
            self.assertEqual(check(valid), [])

    def test_contrast_is_only_a_hint(self):
        source = "The first bulb failed whereas the second bulb survived."
        (item,) = check(source)
        self.assertEqual(source[item.start : item.end], "whereas")
        self.assertEqual(item.severity, "info")
        self.assertEqual(check(source.replace(" whereas", ", whereas")), [])
        self.assertEqual(check("Whereas the first bulb failed, the second survived."), [])

    def test_equation_loss_is_only_a_hint(self):
        for text in [
            "At ⟨math⟩ we stop sampling.",
            "Therefore, ⟨math⟩ bounds ⟨math⟩ from above.",
            "The adjusted mean is [3]\n⟨math⟩.",
            "The mean is [5, Eq. (7)] \n\t⟨math⟩\t(8)",
            "The estimate follows from\n⟨math⟩\n Hence ⟨math⟩ exceeds ⟨math⟩.",
        ]:
            (item,) = check(text)
            self.assertEqual((item.rule, item.severity), ("equation-context", "info"))
            self.assertIn("⟨math⟩", text[item.start : item.end])

    def test_no_duplicates_of_existing_rules(self):
        for text in [
            "We use ⟨math⟩ instead of the median.",
            "Here ⟨math⟩ denotes the number of samples.",
            "Here ⟨math⟩ is [4]\n⟨math⟩.",
            "The count ranges between 2 to 10.",
            "The results is significant.",
        ]:
            self.assertTrue(list(builtin(Block(text, "example"))), text)
            self.assertEqual(check(text), [], text)

    def test_preserve_normal_math_and_skip_nonprose(self):
        for text in [
            "The diameter is ⟨math⟩.",
            "At a pressure of ⟨math⟩ we recorded five readings.",
            "Let ⟨math⟩ denote the annual yield.",
            "The area is\n⟨math⟩,\nwhere ⟨math⟩ is the width.",
        ]:
            self.assertEqual(check(text), [], text)
        for kind in ["title", "heading", "table", "keywords", "bibliography"]:
            self.assertEqual(check("Equation (3) show the result.", kind), [])


if __name__ == "__main__":
    unittest.main()
