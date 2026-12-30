"""Paired grammatical and ungrammatical examples for technical prose."""

import unittest

from ieee_enago_check.engine import analyze
from ieee_enago_check.grammar import OfflineGrammar
from ieee_enago_check.readers import from_text


def check(text):
    return analyze(from_text(text), None, OfflineGrammar("builtin", set()))


class Agreement(unittest.TestCase):
    def assert_clean(self, text):
        result = check(text)
        self.assertEqual(result["findings"], [], text)
        self.assertEqual(result["local_score"], 100)

    def assert_correction(self, text, rule, before, after):
        result = check(text)
        self.assertEqual(result["language_issues"], 1, text)
        (hit,) = result["findings"]
        self.assertEqual((hit["rule"], hit["match"]), (rule, before))
        start, end = hit["start"], hit["end"]
        self.assertEqual(text[start:end], before)
        self.assertEqual(hit["line"], 1 + text[:start].count("\n"))
        self.assert_clean(text[:start] + after + text[end:])

    def test_gerund_with_introductory_and_trailing_clauses(self):
        for text in (
            "Combining the readings gives, for each site, a single value.",
            "In practice, comparing the samples reveals a discrepancy.",
            "Thus, averaging the readings\ngives a stable estimate.",
            "Carefully checking the sensors is essential, especially in winter.",
            "Removing the filters is cheap, but replacing the devices is expensive.",
            "We find that plotting the measurements shows the trend.",
            "Averaging the test results yields a mean, a maximum, and a minimum.",
            "Testing these methods is easy, even on a laptop.",
            "Knowing these results is reassuring, but more work remains.",
            "The benefit of checking the readings is clear.",
            "Our reason for testing the devices is simple.",
            "The problem with replacing the filters is cost.",
            "When estimating these values gives a smaller error, we stop.",
        ):
            with self.subTest(text=text):
                self.assert_clean(text)

    def test_pronoun_and_plural_count_agreement(self):
        for text, before, after in (
            ("We analyzes the spectrum.", "analyzes", "analyze"),
            ("They also\nreports the bias.", "reports", "report"),
            ("We find the offset. It depend on pressure.", "depend", "depends"),
            ("It consistently underestimate the error.", "underestimate", "underestimates"),
            ("We stop when it converge.", "converge", "converges"),
        ):
            with self.subTest(text=text):
                self.assert_correction(text, "pronoun-agreement", before, after)
        for text, before, after in (
            ("There is two detectors.", "is", "are"),
            ("There was several local estimates.", "was", "were"),
            ("At noon, there is 12 measurements.", "is", "are"),
        ):
            with self.subTest(text=text):
                self.assert_correction(text, "existential-agreement", before, after)
        for text in (
            "IT services were restored.",
            "We let it vary and watch it settle.",
            "We recommend that it operate at night.",
            "If it were larger, the test would fail.",
            "There is one measurement.",
            "There is 12 mm of clearance.",
            "There is a pair of samples.",
            "The estimate change was small.",
            "There are 20 measurements.",
        ):
            with self.subTest(text=text):
                self.assert_clean(text)

    def test_clause_spacing_preserves_numbers_and_links(self):
        self.assert_correction(
            "The lamp failed,but the sensor stayed on.", "missing-space-after-comma", ",", ", "
        )
        for text in (
            "We tested 4,800 independent samples.",
            "We recorded a,b,c in one row.",
            "See https://example.invalid/a,but when offline use the table.",
        ):
            self.assert_clean(text)

    def test_distinguish_gerunds_from_subjects_of_embedded_clauses(self):
        for text in (
            "Assuming the estimates is exact would be a mistake.",
            "Thinking the estimates is 1.5, we stopped.",
            "We checked whether these estimates is reliable.",
            "This morning the filters is dry.",
            "In spring the filters is dry.",
            "We suggest that the measurements is incomplete.",
            "The corresponding readings is high.",
            "Averaging the readings is easy, but the estimates\nis biased.",
            "Averaging the observations gives a mean. The observations is biased.",
        ):
            with self.subTest(text=text):
                self.assert_correction(text, "plural-agreement", "is", "are")

    def test_transitive_gerund_takes_singular_predicate(self):
        for text, before, after in (
            ("Combining the values\ngive a total.", "give", "gives"),
            ("Averaging the results of the tests reduce noise.", "reduce", "reduces"),
            ("Comparing the measured values reveal a bias.", "reveal", "reveals"),
        ):
            with self.subTest(text=text):
                self.assert_correction(text, "singular-agreement", before, after)
        for text in (
            "Assuming these estimates give a mean, we proceed.",
            "Knowing the devices are stable is helpful.",
            "We checked whether the readings give a mean.",
            "Averaging and comparing the measurements reveal different effects.",
            "Before filtering, the results are noisy.",
        ):
            with self.subTest(text=text):
                self.assert_clean(text)

    def test_agree_with_head_across_prepositional_phrase_or_adverb(self):
        for text, rule, before, after in (
            ("The number of samples\nare fixed.", "singular", "are", "is"),
            ("The sum of measured values differ.", "singular", "differ", "differs"),
            (
                "The effects of the samples are clear. The results of the study clearly shows a bias.",
                "plural",
                "shows",
                "show",
            ),
            (
                "The measured values consistently exceeds the limit.",
                "plural",
                "exceeds",
                "exceed",
            ),
            ("The proposed method also require cooling.", "singular", "require", "requires"),
            (
                "Experimental results confirm the trend. These measurements confirms it.",
                "plural",
                "confirms",
                "confirm",
            ),
            ("Most of these devices is new.", "plural", "is", "are"),
            ("Both of our devices has failed.", "plural", "has", "have"),
        ):
            with self.subTest(text=text):
                self.assert_correction(text, rule + "-agreement", before, after)

    def test_singular_partitives(self):
        for text, before, after in (
            ("Each of these sensors are warm.", "are", "is"),
            ("One of the proposed methods have failed.", "have", "has"),
            ("Each of our test results\nshow a trend.", "show", "shows"),
            ("Each of the samples clearly exhibit decay.", "exhibit", "exhibits"),
            ("Each of the readings clearly yield a bias.", "yield", "yields"),
            ("One of the results of the tests are missing.", "are", "is"),
        ):
            with self.subTest(text=text):
                self.assert_correction(text, "agreement-each", before, after)

    def test_preserve_compounds_dependents_and_bare_infinitives(self):
        for text in (
            "The number of samples is fixed.",
            "A number of samples are missing.",
            "A range of values are possible.",
            "The cost of both of these methods is low.",
            "The value of each of the samples is known.",
            "The color of most of these samples is red.",
            "Which one of the methods have you used?",
            "Some of the measured values are small.",
            "The measurements each show a peak.",
            "Both the sensor and the receiver are dry.",
            "We let the model vary.",
            "We let each of the devices have a turn.",
            "The controller helps each of these methods perform well.",
            "We propose that the filter remain on.",
            "It is essential that the model converge quickly.",
            "What distinguishes these methods is speed.",
            "The controller helps the device converge.",
            "We observed the device fail.",
            "The model makes the signal appear stronger.",
            "We recommend that the device always remain on.",
            "The estimated rate increase is small.",
            "The study of samples reveals a trend.",
        ):
            with self.subTest(text=text):
                self.assert_clean(text)

    def test_modal_and_demonstrative_with_modifiers(self):
        for text, rule, before, after in (
            (
                "The filter can also removes noise.",
                "modal-verb",
                "can also removes",
                "can also remove",
            ),
            ("The filter must not fails.", "modal-verb", "must not fails", "must not fail"),
            ("The results cannot differs.", "modal-verb", "cannot differs", "cannot differ"),
            ("This cannot fails.", "modal-verb", "cannot fails", "cannot fail"),
            (
                "This should not changes.",
                "modal-verb",
                "should not changes",
                "should not change",
            ),
            ("The estimates may also are biased.", "modal-verb", "may also are", "may also be"),
            (
                "These measured value is low.",
                "demonstrative-number",
                "These measured value is",
                "This measured value is",
            ),
            (
                "This proposed methods are fast.",
                "demonstrative-number",
                "This proposed methods are",
                "These proposed methods are",
            ),
        ):
            with self.subTest(text=text):
                self.assert_correction(text, rule, before, after)
        for text in (
            "These observed rate increases are small.",
            "These recorded test results show a bias.",
            "This proposed method is fast.",
            "This can also be used.",
            "The can is empty.",
            "This can contains paint.",
            "May has thirty-one days.",
        ):
            with self.subTest(text=text):
                self.assert_clean(text)
