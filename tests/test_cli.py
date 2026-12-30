"""Public CLI contracts, including local report pairing and no outbound requests."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ieee_enago_check.cli import main
from ieee_enago_check.model import CATEGORIES
from ieee_enago_check.reports import parse_report


def synthetic(name: str = "sample.txt") -> str:
    # Invented layout with text interleaved from a neighboring column.
    return f"""Language check report
File   {name}
Journal   Example Journal
Checked on  15 May 2030
Language Correctness 100
Some explanatory text 0 errors
Scale from 0 to 100 for Readability 100
Some text 0 errors
Grade for Conciseness
Words in the other column. 100
Some text 0 errors
Global score: 100 Formal tone 100
Some text 0 errors
Inclusive language 100
Some text 0 errors
"""


class Command(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.write("sample.txt", "The beam covers the receiver.")
        self.report = self.write("scores.txt", synthetic())
        self.record = self.folder / "pair.lqr.json"

    def write(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def invoke(self, *argv, code=0, text="", json_out=True):
        opts = list(map(str, argv))
        if opts[0] in ("compare", "check") and "--engine" not in opts:
            opts.extend(["--engine", "builtin"])
        if json_out:
            opts.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(text)):
            result = main(opts)
        self.assertEqual(result, code, (out.getvalue(), err.getvalue()))
        if json_out:
            self.assertEqual(err.getvalue(), "")
            payload = json.loads(out.getvalue())
            if result == 2:
                self.assertIn("error", payload)
                self.assertNotIn("results", payload)
            return payload
        return err.getvalue() if result == 2 else out.getvalue()

    def test_mixed_path_and_option_order_and_json_errors(self):
        other = self.write("other file.tex", "A second experiment uses the sensor.")
        data = self.invoke("check", self.source, "--engine", "builtin", other)
        self.assertEqual(
            [r["document"] for r in data["results"]], [self.source.name, other.name]
        )
        self.invoke("check", self.source, "--engine", "missing", code=2)
        self.invoke("check", self.source, "--unknown", code=2)
        self.invoke("report", code=2)

    def test_misplaced_scores_do_not_verify_as_a_match(self):
        for extra in ("Global score: 66", "Correctness 51\n3 errors", "7 errors"):
            self.report.write_text(
                synthetic().replace("Checked on", extra + "\nChecked on"), encoding="utf-8"
            )
            with self.subTest(extra=extra):
                self.invoke("report", self.report, code=2)
                self.invoke(
                    "compare", self.source, self.report, "--record", self.record, code=2
                )
                self.assertFalse(self.record.exists())

    def test_same_name_batch_keeps_sources_relative_and_labels_distinct(self):
        paths = [self.folder / project / "src" / "main.tex" for project in ("first", "second")]
        for path in paths:
            path.parent.mkdir(parents=True)
            path.write_text("The response is small.", encoding="utf-8")
        results = self.invoke("check", *paths)["results"]
        labels = [entry["document"] for entry in results]
        self.assertEqual(labels, ["first/src/main.tex", "second/src/main.tex"])
        text = self.invoke("check", *paths, json_out=False)
        for label, result in zip(labels, results, strict=True):
            self.assertIn(label, text)
            self.assertEqual(result["sources"][0]["file"], "main.tex")
        self.assertNotIn(str(self.folder), text)

    def test_literal_option_like_filename(self):
        self.write("-sample.tex", "The sample is cold.")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "ieee_enago_check",
                "check",
                "--engine",
                "builtin",
                "--json",
                "--",
                "-sample.tex",
            ],
            cwd=self.folder,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][0]["document"], "-sample.tex")

    def test_roles_and_offline(self):
        with (
            patch("socket.socket.connect", side_effect=AssertionError("unexpected network")),
            patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")),
        ):
            item = self.invoke("check", self.source, "--engine", "auto")["results"][0]
            self.assertEqual(item["mode"], "offline_estimate")
            self.assertNotIn("global_score", item)
            report = self.invoke("report", self.report)
            self.assertEqual(report["mode"], "saved_report")
            self.assertEqual(tuple(report["categories"]), CATEGORIES)
            self.assertNotIn("local_score", report)
            data = self.invoke("compare", self.source, self.report, "--record", self.record)
            self.assertTrue(data["global_and_category_values_match"])
            self.assertEqual(list(data["local_minus_report"].values()), [0] * 11)
            self.assertTrue(data["user_paired"])
            known = self.invoke("verify", self.source, self.report, self.record)
            self.assertEqual(known["mode"], "unchanged_pair")
            self.assertEqual(known["report"], report)
            self.assertEqual(item["sources"], known["sources"])

    def test_report_cannot_stand_in_for_manuscript(self):
        raw = synthetic("same.txt").replace("report\nFile", "report\n\nFile")
        saved = self.write("same.txt", raw)
        self.invoke("report", saved)
        self.invoke("check", saved, code=2)
        self.invoke("check", "-", text=raw, code=2)
        self.invoke("compare", saved, saved, "--record", self.record, code=2)
        self.assertFalse(self.record.exists())
        self.invoke("compare", saved, self.write("other.txt", raw), code=2)

    def test_report_header_spacing_cannot_bypass_detection(self):
        raw = synthetic().replace("Language check report", "Language  check\treport")
        saved = self.write("layout.txt", raw)
        self.invoke("report", saved)
        self.invoke("check", saved, code=2)
        self.invoke("check", "-", text=raw, code=2)

    def test_paired_report_keeps_reported_counts_and_score_separate(self):
        report = synthetic().replace("Correctness 100", "Correctness 84")
        report = report.replace("0 errors", "3 errors", 1).replace("score: 100", "score: 92")
        self.write(self.report.name, report)
        self.invoke("compare", self.source, self.report, "--record", self.record, code=1)
        args = ("check", self.source, "--paired-report", self.report, self.record)
        data = self.invoke(*args, code=1)
        local = data["results"][0]
        self.assertEqual((local["local_score"], local["language_issues"]), (100, 0))
        self.assertNotIn("global_score", local)
        self.assertEqual(data["paired_report"]["mode"], "unchanged_pair")
        self.assertEqual(data["paired_report"]["report"], self.invoke("report", self.report))
        self.assertEqual(data["local_minus_report"]["global_score"], 8)
        self.assertEqual(data["local_minus_report"]["correctness.errors"], -3)
        output = self.invoke(*args, "--fail-on", "never", json_out=False)
        self.assertLess(output.index("Reported score 92"), output.index("Local rules 100"))
        self.invoke(*args, "--fail-on", "info", code=1)
        self.invoke(*args, "--ignore", "spelling", code=1)

    def test_paired_report_requires_one_unchanged_project(self):
        child = self.write("extra.tex", "The birds nest in the reeds.")
        source = self.write("root.tex", r"\input{extra}")
        report = self.write("paper.txt", synthetic(source.name))
        pair = ("--paired-report", report, self.record)
        self.invoke("check", source, *pair, code=2)
        self.invoke("compare", source, report, "--record", self.record)
        self.invoke("check", source, *pair)
        self.invoke("check", "-", *pair, text="The birds nest in the reeds.", code=2)
        self.invoke("check", source, child, *pair, code=2)
        for file in (child, report, self.record):
            old = file.read_bytes()
            file.write_bytes(old + b"changed")
            data = self.invoke("check", source, *pair, "--fail-on", "never", code=2)
            self.assertNotIn("paired_report", data)
            file.write_bytes(old)
        self.invoke("check", source, *pair)

    def test_extraction_counts_only_prose_and_reports_omitted_math(self):
        path = self.write(
            "example.tex",
            r"\section{A heading $n$}"
            "\n"
            r"We compare $u$ and $v$ with the model~\cite{sample}. "
            r"The label is 1. The gap is $0.5$~mm."
            "\n\n"
            r"\caption{The ratio $r$ in Fig.~\ref{frame}.}",
        )
        result = self.invoke("check", path)["results"][0]
        self.assertEqual(
            result["extraction"],
            {
                "prose_sentences": 4,
                "sentences_with_math": 3,
                "math_placeholders": 4,
                "reference_placeholders": 2,
            },
        )
        self.assertEqual(result["language_issues"], 0)
        self.assertIn("3 of 4 sentences", self.invoke("check", path, json_out=False))

    def test_incomplete_tex_sources_are_not_scored(self):
        report = self.write("scores.txt", synthetic("paper.tex"))
        self.write("part.tex", "The lamp glows.")
        for extra in (
            r"\input{absent}",
            r"\input{paper}",
            r"\include{part.bin}",
            r"\footnote{\input{part}}",
            r"\begin{tabular}{c}\input{part}\end{tabular}",
            r"\begin{equation}\input{part}\end{equation}",
            r"\newcommand{\hidden}{\input{part}}\hidden",
            r"\iffalse Unused.\else\input{part}\fi",
        ):
            with self.subTest(extra=extra):
                src = self.write("paper.tex", "The lamp glows." + extra)
                self.invoke("check", src, "--fail-on", "never", code=2)
                self.invoke("compare", src, report, code=2)
                self.invoke("compare", src, report, "--record", self.record, code=2)
                self.assertFalse(self.record.exists())

    def test_duplicate_json_key_rejected_at_any_depth(self):
        self.invoke("compare", self.source, self.report, "--record", self.record)
        text = self.record.read_text(encoding="utf-8")
        for name in ("global_score", "errors", "schema_version"):
            bad = text.replace(f'"{name}":', f'"{name}": 20, "{name}":', 1)
            self.assertNotEqual(text, bad)
            file = self.write("ambiguous.json", bad)
            self.invoke("verify", self.source, self.report, file, code=2)

    def test_immutable_record_and_inputs(self):
        pair = ("compare", self.source, self.report, "--record", self.record)
        verify = ("verify", self.source, self.report, self.record)
        self.invoke(*pair)
        before = self.record.read_bytes()
        self.invoke(*pair, code=2)
        self.assertEqual(before, self.record.read_bytes())
        for file in (self.source, self.report):
            original = file.read_bytes()
            file.write_bytes(original + b"\n")
            self.invoke(*verify, code=2)
            file.write_bytes(original)
        for invalid in (
            b"{}",
            b"not JSON",
            before.replace(b'"schema_version": 1', b'"schema_version": true'),
        ):
            self.record.write_bytes(invalid)
            self.invoke(*verify, code=2)
        self.record.write_bytes(before)
        self.invoke(*verify)

    def test_nested_tex_digests(self):
        src = self.write("entry.tex", r"A test.\input{chapter}")
        self.write("chapter.tex", r"\input{section}")
        other = self.write("section.tex", "A second test.")
        report = self.write("layout.txt", synthetic(src.name))
        pair = ("compare", src, report, "--record", self.record)
        check = ("verify", src, report, self.record)
        self.invoke(*pair)
        data = self.invoke(*check)
        self.assertEqual(
            [s["file"] for s in data["sources"]], ["chapter.tex", "entry.tex", "section.tex"]
        )
        self.write("section.tex", "A different test.")
        self.invoke(*check, code=2)
        other.unlink()
        self.invoke(*check, code=2)
        fresh = self.folder / "fresh.json"
        self.invoke(*pair[:-1], fresh, code=2)
        self.assertFalse(fresh.exists())

    def test_file_identity_and_difference_output(self):
        sample = self.write("draft.txt", self.source.read_text())
        self.invoke("compare", sample, self.report, code=2)
        self.write(self.source.name, "The the antenna rotates.")
        comparison = self.invoke("compare", self.source, self.report, code=1)
        delta = comparison["local_minus_report"]
        self.assertEqual(len(delta), 11)
        self.assertLess(delta["global_score"], 0)
        self.assertEqual(delta["correctness.errors"], 1)
        self.assertFalse(comparison["global_and_category_values_match"])
        self.assertFalse(comparison["user_paired"])
        self.assertIn(
            "correctness.errors +1",
            self.invoke("compare", self.source, self.report, code=1, json_out=False),
        )

    def test_markdown_text_and_pipe_locations(self):
        sample = "A reference sample.\n\nWe recieve pulses.\nReferences\nTeh paper is old."
        self.write(self.source.name, sample)
        for inp in (self.source, self.write("c.md", sample), "-"):
            payload = self.invoke("check", inp, code=1, text=sample)["results"][0]
            self.assertEqual(len(payload["findings"]), 1)
            hit = payload["findings"][0]
            self.assertEqual(
                (hit["rule"], hit["line"], hit["match"]), ("spelling", 3, "recieve")
            )
            self.assertEqual(hit["suggestion"], "receive")
        self.assertIn(":3", self.invoke("check", "-", code=1, text=sample, json_out=False))

    def test_batch_dictionary_and_explicit_ignores(self):
        bad = self.write("misspelled.txt", "We recieved the signal.")
        data = self.invoke("check", self.source, bad, code=1)
        self.assertEqual(len(data["results"]), 2)
        self.assertEqual([r["language_issues"] for r in data["results"]], [0, 1])
        omit = self.invoke("check", bad, "--ignore", "spelling")["results"][0]
        self.assertEqual(omit["ignored_rules"], ["spelling"])
        allow = self.write("words.txt", "# sample\nRecieved\n")
        self.invoke("check", bad, "--dictionary", allow)
        item = self.invoke("check", bad, "--fail-on", "never")["results"][0]
        self.assertEqual(item["language_issues"], 1)

    def test_differentiates_advice_and_style(self):
        data = self.invoke(
            "check", "-", text="The gain increased from 20% to 30%, an increase of 10%."
        )["results"][0]
        self.assertEqual((data["local_score"], data["advisories"]), (100, 1))
        text = "We use ⟨math⟩ in place of the gain."
        self.invoke("check", "-", "--fail-on", "info", text=text, code=1)
        self.assertIn("math-as-argument", self.invoke("check", "-", text=text, json_out=False))
        data = self.invoke("check", "-", text="We transmit at 20GHz.", code=1)["results"][0]
        self.assertEqual((data["local_score"], data["style_issues"]), (100, 1))

    def test_invalid_inputs(self):
        for text in ("", "\0binary", "1234567", "⟨math⟩", synthetic()):
            self.invoke("check", "-", text=text, code=2)
        for file in (
            self.report,
            self.folder,
            self.folder / "missing",
            self.write("broken.xyz", "words"),
        ):
            self.invoke("check", file, code=2)
        self.invoke("report", self.source, code=2)
        self.invoke("check", "-", "-", code=2)

    def test_non_utf8_redirect_and_python_entry_point(self):
        for encoding in ("ascii", "cp1252"):
            result = subprocess.run(
                [sys.executable, "-m", "ieee_enago_check", "check", "-", "--engine", "builtin"],
                input="An estimate of μ contains teh value.".encode(),
                env={**os.environ, "PYTHONIOENCODING": encoding},
                check=False,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(b"spelling", result.stdout)
            self.assertFalse(result.stderr)


class Layout(unittest.TestCase):
    def test_missing_or_duplicate_fields_rejected(self):
        sample = synthetic()
        for bad in (
            sample.replace("Correctness 100", ""),
            sample.replace("Readability", "Readability Readability"),
            sample.replace("Formal tone 100", "Formal tone 101"),
            sample.replace("100 Formal tone", "-2 Formal tone"),
            sample.replace("0 errors", "3 errors 4 errors", 1),
            sample.replace("File   sample.txt", "File\n"),
            sample + sample,
        ):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                parse_report(bad)

    def test_metadata_not_misread_as_content(self):
        name = "1 May 2030 Correctness 80 Version.txt"
        text = synthetic(name).replace("15 May 2030", "1 May 2030")
        self.assertEqual(parse_report(text)["document"], name)
