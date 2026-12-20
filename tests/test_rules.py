"""Synthetic checks for language, technical style and the local scoring scale."""

import unittest
from collections import Counter
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from ieee_enago_check.engine import analyze, score
from ieee_enago_check.grammar import OfflineGrammar
from ieee_enago_check.model import CATEGORIES, STYLE, InputError
from ieee_enago_check.readers import from_text
from ieee_enago_check.rules import masked, sentences, word_count


def check(text, *, markdown=False, grammar=None):
    doc = from_text(text, Path("example.md") if markdown else None)
    return analyze(doc, None, grammar or OfflineGrammar("builtin", set()))


class LocalScores(unittest.TestCase):
    def test_comparisons_can_have_ranges_at_both_ends(self):
        for text in (
            "The rate fell from 18.3–19.2% to 12.2–12.5%.",
            "The loss rose from 1–2 dB to 4 dB.",
            "The gap between 3–4 mm and 7–8 mm was clear.",
            "The range shifted from 3–4 to 6–7.",
        ):
            with self.subTest(text=text):
                self.assertFalse(
                    any(f["rule"] == "range-preposition" for f in check(text)["findings"])
                )
        for text in ("The range ran from 3–5.", "We sampled between 3–5 to locate it."):
            self.assertIn("range-preposition", [f["rule"] for f in check(text)["findings"]])

    def test_round_up_category_penalty_and_floor_at_zero(self):
        with self.assertRaises(InputError):
            score(Counter(), 0)
        for words, expected in [(5, 0), (999, 98), (1000, 99), (1001, 99)]:
            with self.subTest(words=words):
                values, _ = score(Counter(correctness=1), words)
                self.assertEqual(values["correctness"], {"score": expected, "errors": 1})

    def test_weighted_average_and_clean_ceiling(self):
        counts = Counter(correctness=4, readability=2, conciseness=1)
        values, total = score(counts, 250)
        self.assertEqual([values[c]["score"] for c in CATEGORIES], [84, 92, 96, 100, 100])
        self.assertEqual(total, 89)  # Half of 84 plus one quarter each of 92 and 96.
        for name in CATEGORIES:
            with self.subTest(category=name):
                self.assertEqual(score(Counter({name: 1}), 5000)[1], 99)
        self.assertEqual(score(Counter({STYLE: 3}), 5000)[1], 100)
        self.assertEqual(score(Counter(formal_tone=5, inclusive_language=3), 10)[1], 99)

    def test_each_rule_contributes_to_its_category_once(self):
        for text, rule, category in [
            ("The the kettle boiled.", "repeated-word", "correctness"),
            (
                "The temperature varied between −1.5 to +2.5 degrees.",
                "between-and",
                "correctness",
            ),
            ("The interval runs from 3–7 days.", "range-preposition", "correctness"),
            ("We waited in order to listen.", "wordy-phrase", "conciseness"),
            ("The second trip was more faster.", "redundant-comparative", "conciseness"),
            ("We’ve counted the leaves.", "contraction", "formal_tone"),
            ("The pot held a lot of seeds.", "colloquial", "formal_tone"),
            ("The tray fell!", "exclamation", "formal_tone"),
            ("The chairman voted.", "bias-role", "inclusive_language"),
            ("We updated the blacklist.", "bias-technology", "inclusive_language"),
            ("The disabled were excluded.", "bias-person", "inclusive_language"),
            (" ".join(["seed"] * 46) + ".", "long-sentence", "readability"),
        ]:
            with self.subTest(rule=rule):
                result = check(text)
                (hit,) = result["findings"]
                self.assertEqual((hit["rule"], hit["category"]), (rule, category))
                self.assertEqual(result["language_issues"], 1)
                self.assertEqual(result["categories"][category]["errors"], 1)
                self.assertLess(result["local_score"], 100)

    def test_sentence_limits_and_abbreviations(self):
        for n, commas, flagged in [(45, 0, 0), (46, 0, 1), (35, 5, 0), (36, 4, 0), (36, 5, 1)]:
            clause = "red, " * commas + "blue " * (n - commas - 1) + "green."
            self.assertEqual(check(clause)["language_issues"], flagged, (n, commas))
        text = "Dr. Lee used 2.5 kg. Fig. 3 shows the scale."
        self.assertEqual(
            [text[a:b].strip() for a, b in sentences(text)],
            ["Dr. Lee used 2.5 kg.", "Fig. 3 shows the scale."],
        )


