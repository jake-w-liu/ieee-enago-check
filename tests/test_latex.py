"""Synthetic fixtures for the offline TeX reader."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ieee_enago_check.latex import extract_tex
from ieee_enago_check.model import InputError


class LatexReaderTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "draft"
        self.root.mkdir()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def read(self, text):
        return extract_tex(self.write("main.tex", text))

    def test_structure_and_first_source_lines(self):
        doc = self.read(r"""\documentclass{article}
\title[Short]{A \textit{small} \\
survey}
\author{Hidden\thanks{Funding}}
\begin{document}
\maketitle
\begin{abstract}
One sample
suffices.
\end{abstract}
\begin{IEEEkeywords}Sampling, surveys\end{IEEEkeywords}
\section*{Design \emph{choices}}\label{sec:A}
\IEEEPARstart{W}{e} collect data.

% This does not move the next block to line 15.
We check the counts.\par Another check.
\end{document}
Not included.""")
        self.assertEqual(
            [(b.kind, b.line, b.text) for b in doc.blocks],
            [
                ("title", 2, "A small\nsurvey"),
                ("abstract", 8, "One sample\nsuffices."),
                ("keywords", 11, "Sampling, surveys"),
                ("heading", 12, "Design choices"),
                ("body", 13, "We collect data."),
                ("body", 16, "We check the counts."),
                ("body", 16, "Another check."),
            ],
        )
        self.assertTrue(all(b.source == "main.tex" for b in doc.blocks))

    def test_abstract_group_in_preamble(self):
        doc = self.read(r"""\IEEEtitleabstractindextext{
\begin{abstract}We compare sensors.\end{abstract}}
\begin{document}We tested twelve.\end{document}""")
        self.assertEqual([b.kind for b in doc.blocks], ["abstract", "body"])

    def test_comments_escapes_and_formatting(self):
        doc = self.read(r"""% \input{../ignored}
