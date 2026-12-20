"""Synthetic end-to-end tests for math-heavy, multi-file manuscripts."""

import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from ieee_enago_check.engine import analyze
from ieee_enago_check.grammar import OfflineGrammar
from ieee_enago_check.latex import extract_tex


class Manuscript(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.main = self.root / "main.tex"
        self.main.write_text(
            "\\documentclass{article}\n\\begin{document}\n\\input{sample}\n\\end{document}\n",
            encoding="utf-8",
        )
        self.grammar = OfflineGrammar("builtin", set())

    def parse(self, text):
        (self.root / "sample.tex").write_text(text, encoding="utf-8")
        return extract_tex(self.main)

    def check(self, text):
        return analyze(self.parse(text), self.main, self.grammar)

    def rules(self, text):
        return [f["rule"] for f in self.check(text)["findings"]]

    def test_sentences_after_formulas_keep_their_own_locations(self):
        for mark, start in ((".", "Here"), ("?", "Then"), ("!", "Here")):
            first = f"The average is bounded{mark}"
            result = self.check(first + "\n" + start + " $q$ denotes the count.")
            (hit,) = [f for f in result["findings"] if f["rule"] == "math-as-argument"]
            self.assertEqual((hit["source"], hit["line"]), ("sample.tex", 2))
            self.assertEqual(hit["match"], start + " ⟨math⟩ denotes")
        (hit,) = self.check("We use $u$ instead of $v$.")["findings"]
        self.assertEqual(hit["match"], "use ⟨math⟩ instead of")

    def test_placeholder_numbers_do_not_inflate_sentence_lengths(self):
        text = "A " + "small red square " * 14 + "looks familiar"
        for ref in (r"~\cite{key}", r"~\ref{key}", r"~\eqref{key}"):
            with self.subTest(ref=ref):
                result = self.check(text + ref + ".")
                self.assertEqual(result["words"], 45)
                self.assertNotIn("long-sentence", self.rules(text + ref + "."))
                self.assertIn("long-sentence", self.rules(text + ref + " today."))
        self.assertEqual(self.check("The values are 1 and 1.")["words"], 6)
        self.assertIn("reference-agreement", self.rules(r"Fig.~\ref{t} show a square."))

    def test_diacritics_use_the_accented_character(self):
        text = r"Garc\'ia compared M\"{u}ller, Fran\c{c}ois and Dvo\v{r}\'ak."
        doc = self.parse(text)
        self.assertEqual(doc.blocks[0].text, "García compared Müller, François and Dvořák.")
        self.assertFalse(any("Unknown command" in x for x in doc.warnings))
        self.assertEqual(self.parse(r"A \'{\i} label.").blocks[0].text, "A í label.")

    def test_grouped_prose_begins_after_its_directive(self):
        for command in ("caption[Short]", "section", "subsection*", "title", "abstract"):
            for trailing in ("", "%"):
                with self.subTest(command=command, trailing=trailing):
                    source = (
                        "\\"
                        + command
                        + "{"
                        + trailing
                        + "\n  Teh measurement agrees.}"
                        + r"\label{abc}"
                        + "\n\nThe sensor works."
                    )
                    (f,) = self.check(source)["findings"]
                    self.assertEqual((f["match"], f["line"]), ("Teh", 2))
                    self.assertEqual(
                        self.parse(source).blocks[0].text, "Teh measurement agrees."
                    )

    def test_units_after_numeric_math_require_a_separator(self):
        for example in (r"$3.2$mV", r"\(-5\)dB", r"$12$GHz", "9dB"):
            self.assertIn("unit-usage", self.rules(f"The meter reads {example}."), example)
        for example in (r"$3.2$~mV", r"\(-5\)\,dB", r"$4$th", r"$t$s", r"$3dB$", r"$3.2$ mV"):
            self.assertNotIn("unit-usage", self.rules(f"The meter reads {example}."), example)

    def test_common_prose_errors_are_separate_from_math(self):
        for bad, rule in (
            (r"The offset varies between $p$ to $r$ at night.", "symbolic-range"),
            ("We have the ability to measure it.", "wordy-phrase"),
            ("The gap can widens.", "modal-verb"),
            ("The path must follows the river.", "modal-verb"),
            ("A reading can reaches the limit.", "modal-verb"),
            ("The wave can collapses.", "modal-verb"),
            ("These conditions is sufficient.", "plural-agreement"),
            ("The readings are stable and the results is clear.", "plural-agreement"),
            ("The device uses a geometirc test.", "spelling"),
            ("The regions overlap, where where the wire bends.", "repeated-word"),
            ("We sampled the station station today.", "repeated-word"),
            ("This panel panel is dark.", "repeated-word"),
            (r"Table~\ref{t} use the mean.", "reference-agreement"),
            ("Panels (a) and (b) gives details.", "reference-agreement"),
            ("Lines shows a trend.", "plural-agreement"),
        ):
            with self.subTest(bad=bad):
                self.assertIn(rule, self.rules(bad))

    def test_number_agreement_across_modifiers_and_quantities(self):
        for text, rule in (
            ("The recorded measurements varies with time.", "plural-agreement"),
            ("The results of our study shows a gain.", "plural-agreement"),
            ("The proposed method are accurate.", "singular-agreement"),
            ("The count of those devices are fixed.", "singular-agreement"),
            ("The output of these filters change with age.", "singular-agreement"),
            ("The length of their tube vary throughout the year.", "singular-agreement"),
            ("The width of its slot vary across the array.", "singular-agreement"),
            ("The power increase rapidly.", "singular-agreement"),
            ("Its power travel in the guide.", "singular-agreement"),
            ("The design change over time.", "singular-agreement"),
            ("The filter may passes the harmonic.", "modal-verb"),
            ("The reciever is warm.", "spelling"),
            (r"The upper bound is $1$, so so both estimates hold.", "repeated-word"),
        ):
            with self.subTest(text=text):
                self.assertIn(rule, self.rules(text))

    def test_plural_object_of_a_gerund_is_not_the_subject(self):
        for text in (
            "Recycling the devices reduces waste.",
            "We finished early. Checking these filters\nis easy.",
            "Reviewing the test results has helped.",
            "Knowing the results is helpful.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.rules(text), [])

        for text in (
            "Recycling the devices reduces waste. The filters is clean.",
            "This morning the filters is clean.",
            "Assuming the devices is new would be a mistake.",
            "Thinking the values is 1.5, we started.",
            "The corresponding filters is clean.",
        ):
            with self.subTest(text=text):
                (hit,) = self.check(text)["findings"]
                self.assertEqual((hit["rule"], hit["match"]), ("plural-agreement", "is"))

    def test_compound_heads_can_be_nouns_in_either_position(self):
        for text in (
            "A late frost explains the rate change on Monday.",
            "One delayed delivery triggers a rate increase on weekends.",
            "We tracked the rate change over time.",
            "We observe the rate increase.",
            "Record the rate change on Friday.",
            "The committee reviewed the test report.",
            "We noted the rate increase because the fare was higher.",
            "The price fell, so the rate change measures demand.",
            "The rate increase on Monday was temporary.",
            "The test result surprised the baker.",
            "The test result agreed with the label.",
            "The rate change also affects sales.",
            "The rate increase accounts for the difference.",
            "The rate increase shifts the burden to shops.",
            "The sample yield fell.",
            "These sample yields differ.",
            "Those test displays are new.",
            "These sample lists include dates.",
            "The model uses results from a survey.",
            "The table lists changes in attendance.",
            "This device uses change detection.",
            "These test reports the clerk filed were late.",
            "If the rate were higher, we would wait.",
            "The rate changes because demand varies.",
            "The rates change because demand varies.",
            "The rate and the count change together.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.check(text)["findings"], [])

    def test_compound_agreement_locates_only_the_predicate(self):
        for text, bad, good, number in (
            ("The rate change\nare temporary.", "are", "is", "singular"),
            ("The test result show damage.", "show", "shows", "singular"),
            ("The rate change measure demand.", "measure", "measures", "singular"),
            ("These rate changes\nis temporary.", "is", "are", "plural"),
            ("Those test reports contains dates.", "contains", "contain", "plural"),
            ("The test results suggests a delay.", "suggests", "suggest", "plural"),
            ("The recorded sample yields differs.", "differs", "differ", "plural"),
            ("The rate change on Fridays.", "change", "changes", "singular"),
            ("The rate increase rapidly.", "increase", "increases", "singular"),
            ("The design change lives.", "change", "changes", "singular"),
            ("The device change speed.", "change", "changes", "singular"),
            ("As a result the rate change over time.", "change", "changes", "singular"),
            ("On Mondays the rate change early.", "change", "changes", "singular"),
            ("If the rate change, we wait.", "change", "changes", "singular"),
            ("We ask whether the rate change.", "change", "changes", "singular"),
            ("The rate change because demand grew.", "change", "changes", "singular"),
            ("We stopped because the rate change.", "change", "changes", "singular"),
            ("Sales rose, so the rate change with demand.", "change", "changes", "singular"),
            ("The rates changes because demand grew.", "changes", "change", "plural"),
            ("The rates changes on Fridays.", "changes", "change", "plural"),
            ("The test results measures the delay.", "measures", "measure", "plural"),
        ):
            with self.subTest(text=text):
                (hit,) = self.check(text)["findings"]
                self.assertEqual((hit["rule"], hit["match"]), (number + "-agreement", bad))
                self.assertEqual(hit["line"], text[: text.index(bad)].count("\n") + 1)
                self.assertEqual(self.check(text.replace(bad, good))["findings"], [])

    def test_compound_demonstratives(self):
        for text, old, new in (
            ("This test reports are late.", "This", "These"),
            ("These test reports an error.", "These", "This"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.rules(text), ["demonstrative-number"])
                self.assertEqual(self.rules(text.replace(old, new)), [])

    def test_legitimate_repetition_and_contrasts(self):
        for text in (
            "The power increase is small.",
            "The frequency change becomes visible.",
            "The design change reduces the size.",
            "The test result agrees with the baseline.",
            "The test results agree with the baseline.",
            "The test result was reproducible.",
            "These simulation results confirm the calculation.",
            "These test results agree with the measurements.",
            "These field measurements agree with theory.",
            "Traces A and B overlap.",
            "Samples A and B have equal mass.",
            "We denote the first point by A and the second by B.",
            "The system uses the amplitude change as its objective.",
            "The power increase and the corresponding voltage drop are related.",
            "A number of these sensors are faulty.",
            "A number of the devices were on.",
            "A power increase would be unexpected.",
            "A test result can change with temperature.",
            "The frequency change in the measurement is small.",
            "The observed decrease in power was expected.",
            "The number of these sensors is fixed.",
            "The number of measurements is constant.",
            "A number of results are available.",
            "A series of measurements shows the variation.",
            "The proposed methods are accurate.",
            "The length of their tube varies with temperature.",
            "The plots show the change in frequency.",
            "The device output and the sensor agree.",
            "The amplitude of the signal and the noise is displayed.",
            "The first-order transfer function is exact.",
            "The lecturer said that that result was independent.",
            "We can pass the signal to the filter.",
            "The can is filled with helium.",
            "The can of paint is empty.",
            "The color was so, so bright.",
            "We knew that that result mattered.",
            "The patient had had two visits.",
            "The student repeated the word very, very slowly.",
            "The question is whether the model can widen the gap.",
            "The label on the can shows the volume.",
            "The result of the calculation and the tests is clear.",
            "The meter and the relay are on.",
            "The ratio between the cases is stable.",
            "The lines of the plot follow the observations.",
            r"The response ranges from $p$ to $r$ under load.",
            r"The model uses $x$ and $x$ throughout.",
            "Panels (a) and (b) give details.",
            "Table IV lists the costs.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.check(text)["language_issues"], 0)


@unittest.skipUnless(find_spec("harper"), "Install the grammar extra to test suggestions.")
class ManuscriptAdvice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grammar = OfflineGrammar("harper", set())

    def findings(self, text):
        with TemporaryDirectory() as folder:
            f = Path(folder) / "main.tex"
            f.write_text(text, encoding="utf-8")
            return analyze(extract_tex(f), f, self.grammar)["findings"]

    def test_display_continuation_and_new_sentence(self):
        text = "The model gives\n\\begin{equation}\nx=1,\n\\end{equation}\nwhere the estimate is valid. We keep the model fixed."
        self.assertFalse(any(f["match"] == "where" for f in self.findings(text)))
        text = "The value is\n\\begin{equation}\nx=1.\n\\end{equation}\nthe two terms agree."
        self.assertTrue(
            any(
                f["match"] == "the" and f["line"] == 5 and f["suggestion"] == "The"
                for f in self.findings(text)
            )
        )

    def test_math_suffix_panel_label_and_units(self):
        for phrase, banned in (
            (r"The $j$th term vanishes.", "th"),
            ("Panels (a) and (b) show the curves.", "a"),
            (r"The loss is 2~Np/m.", "Np"),
            (r"The pulse lasted 1.5~s on average.", "s on"),
            ("The length is 3 m.", "m."),
        ):
            with self.subTest(phrase=phrase):
                self.assertFalse(any(f["match"] == banned for f in self.findings(phrase)))

    def test_readability_does_not_hide_local_advice(self):
        text = (
            "We collected "
            + "red and green boxes from the warehouse " * 7
            + "and saw a kittnen."
        )
        hits = self.findings(text)
        self.assertTrue(any(f["rule"] == "long-sentence" for f in hits))
        self.assertTrue(any(f["match"] == "kittnen" for f in hits))