class GrammarControls(unittest.TestCase):
    def test_agreement_errors_and_corrections(self):
        for text, old, new, rule in [
            ("The sensors is wet.", "is", "are", "plural-agreement"),
            ("Our analysis show wear.", "show", "shows", "singular-agreement"),
            ("These device shows wear.", "These", "This", "demonstrative-number"),
            ("Each of our experiments have failed.", "have", "has", "agreement-each"),
            ("They was ready.", "was", "were", "pronoun-agreement"),
            ("The tray may has cracks.", "has", "have", "modal-verb"),
        ]:
            with self.subTest(text=text):
                (hit,) = check(text)["findings"]
                self.assertEqual((hit["rule"], hit["category"]), (rule, "correctness"))
                self.assertEqual(check(text.replace(old, new))["findings"], [])

    def test_agreement_and_technical_terms_in_context(self):
        for text in [
            "The quality of the results is high.",
            "The values of the model are stable.",
            "The meter and the sensor are calibrated.",
            "Staff who use the device are certified.",
            "We require that the device provide a warning.",
            "May has thirty-one days.",
            "The disabled port is safe.",
            "The ship carried three tons of steel.",
        ]:
            with self.subTest(text=text):
                self.assertEqual([f["rule"] for f in check(text)["findings"]], [])

    def test_articles_and_ambiguous_pronunciations(self):
        for phrase, replacement in [
            ("A hour", "An"),
            ("an one-way valve", "a"),
            ("a MRI scan", "an"),
            ("An USB cable", "A"),
            ("an useful tool", "a"),
            ("a FFT routine", "an"),
        ]:
            with self.subTest(phrase=phrase):
                (hit,) = check(phrase)["findings"]
                self.assertEqual(hit["rule"], "indefinite-article")
                self.assertEqual(hit["suggestion"], replacement)
                corrected = phrase[: hit["start"]] + replacement + phrase[hit["end"] :]
                self.assertEqual(check(corrected)["findings"], [])
        self.assertEqual(check("Choose a LED or an LED and a SQL dialect.")["findings"], [])

    def test_engineering_labels_in_context(self):
        for text in [
            "Panel A and panel B contain samples.",
            "Matrix A is invertible.",
            "The relay at port A opens.",
            "The labels show 2 A and 5 W.",
            "Fig. 2A shows the lamps.",
            "Table 3A gives their costs.",
            "Section 4A covers wiring.",
            "Appendix 5A lists the parts.",
        ]:
            with self.subTest(text=text):
                self.assertEqual([f["rule"] for f in check(text)["findings"]], [])

    def test_unit_spacing_and_style_do_not_change_language_score(self):
        quantities = ["3.3V", "5W", "2A", "8mV", "6µA", "7μA", "4kΩ"]
        result = check("The labels read " + ", ".join(quantities) + ".")
        self.assertEqual([f["match"] for f in result["findings"]], quantities)
        self.assertEqual({f["rule"] for f in result["findings"]}, {"unit-usage"})
        self.assertEqual(result["style_issues"], len(quantities))
        self.assertEqual((result["language_issues"], result["local_score"]), (0, 100))
        good = "The T2A fuse is rated at 2 A, 5\u00a0W and 3.3 V."
        self.assertEqual(check(good)["findings"], [])
        text = "Figs. 2A and 3A show a 2A fuse."
        (hit,) = check(text)["findings"]
        self.assertEqual((hit["rule"], hit["match"]), ("unit-usage", "2A"))
        self.assertEqual(hit["start"], text.rindex("2A"))

    def test_figure_spacing_and_angle_notation_are_style(self):
        result = check("See Fig.2 for the knob at 30 degrees of rotation.")
        self.assertEqual(
            [f["rule"] for f in result["findings"]], ["figure-reference", "degree-words"]
        )
        self.assertEqual((result["style_issues"], result["local_score"]), (2, 100))
        self.assertEqual(check("See Fig. 2 for the knob at 30°.")["findings"], [])