A \textbf{blue \emph{box}} costs \$2 \& saves 10\%.% ignore
~The \mbox{re% join
  sult} is \href{link}{clear}. A\_1, \#2, and \{t\}.""")
        self.assertEqual(
            doc.blocks[0].text,
            "A blue box costs $2 & saves 10%.\nThe result\nis clear. A_1, #2, and {t}.",
        )

    def test_math_citations_and_references(self):
        doc = self.read(r"""Set $u$ to \(v\)~\cite[see][p.~7]{key,other}.
See Fig.~\ref{a} and (\eqref{b}).
\begin{align*}a &= b,\label{e}\end{align*}
where $b$ is constant. \[x = y.\] The estimate $$r^2$$ is stable.""")
        self.assertEqual(
            doc.blocks[0].text,
            "Set ⟨math⟩ to ⟨math⟩ [1].\nSee Fig. 1 and (1).\n"
            "⟨math⟩,\nwhere ⟨math⟩ is constant. ⟨math⟩. The estimate ⟨math⟩ is stable.",
        )
        self.assertTrue(any("placeholder" in w for w in doc.warnings))

    def test_numbered_lines_survive_a_multiline_display(self):
        doc = self.read(r"""\section{Sensors}
We use
\begin{IEEEeqnarray}{c}
y=x
\end{IEEEeqnarray}
to measure
the response.""")
        block = doc.blocks[1]
        self.assertEqual(block.line, 2)
        self.assertEqual(block.text, "We use\n⟨math⟩\n\n\nto measure\nthe response.")
        self.assertEqual(block.line + block.text[: block.text.index("response")].count("\n"), 7)

    def test_metadata_in_input_and_hidden_definitions(self):
        self.write(
            "front.tex",
            r"""\def\style#1{\title{Unused}}
\title{Rural roads}
\author{Hidden}""",
        )
        doc = self.read(r"""\input{front}
\begin{document}
\hyperref[grid]{The grid} is complete.
\end{document}""")
        self.assertEqual(
            [(b.kind, b.text) for b in doc.blocks],
            [("title", "Rural roads"), ("body", "The grid is complete.")],
        )

    def test_multiline_inline_math_keeps_punctuation_and_following_lines(self):
        doc = self.read("Choose $p +\nq$, then measure\nthe length.")
        self.assertEqual(doc.blocks[0].text, "Choose ⟨math⟩,\nthen measure\nthe length.")

    def test_display_punctuation_survives_numbering_and_nested_environments(self):
        doc = self.read(r"""A display \[\begin{aligned}q&=1,\end{aligned}\label{a}\]
where the index starts at one. Another display \[r=2.\nonumber\] Done.""")
        self.assertEqual(
            doc.blocks[0].text,
            "A display ⟨math⟩,\nwhere the index starts at one. Another display ⟨math⟩. Done.",
        )

    def test_manual_bibliography_heading(self):
        doc = self.read(r"One note.\section*{References}An entry.")
        self.assertEqual([b.text for b in doc.blocks], ["One note."])
        self.assertTrue(any("bibliography" in w for w in doc.warnings))

    def test_skipped_conditions_and_footnotes_do_not_insert_prose(self):
        doc = self.read(r"""\iffalse\iffalse\input{../ignored}\fi\input{../ignored}\fi
A note\footnote{Omitted.} follows.""")
        self.assertEqual([b.text for b in doc.blocks], ["A note follows."])
        self.assertTrue(any("footnotes" in w for w in doc.warnings))

    def test_float_captions_and_omissions(self):
        doc = self.read(r"""\begin{figure*}[t]
\resizebox{1cm}{!}{\begin{tikzpicture}\node{hidden};\end{tikzpicture}}
\caption[Short]{Two \textit{batches} at $t$.}\label{a}
\end{figure*}
\begin{table}
\caption{Sample counts.}
\begin{tabular}{lr} Hidden & 3 \\ \end{tabular}
\end{table}
\begin{thebibliography}{99}\bibitem{key} Hidden.\end{thebibliography}
\bibliography{notes}""")
        self.assertEqual(
            [(b.kind, b.line, b.text) for b in doc.blocks],
            [("caption", 3, "Two batches at ⟨math⟩."), ("caption", 6, "Sample counts.")],
        )
        for omitted in ("graphics", "table", "bibliography"):
            self.assertTrue(any(omitted in w for w in doc.warnings))

    def test_nested_inputs_resolve_from_root_and_sibling(self):
        one = self.write("parts/one.tex", "\n\\subsection[Short]{Notes}\n\\input{two}")
        two = self.write("parts/two.tex", "\n\nA local note.\n\\input parts/three.tex")
        three = self.write("parts/three.tex", "Another note.")
        doc = self.read(r"\include{parts/one}")
        self.assertEqual(doc.sources, [self.root / "main.tex", one, two, three])
        self.assertEqual(
            [(b.source, b.line) for b in doc.blocks],
            [("parts/one.tex", 2), ("parts/two.tex", 3), ("parts/three.tex", 1)],
        )

    def test_missing_circular_and_unsupported(self):
        self.write("loop.tex", r"\input{main}")
        doc = self.read(r"\input{missing}\input{loop}\custom{Read this.}")
        self.assertEqual([b.text for b in doc.blocks], ["Read this."])
        for issue in ("missing", "circular", "custom"):
            self.assertTrue(any(issue in w.lower() for w in doc.warnings))

    def test_literal_macros_in_nested_sources_are_mapped_to_their_use(self):
        self.write("config/setup.tex", r"\input{numbers}")
        self.write(
            "config/numbers.tex",
            r"""\newcommand*{\Copies}[0]{2{,}500}
\newcommand\Label{red
and blue}
\newcommand{\Fraction}{12.5\%}""",
        )
        self.write(
            "chapters/results.tex",
            r"""\subsection[Brief]{\textit{\Label{}} samples}
\begin{figure}
\caption{We retained \Fraction{} of the \Copies{} cards.}
\end{figure}
The \Label{} cards
are on display. See Fig.~\ref{cards}.""",
        )
        doc = self.read(r"""\input{config/setup}
\title{A set of \Copies{} cards}
\begin{document}
\input{chapters/results}
\end{document}""")
        self.assertEqual(
            [(b.kind, b.line, b.text) for b in doc.blocks],
            [
                ("title", 2, "A set of 2,500 cards"),
                ("heading", 1, "red and blue samples"),
                ("caption", 3, "We retained 12.5% of the 2,500 cards."),
                ("body", 5, "The red and blue cards\nare on display. See Fig. 1."),
            ],
        )
        self.assertTrue(all(b.source == "chapters/results.tex" for b in doc.blocks[1:]))
        (span,) = doc.blocks[-1].reference_spans
        self.assertEqual(doc.blocks[-1].text[slice(*span)], "1")
        self.assertEqual(sum("use sites" in w for w in doc.warnings), 1)
        self.assertFalse(any("Unknown command" in w for w in doc.warnings))

    def test_literal_math_preserves_number_markers_and_excludes_expressions(self):
        doc = self.read(r"""\newcommand{\Reading}{-2.1e-3}
\newcommand{\Device}{sensor}
The \Device{} reads \Reading{}~mV.
We compare $\Reading$mV with \(\Reading{}\)~mV, $x+\Reading$, and $\Device$.""")
        (block,) = doc.blocks
        self.assertEqual(
            block.text,
            "The sensor reads -2.1e-3 mV.\nWe compare ⟨math⟩mV with ⟨math⟩ mV, ⟨math⟩, and ⟨math⟩.",
        )
        self.assertEqual(len(block.numeric_math), 2)
        self.assertEqual(
            [block.text[start : end + 2] for start, end in block.numeric_math],
            ["⟨math⟩mV", "⟨math⟩ m"],
        )

    def test_redefinitions_are_local_to_groups_and_environments(self):
        doc = self.read(r"""\newcommand{\CountA}{11}
\providecommand{\CountA}{22}
First \CountA, {\renewcommand{\CountA}{33}next \CountA}, last \CountA.
\begin{abstract}
\renewcommand{\CountA}{44}
\begin{keywords}\renewcommand{\CountA}{55}Group \CountA\end{keywords}
Still \CountA.
\end{abstract}
Again \CountA.""")
        self.assertEqual(
            [(b.kind, b.text) for b in doc.blocks],
            [
                ("body", "First 11, next 33, last 11."),
                ("keywords", "Group 55"),
                ("abstract", "Still 44."),
                ("body", "Again 11."),
            ],
        )

    def test_unsupported_redefinitions_cannot_reuse_old_values(self):
        for replacement in (
            r"\renewcommand{\Amount}[1]{100}",
            r"\renewcommand{\Amount}[1][20]{#1}",
            r"\renewcommand{\Amount}{\Other}",
            r"\renewcommand{\Amount}{\Amount}",
            r"\def\Amount#1{100}",
            r"{\gdef\Amount{100}}",
        ):
            with self.subTest(replacement=replacement):
                doc = self.read(
                    r"\newcommand{\Amount}{77}\newcommand{\Other}{99}"
                    + replacement
                    + r"The \Amount{outer text} remains."
                )
                self.assertEqual(doc.blocks[0].text, "The outer text remains.")
                self.assertTrue(any("unsupported macro" in w for w in doc.warnings))

    def test_literal_macros_never_resolve_input_paths_or_run_commands(self):
        self.write("private.tex", "Do not read.")
        doc = self.read(r"""\newcommand{\Hidden}{\input{private}}
\newcommand{\Nested}{\Hidden}
Only \Nested{} visible.""")
        self.assertEqual([b.text for b in doc.blocks], ["Only visible."])
        self.assertEqual(doc.sources, [self.root / "main.tex"])
        self.assertTrue(any("Unresolved TeX input" in w for w in doc.warnings))
        with self.assertRaisesRegex(InputError, "literal local TeX input"):
            self.read(r"\newcommand{\Filename}{private}Body.\input{\Filename}")

    def test_literal_replacements_share_the_expanded_size_limit(self):
        definition = r"\newcommand{\Chunk}{" + "a" * 65_536 + "}"
        with self.assertRaisesRegex(InputError, "size exceeds"):
            self.read(definition + r"\Chunk{}" * 256)

    def test_no_executable_macro_expansion_or_literal_code(self):
        doc = self.read(r"""\newcommand{\unused}[1]{\input{../ignore}}
\begin{verbatim}\input{../ignore}\end{verbatim}
Only \verb|\input{../ignore}| prose.""")
        self.assertEqual([b.text for b in doc.blocks], ["Only prose."])

    def test_refuses_unsafe_includes_even_from_nested_files(self):
        for target in (
            "",
            ".",
            "../outer.tex",
            "parts/../other.tex",
            "/outside.tex",
            "|command",
            r"\name.tex",
        ):
            with self.subTest(target=target), self.assertRaises(InputError):
                self.write("parts/inner.tex", "\\input{" + target + "}")
                self.read(r"Local. \input{parts/inner}")

    def test_refuses_symlink_at_any_level(self):
        outer = self.write("../outer.tex", "Outside.")
        try:
            (self.root / "linked.tex").symlink_to(outer)
            (self.root / "alias").symlink_to(outer.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        for target in ("linked.tex", "alias/outer.tex"):
            with self.subTest(target=target), self.assertRaises(InputError):
                self.read("Local. \\input{" + target + "}")
        with self.assertRaises(InputError):
            extract_tex(self.root / "linked.tex")

    def test_empty_unreadable_and_malformed_sources(self):
        with self.assertRaises(InputError):
            extract_tex(self.root / "absent.tex")
        for text in ("", "% Nothing", "Lost $x", r"\caption{Unclosed", r"\[x"):
            with self.subTest(text=text), self.assertRaises(InputError):
                self.read(text)


if __name__ == "__main__":
    unittest.main()