class ProtectedText(unittest.TestCase):
    def test_url_and_email_masking_preserves_unicode_spans(self):
        links = (
            "https://example.invalid/teh/5W HTTPS://example.invalid/teh/2A teh@example.invalid"
        )
        text = "Café ☕ " + links + "\nTeh tool works."
        self.assertEqual(len(masked(text)), len(text))
        self.assertEqual(word_count(text), 4)
        (hit,) = check(text)["findings"]
        self.assertEqual((hit["match"], hit["suggestion"], hit["line"]), ("Teh", "The", 2))
        self.assertEqual(text[hit["start"] : hit["end"]], "Teh")

    def test_masked_links_separate_words_and_keep_sentence_boundaries(self):
        for link in ["https://example.invalid", "editor@example.invalid"]:
            with self.subTest(link=link):
                text = f"Send a note to {link} to join."
                self.assertEqual([f["rule"] for f in check(text)["findings"]], [])
        text = "Visit www.example.invalid. The map opens."
        self.assertEqual(len(list(sentences(masked(text)))), 2)

    def test_numbers_and_protected_tokens_alone_are_not_prose(self):
        for token in ["⟨math⟩", "`teh`", "https://example.invalid/teh"]:
            with self.subTest(token=token), self.assertRaises(InputError):
                check("123 " + token, markdown=True)

    def test_unicode_lookalikes_and_dictionary(self):
        text = "TEH wİch ın order to test a model. Teh lamp was recieved."
        result = check(text, grammar=OfflineGrammar("builtin", {"recieved"}))
        self.assertEqual([f["match"] for f in result["findings"]], ["Teh"])

    def test_markdown_code_spans_preserve_surrounding_prose(self):
        for code in ["`teh the the 5V`", "``teh the the 5V``", "``teh ` 5V``"]:
            with self.subTest(code=code):
                result = check(f"Run {code} now.\nTeh light blinks.", markdown=True)
                self.assertEqual(result["words"], 5)
                (hit,) = result["findings"]
                self.assertEqual((hit["match"], hit["line"]), ("Teh", 2))

    def test_adjacent_multiline_code_preserves_diagnostics_and_warnings(self):
        text = "Run `the the\n5V`. Teh output of `2A` is $x$."
        result = check(text, markdown=True)
        (hit,) = result["findings"]
        self.assertEqual((hit["match"], hit["line"]), ("Teh", 2))
        self.assertEqual(result["words"], 5)
        self.assertEqual(sum("code" in w for w in result["warnings"]), 1)
        self.assertTrue(any("equation" in w for w in result["warnings"]))
        with self.assertRaisesRegex(InputError, "code"):
            check("123 `teh`", markdown=True)


class OptionalGrammar(unittest.TestCase):
    def test_missing_harper_only_blocks_explicit_request(self):
        with patch.dict("sys.modules", {"harper": None}):
            self.assertEqual(OfflineGrammar("auto", set()).name, "builtin")
            with self.assertRaisesRegex(InputError, "Harper"):
                OfflineGrammar("harper", set())

    @unittest.skipUnless(find_spec("harper"), "Install the grammar extra to test Harper.")
    def test_harper_is_advisory_and_deduplicates_repeated_suggestions(self):
        text = "Café ☕. Teh kittnen slept.\n\nTeh kittnen slept."
        baseline = check(text)
        result = check(text, grammar=OfflineGrammar("harper", set()))
        for key in ("categories", "local_score", "language_issues"):
            self.assertEqual(result[key], baseline[key])
        self.assertEqual(result["advisories"], 1)
        (extra,) = [f for f in result["findings"] if f["severity"] == "info"]
        self.assertEqual((extra["match"], extra["suggestion"]), ("kittnen", "kitten"))
        allowed = check(text, grammar=OfflineGrammar("auto", {"kittnen"}))
        self.assertEqual(allowed["findings"], baseline["findings"])
